#!/usr/bin/env python3
"""CodePress publishing — send selected, sanitised aggregates through an optional publisher adapter.

Usage (via `codepress telemetry`):
  publish.py --root R publish <adapter> [--confirm]     preview (default) or send the completed-day window
  publish.py --root R retry <adapter>                   send spooled payloads (each exactly once)
  publish.py --root R grant <adapter> --by NAME         record the human grant in codepress.md
  publish.py --root R revoke <adapter> --by NAME        clear it; spooled sends stop
  publish.py --root R retract <receipt-id> --by NAME --reason TEXT [--confirm]
  publish.py --root R receipts [<adapter>]

Nothing is sent unless every gate passes: the publisher is `enabled: true`, has a recorded grant, a
level of galley or slug (never session), and the adapter's own requirements are met (it reports each
unmet one). Without `--confirm` the exact payload and its sha256 are printed and nothing leaves the
machine. Receipts are metadata only (destination, record id, time, status, payload hash, idempotency
key, window) and are never pruned. An unavailable destination spools the payload locally; `retry`
sends it later. Publishing is never called by status, check, the lifecycle, telemetry or costs.

The adapter module (adapters/<name>/adapter.json "publish".module) implements contract 10:
  requirements(cfg, env) -> [reason, ...]      unmet requirements; empty means ready
  render(payload, ctx, cfg) -> str             the exact body to send (embeds payload_sha256)
  destination(cfg) -> str                      a content-free description, for receipts
  available(cfg, env) -> bool                  pre-flight
  send(body, ctx, cfg, env) -> {"status": sent|confirmed|conflict|unavailable, "record_id", "reason"}
Standard library only; nothing here names a destination.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402
import observe  # noqa: E402
import telemetry  # noqa: E402

ADAPTERS_DIR = os.path.join(HERE, "..", "adapters")
LEVELS = ("galley", "slug")


class Denied(Exception):
    pass


# ─── adapter and config ──────────────────────────────────────────────────────

def load_adapter(name):
    if not re.match(r"^[a-z0-9][a-z0-9_-]*$", name or ""):
        raise Denied("'%s' is not an adapter name" % name)
    d = os.path.join(ADAPTERS_DIR, name)
    spec = telemetry.read_json(os.path.join(d, "adapter.json")) or {}
    pub = spec.get("publish") if isinstance(spec.get("publish"), dict) else None
    if not pub or not re.match(r"^[A-Za-z0-9_-]+\.py$", pub.get("module") or ""):
        raise Denied("adapter '%s' declares no publisher (adapter.json \"publish\")" % name)
    path = os.path.join(d, pub["module"])
    sp = importlib.util.spec_from_file_location("codepress_publisher_" + name.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    return mod, pub


def publisher_cfg(store, name):
    pub = store.cfg.get("publish") if isinstance(store.cfg.get("publish"), dict) else {}
    cfg = pub.get(name)
    cfg = dict(cfg) if isinstance(cfg, dict) else {}
    cfg["_root"] = store.root
    return cfg


def gates(cfg, mod, env):
    """Every unmet condition, in a fixed order. Empty = ready to send."""
    out = []
    if cfg.get("enabled") is not True:
        out.append("publisher is not enabled (telemetry.publish.<adapter>.enabled: true)")
    if not cfg.get("granted_by") or not cfg.get("granted_on"):
        out.append("no recorded grant (codepress telemetry grant <adapter> --by <name>)")
    lvl = cfg.get("level") or "galley"
    if lvl not in LEVELS:
        out.append("level %r is not allowed: only galley or slug aggregates are published, never sessions" % lvl)
    out += list(mod.requirements(cfg, env))
    return out


def policy_for(store, cfg):
    pol = observe.policy(store, "published")
    for k in ("fields", "redact", "level", "include-free-text"):
        if cfg.get(k) is not None:
            pol[k] = cfg[k]
    pol["fields"] = [f for f in (pol.get("fields") or []) if f in observe.SHAREABLE]
    pol["redact"] = list(pol.get("redact") or [])
    return pol


def redact_deep(v, keys):
    if isinstance(v, dict):
        return {k: redact_deep(x, keys) for k, x in v.items() if k not in keys}
    if isinstance(v, list):
        return [redact_deep(x, keys) for x in v]
    return v


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def build(root, store, name, cfg, today=None):
    """(payload, sha256, window) for the cumulative window of completed UTC days."""
    pol = policy_for(store, cfg)
    if pol["level"] not in LEVELS:
        raise Denied("level %r is not allowed: only galley or slug aggregates are published, never sessions" % pol["level"])
    today = today or telemetry.now().astimezone(dt.timezone.utc).date()
    window_to = (today - dt.timedelta(days=1)).isoformat()
    starts = [ (e.get("started_at") or "")[:10] for e in telemetry.read_jsonl(store.path("executions.jsonl"))
               if e.get("started_at") and (e.get("started_at") or "")[:10] <= window_to]
    window_from = min(starts) if starts else window_to
    p = observe.share_payload(root, store, "published", pol=pol, until=today.isoformat())
    payload = {"schema_version": 1, "source": "codepress", "instance_id": store.instance_id(),
               "window": {"from": window_from, "to": window_to, "cumulative": True},
               "level": p["level"], "fields": p["fields"], "galleys": p["galleys"]}
    payload = redact_deep(payload, set(pol["redact"]))
    observe.sanitise(payload, store.cfg["floor"], ("title",) if pol.get("include-free-text") is True else ())
    return payload, hashlib.sha256(canonical(payload).encode()).hexdigest(), (window_from, window_to)


# ─── receipts and spool ──────────────────────────────────────────────────────

def receipts(store, name):
    latest = {}
    for r in telemetry.read_jsonl(store.path("receipts", "%s.jsonl" % name)):
        latest[r.get("receipt_id")] = r
    return latest


def receipt(store, name, **f):
    rec = {"schema_version": telemetry.SCHEMA_VERSION, "kind": "receipt", "at": telemetry.iso(telemetry.now()),
           "adapter": name}
    rec.update({k: v for k, v in f.items() if v is not None})
    rec["receipt_id"] = rec.get("receipt_id") or uuid.uuid4().hex[:12]
    store.append(os.path.join("receipts", "%s.jsonl" % name), "receipt", [rec])
    return rec


def spool_dir(store, name):
    return store.path("outbox", name)


def spool(store, name, key, body, rid):
    d = spool_dir(store, name)
    os.makedirs(d, exist_ok=True)
    telemetry.write_atomic(os.path.join(d, "%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", key)),
                           json.dumps({"idempotency_key": key, "receipt_id": rid, "body": body}) + "\n")


def spooled(store, name):
    d = spool_dir(store, name)
    if not os.path.isdir(d):
        return []
    return [(os.path.join(d, fn), telemetry.read_json(os.path.join(d, fn)) or {}) for fn in sorted(os.listdir(d))
            if fn.endswith(".json")]


# ─── commands ────────────────────────────────────────────────────────────────

def deny(reasons):
    print("✗ publish denied — nothing was sent:")
    for r in reasons:
        print("  - %s" % r)
    return 1


def cmd_publish(root, store, name, confirm, env, today=None):
    mod, spec = load_adapter(name)
    cfg = publisher_cfg(store, name)
    try:
        payload, digest, (wf, wt) = build(root, store, name, cfg, today)
    except Denied as e:
        return deny([str(e)])
    ctx = {"payload_sha256": digest, "instance_id": payload["instance_id"], "window_to": wt}
    body = mod.render(payload, ctx, cfg)
    key = "%s:%s:%s" % (name, payload["instance_id"], wt)
    if not confirm:
        print("publish %s — preview (nothing sent; add --confirm to send)" % name)
        print("payload_sha256: %s" % digest)
        print("idempotency_key: %s" % key)
        print("window: %s .. %s (completed UTC days, cumulative)" % (wf, wt))
        print("--- body ---")
        print(body)
        print("--- end ---")
        problems = gates(cfg, mod, env)
        if problems:
            print("would be denied:")
            for r in problems:
                print("  - %s" % r)
        receipt(store, name, status="previewed", destination=mod.destination(cfg), payload_sha256=digest,
                idempotency_key=key, window_from=wf, window_to=wt)
        return 0
    problems = gates(cfg, mod, env)
    if problems:
        return deny(problems)
    for r in receipts(store, name).values():
        if r.get("idempotency_key") == key and r.get("status") in ("sent", "confirmed") and r.get("payload_sha256") == digest:
            res = mod.send(body, dict(ctx, readback_only=True), cfg, env)
            st = "confirmed" if res.get("status") == "confirmed" else r["status"]
            receipt(store, name, receipt_id=r["receipt_id"], status=st, destination=r.get("destination"),
                    record_id=r.get("record_id"), payload_sha256=digest, idempotency_key=key, window_from=wf, window_to=wt)
            print("publish %s: window %s already published — nothing new sent (receipt %s %s)" % (name, wt, r["receipt_id"], st))
            return 0
    pending = [i.get("receipt_id") for _, i in spooled(store, name) if i.get("idempotency_key") == key]
    return deliver(store, name, mod, cfg, env, body, ctx, key, digest, wf, wt, pending[0] if pending else None)


def deliver(store, name, mod, cfg, env, body, ctx, key, digest, wf, wt, rid, spool_path=None):
    dest = mod.destination(cfg)
    res = mod.send(body, ctx, cfg, env) if mod.available(cfg, env) else {"status": "unavailable", "reason": "pre-flight failed"}
    st = res.get("status")
    if st == "unavailable":
        r = receipt(store, name, receipt_id=rid, status="spooled", destination=dest, payload_sha256=digest,
                    idempotency_key=key, window_from=wf, window_to=wt, reason=(res.get("reason") or "")[:200])
        if not spool_path:
            spool(store, name, key, body, r["receipt_id"])
        print("publish %s: destination unavailable (%s) — spooled; run `codepress telemetry retry %s`" % (
            name, res.get("reason"), name))
        return 0
    r = receipt(store, name, receipt_id=rid, status=st, destination=dest, record_id=res.get("record_id"),
                payload_sha256=digest, idempotency_key=key, window_from=wf, window_to=wt,
                reason=(res.get("reason") or "")[:200] or None)
    spool_path = spool_path or os.path.join(spool_dir(store, name), "%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", key))
    if os.path.exists(spool_path):
        os.remove(spool_path)
    if st == "failed":
        print("✗ publish %s: failed (%s) — nothing spooled (receipt %s)" % (name, res.get("reason"), r["receipt_id"]))
        return 1
    if st == "conflict":
        print("✗ publish %s: conflict — a different payload already exists for %s; nothing overwritten (receipt %s)" % (
            name, wt, r["receipt_id"]))
        return 1
    print("publish %s: %s (receipt %s, sha256 %s)" % (name, st, r["receipt_id"], digest[:16]))
    return 0


def cmd_retry(store, name, env):
    mod, _ = load_adapter(name)
    cfg = publisher_cfg(store, name)
    items = spooled(store, name)
    if not items:
        print("retry %s: nothing spooled" % name)
        return 0
    problems = gates(cfg, mod, env)
    if problems:
        return deny(problems)
    rc = 0
    for path, item in items:
        body = item.get("body") or ""
        m = re.search(r"payload_sha256[\"']?\s*[:=]\s*[\"']?([0-9a-f]{64})", body)
        digest = m.group(1) if m else None
        key = item.get("idempotency_key")
        wt = key.rsplit(":", 1)[-1] if key else None
        prev = receipts(store, name).get(item.get("receipt_id")) or {}
        ctx = {"payload_sha256": digest, "window_to": wt}
        rc |= deliver(store, name, mod, cfg, env, body, ctx, key, digest, prev.get("window_from"), wt,
                      item.get("receipt_id"), spool_path=path)
    return rc


# grant/revoke edit telemetry.publish.<adapter> in codepress.md, the same way `galley approve` records approval.

def config_path(root):
    for fn in ("codepress.md", "config.md"):
        p = os.path.join(root, ".codepress", "system", fn)
        if os.path.isfile(p):
            return p
    raise Denied("no .codepress/system/codepress.md")


def set_publisher_keys(root, name, values):
    p = config_path(root)
    lines = open(p, encoding="utf-8").read().split("\n")
    def find(start, end, indent, key):
        for i in range(start, end):
            if re.match(r"^%s%s:\s*(#.*)?$" % (" " * indent, re.escape(key)), lines[i]) or \
               re.match(r"^%s%s:\s" % (" " * indent, re.escape(key)), lines[i]):
                return i
        return None
    def block_end(i, indent):
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j].startswith(" " * (indent + 1))):
            if lines[j].startswith("```"):
                break
            j += 1
        return j
    t = find(0, len(lines), 0, "telemetry")
    if t is None:
        lines += ["", "telemetry:"]
        t = len(lines) - 1
    pb = find(t + 1, block_end(t, 0), 2, "publish")
    if pb is None:
        pb = block_end(t, 0)
        lines.insert(pb, "  publish:")
    ad = find(pb + 1, block_end(pb, 2), 4, name)
    if ad is None:
        at = block_end(pb, 2)
        lines.insert(at, "    %s:" % name)
        ad = at
    for k, v in values.items():
        end = block_end(ad, 4)
        i = find(ad + 1, end, 6, k)
        line = "      %s: %s" % (k, "" if v is None else v)
        line = line.rstrip()
        if i is None:
            lines.insert(end, line)
        else:
            lines[i] = line
    telemetry.write_atomic(p, "\n".join(lines))


def cmd_grant(root, store, name, by, revoke=False):
    load_adapter(name)
    by = re.sub(r"[^\w .@'-]", " ", by or "").strip()[:100]
    if not by:
        print("✗ --by <name> is required")
        return 2
    if revoke:
        set_publisher_keys(root, name, {"enabled": "false", "granted_by": None, "granted_on": None})
        n = 0
        for path, item in spooled(store, name):
            receipt(store, name, receipt_id=item.get("receipt_id"), status="revoked", idempotency_key=item.get("idempotency_key"),
                    reason="grant revoked by %s" % by[:80])
            os.remove(path)
            n += 1
        telemetry_audit(store, "revoke", name, by)
        print("publish %s: grant revoked by %s; %d spooled payload(s) discarded" % (name, by, n))
        return 0
    today = telemetry.now().astimezone(dt.timezone.utc).date().isoformat()
    set_publisher_keys(root, name, {"granted_by": by, "granted_on": today})
    telemetry_audit(store, "grant", name, by)
    print("publish %s: granted by %s on %s (the publisher still needs enabled: true and its own requirements)" % (name, by, today))
    return 0


def telemetry_audit(store, action, name, by):
    store.append("audit.jsonl", "audit", [{"schema_version": telemetry.SCHEMA_VERSION, "kind": "audit",
                                           "at": telemetry.iso(telemetry.now()), "action": "publish-" + action,
                                           "by": by[:100], "refs": {"adapter": name}}])


def cmd_retract(root, store, rid, by, reason, confirm, env):
    for name in sorted(os.listdir(store.path("receipts"))) if os.path.isdir(store.path("receipts")) else []:
        adapter = name[:-6]
        r = receipts(store, adapter).get(rid)
        if not r:
            continue
        if not by or not reason:
            print("✗ --by and --reason are required")
            return 2
        mod, _ = load_adapter(adapter)
        cfg = publisher_cfg(store, adapter)
        payload = {"schema_version": 1, "source": "codepress", "retracts": {"receipt_id": rid,
                   "payload_sha256": r.get("payload_sha256"), "window_to": r.get("window_to")}}
        digest = hashlib.sha256(canonical(payload).encode()).hexdigest()
        ctx = {"payload_sha256": digest, "instance_id": store.instance_id(), "window_to": r.get("window_to"), "retraction": True}
        body = mod.render(payload, ctx, cfg)
        if not confirm:
            print("retract %s — preview (nothing sent; add --confirm)\n--- body ---\n%s\n--- end ---" % (rid, body))
            return 0
        problems = gates(cfg, mod, env)
        if problems:
            return deny(problems)
        res = mod.send(body, ctx, cfg, env)
        receipt(store, adapter, status="retracted" if res.get("status") in ("sent", "confirmed") else "failed",
                destination=mod.destination(cfg), record_id=res.get("record_id"), payload_sha256=digest,
                idempotency_key="retract:%s" % rid, reason=("by %s: %s" % (by, reason))[:200], refs={"retracts": rid})
        print("retract %s: %s. Published records cannot be deleted from here; see the adapter README." % (rid, res.get("status")))
        return 0
    print("✗ no receipt %s" % rid)
    return 2


def cmd_receipts(store, name):
    d = store.path("receipts")
    names = [name] if name else ([f[:-6] for f in sorted(os.listdir(d)) if f.endswith(".jsonl")] if os.path.isdir(d) else [])
    for n in names:
        for r in receipts(store, n).values():
            print("%s  %-9s %-10s %s  %s  %s" % (r.get("at"), n, r.get("status"), r.get("receipt_id"),
                  (r.get("payload_sha256") or "")[:16], r.get("idempotency_key") or ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress telemetry")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("publish"); p.add_argument("adapter"); p.add_argument("--confirm", action="store_true")
    r = sub.add_parser("retry"); r.add_argument("adapter")
    for n in ("grant", "revoke"):
        g = sub.add_parser(n); g.add_argument("adapter"); g.add_argument("--by")
    x = sub.add_parser("retract"); x.add_argument("receipt"); x.add_argument("--by"); x.add_argument("--reason")
    x.add_argument("--confirm", action="store_true")
    rc = sub.add_parser("receipts"); rc.add_argument("adapter", nargs="?")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    store = telemetry.Store(root, telemetry.load_config(root))
    env = dict(os.environ)
    try:
        if args.cmd == "publish":
            return cmd_publish(root, store, args.adapter, args.confirm, env)
        if args.cmd == "retry":
            return cmd_retry(store, args.adapter, env)
        if args.cmd in ("grant", "revoke"):
            return cmd_grant(root, store, args.adapter, args.by, args.cmd == "revoke")
        if args.cmd == "retract":
            return cmd_retract(root, store, args.receipt, args.by, args.reason, args.confirm, env)
        if args.cmd == "receipts":
            return cmd_receipts(store, args.adapter)
    except Denied as e:
        return deny([str(e)])
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
