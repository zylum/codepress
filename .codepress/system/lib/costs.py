#!/usr/bin/env python3
"""CodePress FinOps — price execution records, report costs, enforce budgets.

Usage (via `codepress costs`):
  costs.py --root R report <galley> [--json | --markdown]
  costs.py --root R price [--galley G]
  costs.py --root R check <galley>
  costs.py --root R check --all [--dry-run]

Sources, each kept on its own basis and never added into another:
  actual         execution records with native usage, priced from system/pricing/<provider>.yaml
  estimated      execution records whose usage was estimated, priced the same way
  self-reported  `type: cost` signals in slug files (legacy and builder-written); never rewritten
  missing        executions with no usage, or a model with no price — amounts null, never 0

Budgets (D5): `budget.tokens` is judged on input + output tokens only; `budget.cost` on money,
which includes cache reads and cache creation at their own rates. Each is judged on its own
measure; an absent budget is not checked. For each slug the consumed figure comes from the best
basis it has: actual, else self-reported, else estimated.

Cost records (costs.jsonl) are append-only. Standard library only.
"""
import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402
import telemetry  # noqa: E402

PRICING_DIR = os.path.join(HERE, "..", "pricing")
CATEGORIES = ("input", "output", "cache_read", "cache_creation")
RATE_KEY = {"input": "input", "output": "output", "cache_read": "cache_read", "cache_creation": "cache_write_5m"}
USAGE_KEY = {"input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_tokens",
             "cache_creation": "cache_creation_tokens"}
BASIS_ORDER = ("actual", "self-reported", "estimated")
TTL_NOTE = "cache creation priced at the 5-minute write rate (TTL not recorded)"


# ─── pricing registry ────────────────────────────────────────────────────────

class Pricing(object):
    def __init__(self, root):
        self.files = {}
        for d in (os.path.join(root, ".codepress", "system", "pricing"), PRICING_DIR):
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                if fn.endswith(".yaml"):
                    prov = fn[:-5]
                    if prov not in self.files:
                        self.files[prov] = miniyaml.load(os.path.join(d, fn)) or {}

    def lookup(self, provider, model, day):
        """(version dict, model rates) for the version in force on `day`, or (None, None)."""
        reg = self.files.get(provider or "")
        if not reg or not model:
            return None, None, None
        best = None
        for i, v in enumerate(reg.get("versions") or []):
            eff = str(v.get("effective_from") or "")
            if eff and (not day or eff <= day):
                if best is None or (eff, i) >= (str(best[1].get("effective_from")), best[0]):
                    best = (i, v)
        if best is None:
            return None, None, reg.get("currency")
        rates = (best[1].get("models") or {}).get(model)
        return best[1], rates, reg.get("currency") or "USD"


def _amount(tokens, rate):
    if tokens is None or rate is None:
        return None
    return round(tokens * float(rate) / 1e6, 6)


def price_execution(ex, pricing):
    usage = ex.get("usage") or {}
    src = ex.get("usage_source")
    day = (ex.get("started_at") or ex.get("ended_at") or "")[:10]
    version, rates, currency = pricing.lookup(ex.get("provider"), ex.get("model"), day)
    quality = []
    toks = {c: usage.get(USAGE_KEY[c]) for c in CATEGORIES}
    quota = None
    if toks["input"] is not None and toks["output"] is not None:
        quota = toks["input"] + toks["output"]
    amounts = {c: None for c in CATEGORIES}
    amounts["total"] = None
    savings = None
    if src not in ("native", "estimated") or all(v is None for v in toks.values()):
        basis = "missing"
        quality.append("no usage recorded")
    elif rates is None:
        basis = "missing"
        quality.append("no price for %s/%s on %s" % (ex.get("provider"), ex.get("model"), day or "?"))
    else:
        basis = "actual" if src == "native" else "estimated"
        for c in CATEGORIES:
            amounts[c] = _amount(toks[c] or 0, rates.get(RATE_KEY[c]))
        amounts["total"] = round(sum(a for a in amounts.values() if a is not None), 6)
        if toks["cache_read"]:
            savings = round(_amount(toks["cache_read"], rates.get("input")) - amounts["cache_read"], 6)
        if toks["cache_creation"]:
            quality.append(TTL_NOTE)
        derived = [d for d in (rates.get("derived") or []) if d in RATE_KEY.values()]
        if derived:
            quality.append("rates derived from published multipliers: %s" % ", ".join(derived))
    key = hashlib.sha256(json.dumps([toks, src, ex.get("model")], sort_keys=True).encode()).hexdigest()[:16]
    rec = {
        "schema_version": telemetry.SCHEMA_VERSION, "kind": "cost", "at": telemetry.iso(telemetry.now()),
        "execution_id": ex.get("execution_id"), "galley_id": ex.get("galley_id"), "slug_id": ex.get("slug_id"),
        "session_id": ex.get("session_id"), "thread": ex.get("thread"), "engine": ex.get("engine"),
        "agent_id": ex.get("agent_id"), "provider": ex.get("provider"), "model": ex.get("model"),
        "mode": ex.get("mode"), "pricing_version": version.get("pricing_version") if (version and rates) else None,
        "currency": currency or "USD", "basis": basis,
        "usage": {USAGE_KEY[c]: toks[c] for c in CATEGORIES}, "token_quota": quota,
        "amounts": amounts, "cache_savings": savings, "data_quality": quality,
        "supersedes": None, "usage_key": key,
    }
    return rec


def latest_costs(store):
    out = {}
    for c in telemetry.read_jsonl(store.path("costs.jsonl")):
        if c.get("kind") == "cost" and c.get("execution_id"):
            out[c["execution_id"]] = c
    return out


def reprice(store, pricing, galley=None):
    """Append a cost record for each execution whose pricing version or usage changed. Returns count."""
    if store.cfg.get("capture") == "off":
        return 0
    latest = latest_costs(store)
    new = []
    for ex in telemetry.read_jsonl(store.path("executions.jsonl")):
        if ex.get("kind") != "execution" or (galley and ex.get("galley_id") != galley):
            continue
        rec = price_execution(ex, pricing)
        prev = latest.get(ex.get("execution_id"))
        if prev and prev.get("pricing_version") == rec["pricing_version"] and prev.get("usage_key") == rec["usage_key"]:
            continue
        rec["supersedes"] = prev.get("cost_id") if prev else None
        rec["cost_id"] = hashlib.sha256(("%s|%s|%s" % (rec["execution_id"], rec["pricing_version"], rec["usage_key"])).encode()).hexdigest()[:16]
        new.append(rec)
    store.append("costs.jsonl", "cost", new)
    return len(new)


# ─── self-reported signals ───────────────────────────────────────────────────

def _num(v):
    if v is None:
        return None
    v = str(v).strip().split("#")[0].strip().lstrip("$")
    try:
        return float(v) if "." in v else int(v)
    except ValueError:
        return None


def signals_in(text):
    """Every `type: cost` block in a slug file, as dicts of raw string values."""
    out, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^-?\s*type:\s*cost\s*$", s):
            if cur is not None:
                out.append(cur)
            cur = {}
            continue
        if cur is None:
            continue
        m = re.match(r"^([a-z][a-z0-9_-]*):\s*(.*)$", s)
        if m and m.group(1) != "type":
            cur[m.group(1)] = m.group(2).strip()
        elif s.startswith("---") or s.startswith("```") or s.startswith("#") or (m and m.group(1) == "type"):
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def self_reported(root, galley):
    d = os.path.join(root, ".codepress", "product", "galleys", galley, "slugs")
    rows = []
    if not os.path.isdir(d):
        return rows
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".md"):
            continue
        with open(os.path.join(d, fn), encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"^id:\s*(\S+)", text, re.M)
        file_slug = m.group(1) if m else re.sub(r"^\d+-", "", fn[:-3])
        for sig in signals_in(text):
            tin, tout = _num(sig.get("tokens-in")), _num(sig.get("tokens-out"))
            cost = _num(sig.get("cost-estimate"))
            src = (sig.get("source") or "self-reported").split("#")[0].strip()
            flags = []
            quota = (tin or 0) + (tout or 0) if (tin is not None or tout is not None) else None
            if cost == 0 and quota:
                flags.append("zero_cost_with_tokens")
            rows.append({
                "slug_id": file_slug, "signal_slug": sig.get("slug"), "file": fn, "model": sig.get("model"),
                "tokens_in": tin, "tokens_out": tout, "cache_read": _num(sig.get("cache-read")),
                "cache_creation": _num(sig.get("cache-creation")), "cost": cost,
                "pricing_version": sig.get("pricing-version"), "source": src,
                # A `source: native` signal summarises execution records; it is not a second source.
                "basis": "native-summary" if src == "native" else ("estimated" if src == "estimated" else "self-reported"),
                "token_quota": quota, "anomalies": flags,
            })
    return rows


# ─── galley view ─────────────────────────────────────────────────────────────

def galley_fm(root, galley):
    p = os.path.join(root, ".codepress", "product", "galleys", galley, "galley.md")
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as fh:
        text = fh.read()
    m = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not m:
        return {}
    try:
        return miniyaml.loads(m.group(1)) or {}
    except miniyaml.YamlError:
        return {}


def budget_of(fm):
    b = (fm or {}).get("budget") or {}
    if not isinstance(b, dict):
        return None, None
    return _num(b.get("tokens")), _num(b.get("cost"))


def _add(acc, key, n):
    if n is None:
        return
    acc[key] = round((acc.get(key) or 0) + n, 6)


def summarise(root, store, pricing, galley, write=True):
    if write:
        reprice(store, pricing, galley)
    latest = latest_costs(store)
    if not write:  # dry run: price in memory, write nothing
        for ex in telemetry.read_jsonl(store.path("executions.jsonl")):
            if ex.get("kind") == "execution" and ex.get("galley_id") == galley:
                latest[ex["execution_id"]] = price_execution(ex, pricing)
    costs = [c for c in latest.values() if c.get("galley_id") == galley]
    sigs = self_reported(root, galley)
    # Sums start unknown (None): a basis with no record that carried a value reports null, never 0.
    basis = {b: {"records": 0, "token_quota": None, "cache_read_tokens": None, "cache_creation_tokens": None,
                 "amount": None} for b in ("actual", "estimated", "self-reported")}
    basis["missing"] = {"records": 0, "token_quota": None}
    dims = {"slug": {}, "agent": {}, "engine": {}, "session": {}, "model": {}}
    savings, verification, anomalies, versions, quality = None, {"records": 0, "amount": None}, [], set(), set()

    per_slug_tel, per_slug_sig = {}, {}

    def slot(slug, per_slug):
        return per_slug.setdefault(slug or "(unattributed)", {b: {"tokens": None, "amount": None, "n": 0} for b in BASIS_ORDER})

    for c in costs:
        b = c.get("basis")
        q = c.get("token_quota")
        amt = (c.get("amounts") or {}).get("total")
        u = c.get("usage") or {}
        basis[b]["records"] += 1
        _add(basis[b], "token_quota", q)
        for d in c.get("data_quality") or []:
            quality.add(d)
        if b == "missing":
            continue
        _add(basis[b], "cache_read_tokens", u.get("cache_read_tokens"))
        _add(basis[b], "cache_creation_tokens", u.get("cache_creation_tokens"))
        _add(basis[b], "amount", amt)
        if c.get("pricing_version"):
            versions.add(c["pricing_version"])
        if b == "actual" and c.get("cache_savings") is not None:
            savings = round((savings or 0) + c["cache_savings"], 6)
        s = slot(c.get("slug_id"), per_slug_tel)[b]
        s["n"] += 1
        _add(s, "tokens", q)
        _add(s, "amount", amt)
        if c.get("mode") == "verify":
            verification["records"] += 1
            _add(verification, "amount", amt)
        for dim, val in (("slug", c.get("slug_id") or "(unattributed)"), ("agent", c.get("agent_id") or "main"),
                         ("engine", c.get("engine") or "?"), ("session", c.get("session_id") or "?"),
                         ("model", c.get("model") or "?")):
            row = dims[dim].setdefault(val, {})
            r = row.setdefault(b, {"tokens": None, "amount": None, "records": 0})
            r["records"] += 1
            _add(r, "tokens", q)
            _add(r, "amount", amt)
    native_slugs = {c.get("slug_id") for c in costs if c.get("basis") == "actual"}
    for s in sigs:
        if s["anomalies"]:
            anomalies.append({"slug": s["slug_id"], "file": s["file"], "flags": s["anomalies"]})
        if s["basis"] == "native-summary":
            if s["slug_id"] in native_slugs:
                continue  # already counted from execution records
            b = "actual"
        else:
            b = s["basis"]
        basis[b]["records"] += 1
        _add(basis[b], "token_quota", s["token_quota"])
        _add(basis[b], "cache_read_tokens", s["cache_read"])
        _add(basis[b], "cache_creation_tokens", s["cache_creation"])
        _add(basis[b], "amount", s["cost"])
        sl = slot(s["slug_id"], per_slug_sig)[b]
        sl["n"] += 1
        _add(sl, "tokens", s["token_quota"])
        _add(sl, "amount", s["cost"])
        row = dims["slug"].setdefault(s["slug_id"], {})
        r = row.setdefault(b, {"tokens": None, "amount": None, "records": 0})
        r["records"] += 1
        _add(r, "tokens", s["token_quota"])
        _add(r, "amount", s["cost"])
    # Consumption for budgets. Telemetry and signals describe the same work, so they are never
    # summed: a galley with priced execution records is judged on those alone (signals are listed
    # for comparison); a galley without telemetry is judged on its signals. Within the chosen
    # source, each slug contributes its best basis: actual, else self-reported, else estimated.
    priced = any(c.get("basis") in ("actual", "estimated") for c in costs)
    if priced and sigs:
        quality.add("%d cost signal(s) listed for comparison, not added: execution telemetry present" % len(sigs))
    # Unknown stays null: no records at all → no source; signals without a cost-estimate → amount null.
    consumed = {"tokens": None, "amount": None, "from": {},
                "source": "telemetry" if priced else ("signals" if any(v[b]["n"] for v in per_slug_sig.values() for b in BASIS_ORDER) else None)}
    for slug, by in (per_slug_tel if priced else per_slug_sig).items():
        for b in BASIS_ORDER:
            if by[b]["n"]:
                _add(consumed, "tokens", by[b]["tokens"])
                _add(consumed, "amount", by[b]["amount"])
                consumed["from"][b] = consumed["from"].get(b, 0) + 1
                break
    bt, bc = budget_of(galley_fm(root, galley))
    return {
        "galley": galley, "currency": "USD", "pricing_versions": sorted(versions),
        "budget": {"tokens": bt, "cost": bc}, "basis": basis, "consumed": consumed,
        "cache_savings": savings, "verification": verification, "by": dims,
        "self_reported": sigs, "anomalies": anomalies, "data_quality": sorted(quality),
    }


def judge(summary):
    """[(measure, budget, consumed, ok)] for each budget that is set."""
    out = []
    b, c = summary["budget"], summary["consumed"]
    # Unknown consumption is not judged over budget (ok), and is printed as "—" so it is never read as 0.
    if b["tokens"] is not None:
        out.append(("tokens", b["tokens"], c["tokens"], c["tokens"] is None or c["tokens"] <= b["tokens"]))
    if b["cost"] is not None:
        out.append(("cost", b["cost"], c["amount"], c["amount"] is None or c["amount"] <= b["cost"]))
    return out


# ─── output ──────────────────────────────────────────────────────────────────

def money(v):
    return "—" if v is None else "$%.4f" % v


def num(v):
    return "—" if v is None else "{:,}".format(v)


def print_report(s):
    print("codepress costs — %s" % s["galley"])
    print("  pricing: %s" % (", ".join(s["pricing_versions"]) or "none applied"))
    print("")
    print("  Basis           records   token quota (in+out)   cache read   cache create   amount")
    for b in ("actual", "estimated", "self-reported"):
        x = s["basis"][b]
        print("  %-14s %8d   %20s   %10s   %12s   %s" % (b, x["records"], num(x["token_quota"]),
              num(x["cache_read_tokens"]), num(x["cache_creation_tokens"]), money(x["amount"])))
    m = s["basis"]["missing"]
    print("  %-14s %8d   %20s   %10s   %12s   %s" % ("missing", m["records"], num(m["token_quota"]), "—", "—", "—"))
    print("  (bases are never added together; estimated is not actual)")
    print("")
    print("  Cache savings (actual): %s   Verification cost: %s over %d execution(s)" % (
        money(s["cache_savings"]), money(s["verification"]["amount"]), s["verification"]["records"]))
    for dim in ("slug", "agent", "engine", "session", "model"):
        rows = s["by"][dim]
        if not rows:
            continue
        print("")
        print("  By %s:" % dim)
        for k in sorted(rows):
            parts = ["%s %s tok %s" % (b, num(v["tokens"]), money(v["amount"])) for b, v in sorted(rows[k].items())]
            print("    %-40s %s" % (k[:40], "; ".join(parts)))
    for a in s["anomalies"]:
        print("  ⚠️  %s (%s): %s" % (a["slug"], a["file"], ", ".join(a["flags"])))
    for q in s["data_quality"]:
        print("  note: %s" % q)
    for measure, budget, used, ok in judge(s):
        print("  budget %s: %s of %s — %s" % (measure, "—" if used is None else used, budget,
              "no data" if used is None else "within" if ok else "OVER"))


def print_markdown(s):
    print("## Cost")
    print("")
    print("| Metric | Budget | Consumed | Variance | Basis |")
    print("|---|---|---|---|---|")
    frm = ", ".join("%s %d slug(s)" % kv for kv in sorted(s["consumed"]["from"].items())) or "none"
    for label, bud, used in (("Token quota (input + output)", s["budget"]["tokens"], s["consumed"]["tokens"]),
                             ("Cost (USD, incl. cache)", s["budget"]["cost"], s["consumed"]["amount"])):
        var = "—" if not bud or used is None else "%+.0f%%" % ((used - bud) * 100.0 / bud)
        print("| %s | %s | %s | %s | %s |" % (label, "—" if bud is None else bud, "—" if used is None else used, var, frm))
    a = s["basis"]["actual"]
    print("| Cache read / creation tokens (not in quota) | — | %s / %s | — | actual |" % (
        num(a["cache_read_tokens"]), num(a["cache_creation_tokens"])))
    print("| Cache savings | — | %s | — | actual |" % money(s["cache_savings"]))
    print("")
    print("Pricing: %s. Missing: %d execution(s) with no usage or price." % (
        ", ".join(s["pricing_versions"]) or "none", s["basis"]["missing"]["records"]))
    print("")
    print("### Per-slug breakdown")
    print("| Slug | Basis | Token quota | Cost |")
    print("|---|---|---|---|")
    for slug in sorted(s["by"]["slug"]):
        for b, v in sorted(s["by"]["slug"][slug].items()):
            print("| %s | %s | %s | %s |" % (slug, b, num(v["tokens"]), money(v["amount"])))
    for an in s["anomalies"]:
        print("")
        print("- ⚠️ `%s`: %s" % (an["slug"], ", ".join(an["flags"])))


def galleys(root):
    d = os.path.join(root, ".codepress", "product", "galleys")
    if not os.path.isdir(d):
        return []
    return sorted(g for g in os.listdir(d) if not g.startswith("_") and os.path.isfile(os.path.join(d, g, "galley.md")))


def cmd_check(args, root, store, pricing):
    targets = galleys(root) if args.all else [args.galley]
    if not args.all and not args.galley:
        print("✗ costs check: no galley (the cost-check gate needs CODEPRESS_GALLEY)")
        return 2
    failed = 0
    if args.dry_run:
        print("codepress costs check — dry run (report only, nothing written)")
    for g in targets:
        if galley_fm(root, g) is None:
            print("✗ galley '%s' not found" % g)
            return 2
        s = summarise(root, store, pricing, g, write=not args.dry_run)
        res = judge(s)
        if not res:
            print("  %-28s no budget — not checked" % g)
            continue
        line = []
        for measure, budget, used, ok in res:
            line.append("%s %s/%s %s" % (measure, "—" if used is None else used, budget,
                                         "no data" if used is None else "ok" if ok else "OVER"))
            if not ok:
                failed += 1
        frm = ", ".join("%s %d" % kv for kv in sorted(s["consumed"]["from"].items())) or "no data"
        flags = sum(len(a["flags"]) for a in s["anomalies"])
        print("  %-28s %s  [basis: %s]%s" % (g, "; ".join(line), frm,
              ("  ⚠️ %d anomaly flag(s): zero_cost_with_tokens" % flags) if flags else ""))
        for measure, budget, used, ok in res:
            if not ok:
                print("FAIL: %s %s > %s (%s)" % (measure, used, budget, g))
    if args.dry_run:
        return 0
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress costs")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("report")
    r.add_argument("galley")
    r.add_argument("--json", action="store_true")
    r.add_argument("--markdown", action="store_true")
    p = sub.add_parser("price")
    p.add_argument("--galley")
    c = sub.add_parser("check")
    c.add_argument("galley", nargs="?")
    c.add_argument("--all", action="store_true")
    c.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    store = telemetry.Store(root, telemetry.load_config(root))
    pricing = Pricing(root)
    if args.cmd == "report":
        if galley_fm(root, args.galley) is None:
            print("✗ galley '%s' not found" % args.galley)
            return 2
        s = summarise(root, store, pricing, args.galley)
        if args.json:
            print(json.dumps(s, indent=2, sort_keys=True))
        elif args.markdown:
            print_markdown(s)
        else:
            print_report(s)
        return 0
    if args.cmd == "price":
        n = reprice(store, pricing, args.galley)
        print("costs: %d cost record(s) appended" % n)
        return 0
    if args.cmd == "check":
        return cmd_check(args, root, store, pricing)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
