#!/usr/bin/env python3
"""CodePress read model v1 — one versioned, read-only view of delivery, cost, quality and learning.

Usage (via `codepress observe` / `codepress telemetry share`):
  observe.py --root R observe [--scope instance|repository|published] [--galley G] [--since DATE] [--section S]
  observe.py --root R share                       write shared/<instance-id>.json (repository.share: aggregates)
  observe.py --root R validate <file>             check an envelope against schema/observe.schema.json

Scopes:
  instance    this checkout's detail: artefacts plus local telemetry.
  repository  the sanitised aggregates every instance shared under telemetry.repository.path, with
              coverage computed against telemetry.repository.instances.
  published   exactly what the sharing policy would send out (a preview; nothing is transmitted).

Every envelope states schema_version, scope, coverage and data_quality. Unknown values are null,
never 0. Every aggregate carries sources[]: "<project-relative path>" or "<telemetry file>#<id>",
each resolvable to the record it came from. The read model never writes; `share` is the only
command here that does, and only when repository sharing is on. Standard library only.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402
import telemetry  # noqa: E402

SCHEMA_VERSION = 1
SCHEMA_PATH = os.path.join(HERE, "..", "schema", "observe.schema.json")
SECTIONS = ("galleys", "slugs", "dependencies", "pending", "executions", "costs", "verification", "findings",
            "signals", "patterns", "knowledge", "loops", "metrics")
SHARE_DEFAULTS = {"share": "off", "path": "shared", "level": "galley", "instances": None,
                  "fields": ["galley_id", "slug_id", "tokens", "cost", "executions", "verification", "findings"],
                  "redact": ["session_id", "execution_id"]}
PUBLISH_DEFAULTS = {"level": "galley", "fields": ["galley_id", "tokens", "cost", "executions", "verification", "findings"],
                    "redact": ["session_id", "execution_id", "agent_id"]}
SHAREABLE = ("galley_id", "slug_id", "agent_id", "model", "tokens", "cost", "executions", "verification", "findings")


def _lint():
    import lint
    return lint


def project_of(root):
    lint = _lint()
    return lint, lint.Project(root, lint.Schema())


def rel(root, p):
    return os.path.relpath(p, root).replace(os.sep, "/")


def canon(project, kind, status):
    return project.schema.canon(kind, status)[0] if status else None


# ─── instance sections ───────────────────────────────────────────────────────

def galley_rows(lint, project, only):
    base = "HEAD" if project.git.has_ref("HEAD") else None
    try:
        findings, _, _ = lint.run_lint(project, base)
    except Exception:
        findings = None
    sj = lint.status_json(project, 14, findings)
    rows = []
    for g, row in zip(project.galleys, sj["galleys"]):
        if only and only not in (g.id, g.name):
            continue
        row = dict(row)
        row["sources"] = [rel(project.root, g.path)]
        rows.append(row)
    return rows, sj["summary"]


def slug_rows(project, only):
    rows, deps = [], []
    for g in project.galleys:
        if only and only not in (g.id, g.name):
            continue
        for s in g.slugs:
            fm = s.fm or {}
            src = rel(project.root, s.path)
            rows.append({"galley_id": g.id, "slug_id": s.id, "status": canon(project, "slug", s.status) or s.status,
                         "risk": fm.get("risk"), "tier": fm.get("tier"), "autonomy": fm.get("autonomy"),
                         "acceptance": {"total": len(s.acs), "ticked": len([a for a in s.acs if a["ticked"]])},
                         "sources": [src]})
            for dep in fm.get("depends_on") or []:
                deps.append({"galley_id": g.id, "slug_id": s.id, "depends_on": str(dep), "sources": [src]})
    return rows, deps


def pending_rows(galleys):
    return [{"galley_id": r["id"], "action": r["next_action"], "needs": r["needs"],
             "needs_human": r["needs"] == "human", "blocked_by": r["blocked_by"], "sources": r["sources"]}
            for r in galleys if r.get("next_action")]


def in_window(rec, since):
    if not since:
        return True
    t = rec.get("started_at") or rec.get("ended_at") or rec.get("at") or ""
    return t[:10] >= since


ITEM_KEYS = ("execution_id", "slug_id", "thread", "agent_id", "engine", "model", "mode", "started_at", "ended_at", "status",
             "usage_source", "human_interventions", "tool_calls", "tool_failures", "compactions")


def execution_item(ex, pricing):
    """One execution, metadata only (instance scope): no session id, prompt, content or tool input."""
    import costs
    it = {k: ex.get(k) for k in ITEM_KEYS}
    u = ex.get("usage") or {}
    native = (ex.get("usage_source") or "missing") == "native"
    it["token_quota"] = (u["input_tokens"] + u["output_tokens"]) if native and u.get("input_tokens") is not None \
        and u.get("output_tokens") is not None else None
    it["cache_read_tokens"] = u.get("cache_read_tokens") if native else None
    c = costs.price_execution(ex, pricing) if pricing else {}
    it["cost"] = (c.get("amounts") or {}).get("total") if c.get("basis") in ("actual", "estimated") else None
    it["cost_basis"] = c.get("basis") or "missing"
    it["sources"] = ["executions.jsonl#%s" % ex.get("execution_id")]
    return it


def execution_rows(store, only, since, pricing=None):
    out = {}
    for ex in telemetry.read_jsonl(store.path("executions.jsonl")):
        if ex.get("kind") != "execution" or (only and ex.get("galley_id") != only) or not in_window(ex, since):
            continue
        g = ex.get("galley_id") or "(unattributed)"
        row = out.setdefault(g, {"galley_id": ex.get("galley_id"), "executions": 0, "by_usage_source": {},
                                 "token_quota": None, "human_interventions": None, "sources": [], "items": []})
        row["executions"] += 1
        src = ex.get("usage_source") or "missing"
        row["by_usage_source"][src] = row["by_usage_source"].get(src, 0) + 1
        u = ex.get("usage") or {}
        if src == "native" and u.get("input_tokens") is not None and u.get("output_tokens") is not None:
            row["token_quota"] = (row["token_quota"] or 0) + u["input_tokens"] + u["output_tokens"]
        if ex.get("human_interventions") is not None:
            row["human_interventions"] = (row["human_interventions"] or 0) + ex["human_interventions"]
        row["sources"].append("executions.jsonl#%s" % ex.get("execution_id"))
        row["items"].append(execution_item(ex, pricing))
    return sorted(out.values(), key=lambda r: r["galley_id"] or "")


def cost_rows(root, store, project, only):
    import costs
    pricing = costs.Pricing(root)
    rows = []
    for g in project.galleys:
        if only and only not in (g.id, g.name):
            continue
        s = costs.summarise(root, store, pricing, g.name, write=False)  # read-only: price in memory
        srcs = ["executions.jsonl#%s" % ex["execution_id"] for ex in telemetry.read_jsonl(store.path("executions.jsonl"))
                if ex.get("galley_id") == g.name and ex.get("execution_id")]
        srcs += sorted({rel(root, os.path.join(g.dir, "slugs", r["file"])) for r in s["self_reported"]})
        rows.append({"galley_id": g.id, "budget": s["budget"], "consumed": s["consumed"],
                     "basis": s["basis"], "cache_savings": s["cache_savings"], "pricing_versions": s["pricing_versions"],
                     "anomalies": s["anomalies"], "currency": s["currency"], "sources": srcs or [rel(root, g.path)]})
    return rows


def verification_rows(root, store, project, only):
    lint = _lint()
    import routing
    tickets = {}
    for t in telemetry.read_jsonl(store.path("verifications.jsonl")):
        tickets.setdefault(t.get("galley_id"), []).append(t)
    rows = []
    for g in project.galleys:
        if only and only not in (g.id, g.name):
            continue
        sec = lint.section_text(g.review or "", "Verdict") or ""
        v = routing.verdict_fields(sec)
        ts = tickets.get(g.name, []) + (tickets.get(g.id, []) if g.id != g.name else [])
        srcs = [rel(root, os.path.join(g.dir, "review.md"))] if g.review is not None else []
        srcs += ["verifications.jsonl#%s" % t.get("ticket") for t in ts]
        rows.append({"galley_id": g.id, "verified_by": v.get("verified-by"), "verified_on": v.get("verified-on"),
                     "verified_agent": v.get("verified-agent"), "verified_session": v.get("verified-session"),
                     "tickets": len(ts), "sources": srcs or [rel(root, g.path)]})
    return rows


def finding_rows(root, project, only):
    import intelligence
    rows = []
    for f in intelligence.all_findings(project):
        if only and f.get("galley") != only:
            continue
        g = project.galley_by_name(f["galley"])
        rows.append({"galley_id": f["galley"], "id": f.get("id"), "source": f.get("source"),
                     "severity": f.get("severity"), "category": f.get("category"), "class": f.get("class"),
                     "slug_id": f.get("slug"), "corrected": f.get("corrected"), "rework_cost": f.get("rework_cost"),
                     "sources": [rel(root, os.path.join(g.dir, "review.md")) + "#" + str(f.get("id"))]})
    return rows


def signal_rows(root, project, only):
    import intelligence
    rows = []
    for s in intelligence.structured_signals(project):
        if only and s.get("galley") != only:
            continue
        rows.append({"id": s.get("id"), "galley_id": s.get("galley"), "category": s.get("category"),
                     "type": s.get("type"), "status": s.get("status"),
                     "sources": [".codepress/" + s["_file"].replace(os.sep, "/")]})
    return rows


def pattern_rows(project):
    import intelligence
    out = []
    for p in intelligence.patterns(project):
        fm = p["fm"]
        out.append({"id": p["id"], "kind": fm.get("kind"), "status": fm.get("status"), "category": fm.get("category"),
                    "target": fm.get("target"), "approved_by": fm.get("approved_by"), "version": fm.get("version"),
                    "sources": [p["rel"].replace(os.sep, "/")]})
    return out


def knowledge_rows(root):
    out = {}
    base = os.path.join(root, ".codepress", "knowledge")
    for kind in ("concepts", "decisions", "patterns", "signals"):
        d = os.path.join(base, kind)
        files = sorted(f for f in os.listdir(d) if f.endswith(".md")) if os.path.isdir(d) else []
        out[kind] = {"count": len(files), "sources": [".codepress/knowledge/%s/%s" % (kind, f) for f in files]}
    cs = os.path.join(base, "current-state.md")
    out["current_state"] = {"present": os.path.isfile(cs), "sources": [".codepress/knowledge/current-state.md"] if os.path.isfile(cs) else []}
    return out


def loops(galleys, signals, patterns, findings):
    by = {}
    for r in galleys:
        by[r["status"]] = by.get(r["status"], 0) + 1
    pst = {}
    for p in patterns:
        pst[p["status"]] = pst.get(p["status"], 0) + 1
    return {
        "delivery": {"galleys_by_status": by, "sources": [s for r in galleys for s in r["sources"]]},
        "learning": {"signals": len(signals), "findings": len(findings),
                     "candidates": {k: v for k, v in pst.items()},
                     "sources": [s for r in signals + findings for s in r["sources"]]},
        "optimisation": {"adopted": pst.get("adopted", 0) + pst.get("evaluated", 0), "evaluated": pst.get("evaluated", 0),
                         "sources": [s for p in patterns if p["status"] in ("adopted", "evaluated") for s in p["sources"]]},
    }


def _days(a, b):
    try:
        return (dt.date.fromisoformat(str(b)[:10]) - dt.date.fromisoformat(str(a)[:10])).days
    except ValueError:
        return None


def metrics(project, galleys, slugs, costs_, verification, findings, executions):
    """The six front-page metrics, each with its formula, value (or null), basis and sources."""
    done = [r for r in galleys if r["status"] == "done"]
    done_ids = {r["id"] for r in done}
    cost_by = {c["galley_id"]: c for c in costs_}
    out = []

    def m(mid, formula, value, basis, sources):
        out.append({"id": mid, "formula": formula, "value": value, "basis": basis, "sources": sources})

    priced = [cost_by[g] for g in done_ids if g in cost_by and cost_by[g]["consumed"]["source"] == "telemetry"
              and cost_by[g]["basis"]["actual"]["records"]]
    m("cost_per_verified_galley", "sum(actual cost of done galleys) / count(done galleys with actual cost)",
      round(sum(c["basis"]["actual"]["amount"] for c in priced) / len(priced), 4) if priced else None,
      "actual" if priced else "no done galley with priced telemetry", [s for c in priced for s in c["sources"]])
    vt = [v for v in verification if v["galley_id"] in done_ids and v["tickets"]]
    m("first_pass_verification_rate", "done galleys verified on their first ticket / done galleys with tickets",
      round(len([v for v in vt if v["tickets"] == 1]) / float(len(vt)), 3) if vt else None,
      "verification tickets" if vt else "no done galley with verification tickets", [s for v in vt for s in v["sources"]])
    closed = [s for s in slugs if s["status"] == "closed"]
    rw = [f for f in findings if f["category"] == "rework" or f.get("rework_cost") not in (None, 0)]
    m("rework_rate", "findings with category rework or a rework cost / closed slugs",
      round(len(rw) / float(len(closed)), 3) if closed else None,
      "structured findings" if closed else "no closed slugs", [s for f in rw for s in f["sources"]])
    ct = []
    for g in project.galleys:
        if g.id in done_ids and g.fm.get("created"):
            row = next(r for r in galleys if r["id"] == g.id)
            d = _days(g.fm.get("created"), row.get("last_activity") or "")
            if d is not None:
                ct.append((d, row["sources"]))
    m("average_cycle_time_days", "mean(last activity - created) over done galleys",
      round(sum(d for d, _ in ct) / float(len(ct)), 1) if ct else None,
      "artefact dates and git activity" if ct else "no done galley with created and activity dates",
      [s for _, src in ct for s in src])
    hi = [e for e in executions if e["human_interventions"] is not None]
    n = sum(e["executions"] for e in hi)
    m("human_intervention_rate", "human interventions / executions (typed user turns; approximate)",
      round(sum(e["human_interventions"] for e in hi) / float(n), 3) if n else None,
      "telemetry" if n else "no executions with intervention counts", [s for e in hi for s in e["sources"]])
    trend = []
    for c in priced:
        fq = len([f for f in findings if f["galley_id"] == c["galley_id"]])
        trend.append({"galley_id": c["galley_id"], "quality_adjusted_cost": round(c["basis"]["actual"]["amount"] * (1 + fq), 4)})
    m("quality_adjusted_cost_trend", "per done galley: actual cost x (1 + findings); a trend needs 2+ galleys",
      trend if len(trend) >= 2 else None,
      "actual cost and findings" if len(trend) >= 2 else "needs 2+ done galleys with priced telemetry",
      [s for c in priced for s in c["sources"]])
    return out


def instance_data(root, store, only, since):
    lint, project = project_of(root)
    galleys, summary = galley_rows(lint, project, only)
    slugs, deps = slug_rows(project, only)
    import costs
    executions = execution_rows(store, only, since, costs.Pricing(root))
    costs_ = cost_rows(root, store, project, only)
    verification = verification_rows(root, store, project, only)
    findings = finding_rows(root, project, only)
    signals = signal_rows(root, project, only)
    patterns = pattern_rows(project)
    data = {"galleys": galleys, "slugs": slugs, "dependencies": deps, "pending": pending_rows(galleys),
            "executions": executions, "costs": costs_, "verification": verification, "findings": findings,
            "signals": signals, "patterns": patterns, "knowledge": knowledge_rows(root),
            "loops": loops(galleys, signals, patterns, findings),
            "metrics": metrics(project, galleys, slugs, costs_, verification, findings, executions)}
    dq = []
    if not os.path.isfile(store.path("executions.jsonl")):
        dq.append("no local execution telemetry: executions, costs and telemetry metrics are null")
    if store.cfg.get("capture") == "off":
        dq.append("telemetry capture is off")
    return data, dq


# ─── sharing policy (contract 9; CP08 reuses it) ────────────────────────────

def policy(store, which):
    base = SHARE_DEFAULTS if which == "repository" else PUBLISH_DEFAULTS
    cfg = json.loads(json.dumps(base))
    block = store.cfg.get(which) if which == "repository" else {}
    if which == "published":
        pub = store.cfg.get("publish") if isinstance(store.cfg.get("publish"), dict) else {}
        enabled = [v for v in pub.values() if isinstance(v, dict) and v.get("enabled") is True]
        block = enabled[0] if enabled else {}
    if isinstance(block, dict):
        for k, v in block.items():
            if v is not None:
                cfg[k] = v
    cfg["fields"] = [f for f in (cfg.get("fields") or []) if f in SHAREABLE]
    cfg["redact"] = list(cfg.get("redact") or [])
    if cfg.get("level") not in ("galley", "slug"):
        cfg["level"] = "galley"
    return cfg


def aggregate(root, store, pol, until=None):
    """Allow-listed, aggregated rows: one per galley (or per galley+slug). Counts and sums only."""
    import costs
    lint, project = project_of(root)
    pricing = costs.Pricing(root)
    findings = finding_rows(root, project, None)
    tickets = {}
    for t in telemetry.read_jsonl(store.path("verifications.jsonl")):
        tickets[t.get("galley_id")] = tickets.get(t.get("galley_id"), 0) + 1
    latest = {}
    for ex in telemetry.read_jsonl(store.path("executions.jsonl")):
        if ex.get("kind") != "execution":
            continue
        if until and (ex.get("started_at") or "9999")[:10] >= until:
            continue  # only completed days are published
        latest[ex["execution_id"]] = costs.price_execution(ex, pricing)
    rows = {}
    for c in latest.values():
        if not c.get("galley_id"):
            continue
        key = (c["galley_id"], c.get("slug_id") if pol["level"] == "slug" else None)
        r = rows.setdefault(key, {"galley_id": c["galley_id"], "slug_id": key[1], "tokens": None, "cost": None,
                                  "executions": 0, "verification": tickets.get(c["galley_id"], 0),
                                  "findings": len([f for f in findings if f["galley_id"] == c["galley_id"]])})
        r["executions"] += 1
        if c["basis"] == "actual":
            r["tokens"] = (r["tokens"] or 0) + (c.get("token_quota") or 0)
            r["cost"] = round((r["cost"] or 0) + ((c.get("amounts") or {}).get("total") or 0), 6)
    out = []
    for key in sorted(rows, key=lambda k: (k[0], k[1] or "")):
        r = rows[key]
        row = {k: v for k, v in r.items() if k in pol["fields"] and k not in pol["redact"] or k == "galley_id"}
        if pol["level"] != "slug":
            row.pop("slug_id", None)
        if pol.get("include-free-text") is True:  # off by default: titles are free text
            g = project.galley_by_name(r["galley_id"])
            row["title"] = g.title() if g else None
        out.append(row)
    return out


def sanitise(obj, floor, text_keys=()):
    """Refuse anything that is not an id-like string, a number, a bool or null (except text_keys)."""
    telemetry._check_keys(obj, floor, "share")
    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k not in text_keys:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str) and not telemetry.SAFE.match(v):
            raise telemetry.PrivacyError("share: free text is never shared (%r…)" % v[:20])
    walk(obj)
    return obj


def share_payload(root, store, which, pol=None, until=None):
    pol = pol or policy(store, which)
    payload = {"schema_version": SCHEMA_VERSION, "instance_id": store.instance_id() if which == "repository" else None,
               "generated": telemetry.iso(telemetry.now()), "level": pol["level"],
               "fields": sorted(set(pol["fields"]) - set(pol["redact"]) | {"galley_id"}),
               "galleys": aggregate(root, store, pol, until)}
    if payload["instance_id"] is None:
        payload.pop("instance_id")
    return sanitise(payload, store.cfg["floor"], ("title",) if pol.get("include-free-text") is True else ())


def cmd_share(root, store):
    pol = policy(store, "repository")
    if pol.get("share") != "aggregates":
        print("telemetry share: repository sharing is off (telemetry.repository.share) — nothing written")
        return 0
    payload = share_payload(root, store, "repository")
    store.ensure()  # the telemetry .gitignore keeps everything but shared/ out of git
    d = store.path(pol.get("path") or "shared") if not os.path.isabs(pol.get("path") or "") else pol["path"]
    out = os.path.join(d, "%s.json" % payload["instance_id"])
    telemetry.write_atomic(out, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print("telemetry share: wrote %s (%d galley row(s), fields: %s)" % (rel(root, out), len(payload["galleys"]),
          ", ".join(payload["fields"])))
    return 0


# ─── repository scope ────────────────────────────────────────────────────────

def repository_data(root, store):
    pol = policy(store, "repository")
    d = store.path(pol.get("path") or "shared")
    shares = {}
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".json"):
                s = telemetry.read_json(os.path.join(d, fn))
                if isinstance(s, dict) and s.get("instance_id"):
                    shares[s["instance_id"]] = (s, rel(root, os.path.join(d, fn)))
    expected = pol.get("instances")
    expected = [str(x) for x in expected] if isinstance(expected, list) else None
    present = sorted(shares)
    missing = sorted(set(expected or []) - set(present))
    complete = bool(expected) and not missing
    dq = []
    if expected is None:
        dq.append("expected instances unknown (telemetry.repository.instances): coverage cannot be complete")
    if missing:
        dq.append("missing shares from: %s" % ", ".join(missing))
    rows = {}
    for iid, (s, src) in shares.items():
        for r in s.get("galleys") or []:
            g = r.get("galley_id")
            row = rows.setdefault(g, {"galley_id": g, "tokens": None, "cost": None, "executions": None,
                                      "verification": None, "findings": None, "instances": [], "sources": []})
            row["instances"].append(iid)
            row["sources"].append(src)
            for k in ("tokens", "cost", "executions", "verification"):
                if r.get(k) is not None:
                    row[k] = round((row[k] or 0) + r[k], 6)
            if r.get("findings") is not None:  # findings come from the shared repository: the same everywhere
                row["findings"] = max(row["findings"] or 0, r["findings"])
    for row in rows.values():
        row["partial"] = not complete or set(row["instances"]) != set(expected or [])
    coverage = {"complete": complete, "instances_expected": expected, "instances_present": present, "missing": missing}
    return {"galleys": [rows[k] for k in sorted(rows, key=lambda x: x or "")]}, coverage, dq


# ─── envelope ────────────────────────────────────────────────────────────────

def envelope(root, scope, only=None, since=None, section=None):
    store = telemetry.Store(root, telemetry.load_config(root))
    if scope == "instance":
        data, dq = instance_data(root, store, only, since)
        coverage = {"complete": True, "instances_expected": None, "instances_present": None, "missing": []}
    elif scope == "repository":
        data, coverage, dq = repository_data(root, store)
    else:
        p = share_payload(root, store, "published")
        data = {"galleys": p["galleys"], "fields": p["fields"], "level": p["level"]}
        coverage = {"complete": True, "instances_expected": None, "instances_present": None, "missing": []}
        dq = ["preview only: nothing is transmitted"]
    if section:
        data = {k: data.get(k) for k in section}
    return {"schema_version": SCHEMA_VERSION, "generated": telemetry.iso(telemetry.now()), "scope": scope,
            "filters": {"galley": only, "since": since, "section": ",".join(section) if section else None},
            "coverage": coverage, "data_quality": dq, "data": data}


# ─── minimal JSON-schema check (stdlib) ──────────────────────────────────────

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool,
         "null": type(None)}


def validate(value, schema, path="$"):
    errs = []
    t = schema.get("type")
    if t:
        ts = t if isinstance(t, list) else [t]
        if not any(isinstance(value, TYPES[x]) and not (x in ("integer", "number") and isinstance(value, bool)) for x in ts):
            return ["%s: expected %s" % (path, "|".join(ts))]
    if "enum" in schema and value not in schema["enum"]:
        errs.append("%s: %r not in %s" % (path, value, schema["enum"]))
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errs.append("%s: missing %s" % (path, k))
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errs += validate(v, props[k], "%s.%s" % (path, k))
            elif schema.get("additionalProperties") is False:
                errs.append("%s: unexpected field %s" % (path, k))
            elif isinstance(schema.get("additionalProperties"), dict):
                errs += validate(v, schema["additionalProperties"], "%s.%s" % (path, k))
    if isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            errs += validate(v, schema["items"], "%s[%d]" % (path, i))
    return errs


def schema_for(scope):
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        s = json.load(fh)
    env = dict(s)
    props = dict(env["properties"])
    props["data"] = s["$defs"]["data_" + scope]
    env["properties"] = props
    return env


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress observe")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd")
    o = sub.add_parser("observe")
    o.add_argument("--scope", default="instance", choices=["instance", "repository", "published"])
    o.add_argument("--galley")
    o.add_argument("--since")
    o.add_argument("--section", choices=SECTIONS, action="append")
    o.add_argument("--json", action="store_true")
    sub.add_parser("share")
    v = sub.add_parser("validate")
    v.add_argument("file")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    if args.cmd == "observe":
        if args.since and not re.match(r"^\d{4}-\d{2}-\d{2}$", args.since):
            print("✗ --since takes YYYY-MM-DD")
            return 2
        env = envelope(root, args.scope, args.galley, args.since, args.section)
        print(json.dumps(env, indent=2, sort_keys=True))
        return 0
    if args.cmd == "share":
        store = telemetry.Store(root, telemetry.load_config(root))
        return cmd_share(root, store)
    if args.cmd == "validate":
        with open(args.file, encoding="utf-8") as fh:
            env = json.load(fh)
        errs = validate(env, schema_for(env.get("scope") if env.get("scope") in ("instance", "repository", "published") else "instance"))
        for e in errs:
            print("✗ " + e)
        print("observe envelope: %s" % ("valid" if not errs else "%d problem(s)" % len(errs)))
        return 1 if errs else 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
