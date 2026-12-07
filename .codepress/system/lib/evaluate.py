#!/usr/bin/env python3
"""CodePress evaluation — score one attempt at a benchmark, and compare configurations fairly.

Usage (via `codepress eval`):
  evaluate.py --root R run --bench DIR --galley G --config LABEL [--no-gates] [--json]
  evaluate.py --root R compare --bench ID --config A --config B [--json]
  evaluate.py --root R list [--json]

A benchmark is a small shaped galley spec (DIR/galley.md, frontmatter `benchmark:` and `kind:`); the attempt
is galley G in this project, built under configuration LABEL (engine, agents, models — whatever is being
compared). `run` reads the attempt through the read model (`observe`) and the verify gates (`codepress check`)
and appends one `eval` record to the local telemetry store (evals.jsonl, schema/execution.schema.yaml):
correctness, AC completion, verification, findings, cost with its basis, cycle time, rework and human
interventions. Unknown is null, never 0, and is named in data_quality.

`compare` puts the latest record per configuration side by side, and refuses when the records were made
against different benchmark specs (benchmark_sha) — a comparison is only fair on the same task.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402
import observe  # noqa: E402
import telemetry  # noqa: E402

DIMENSIONS = ("correctness", "acceptance", "verification", "findings", "cost", "cycle_time_days", "rework",
              "interventions")


class EvalError(Exception):
    pass


def benchmark(path):
    p = os.path.join(path, "galley.md") if os.path.isdir(path) else path
    try:
        text = open(p, encoding="utf-8").read()
    except OSError:
        raise EvalError("no benchmark spec at %s" % p)
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    fm = miniyaml.loads(m.group(1)) if m else {}
    bid = fm.get("benchmark") or os.path.basename(os.path.dirname(os.path.abspath(p)))
    if not telemetry.safe(str(bid)):
        raise EvalError("benchmark id %r is not id-like" % bid)
    body = text[m.end():] if m else text
    norm = "\n".join(l.rstrip() for l in body.strip().splitlines())
    return {"id": str(bid), "kind": fm.get("kind"), "sha": hashlib.sha256(norm.encode()).hexdigest()}


def correctness(root, galley, use_gates):
    if not use_gates:
        return None, "correctness not measured (--no-gates)"
    cli = os.environ.get("CODEPRESS_BIN")
    if not cli:
        return None, "correctness not measured: CODEPRESS_BIN unset (run via `codepress eval`)"
    r = subprocess.run([cli, "check", galley], cwd=root, capture_output=True, text=True)
    return r.returncode == 0, None


def evaluate(root, store, bench, galley, config, use_gates=True):
    env = observe.envelope(root, "instance", only=galley)
    d = env["data"]
    g = next((r for r in d["galleys"] if galley in (r.get("id"), r.get("dir"))), None)
    if not g:
        raise EvalError("no galley %s in this project" % galley)
    dq = list(env.get("data_quality") or [])
    ok, note = correctness(root, galley, use_gates)
    if note:
        dq.append(note)
    slugs = d.get("slugs") or []
    acs = dict(g.get("acceptance") or {})
    acs_slug = {"ticked": sum((s.get("acceptance") or {}).get("ticked") or 0 for s in slugs),
                "total": sum((s.get("acceptance") or {}).get("total") or 0 for s in slugs)}
    total = (acs.get("total") or 0) + acs_slug["total"]
    acceptance = {"galley_ticked": acs.get("ticked"), "galley_total": acs.get("total"),
                  "slug_ticked": acs_slug["ticked"], "slug_total": acs_slug["total"],
                  "ratio": round(((acs.get("ticked") or 0) + acs_slug["ticked"]) / float(total), 3) if total else None}
    v = (d.get("verification") or [{}])[0]
    verification = {"verified": bool(v.get("verified_by")) if v else None, "verified_by": v.get("verified_by"),
                    "tickets": v.get("tickets")}
    fs = d.get("findings") or []
    sev = {}
    for f in fs:
        sev[f.get("severity") or "unknown"] = sev.get(f.get("severity") or "unknown", 0) + 1
    findings = {"total": len(fs), "by_severity": sev}
    c = (d.get("costs") or [{}])[0]
    con = c.get("consumed") or {}
    basis = [b for b in ("actual", "self-reported", "estimated") if ((c.get("basis") or {}).get(b) or {}).get("records")]
    cost = {"tokens": con.get("tokens"), "amount": con.get("amount"), "currency": c.get("currency"),
            "basis": basis[0] if basis else "missing", "source": con.get("source")}
    if not basis:
        cost["tokens"] = cost["amount"] = None
        dq.append("cost missing: no priced telemetry or cost signals")
    ct = [m for m in d.get("metrics") or [] if m.get("id") == "average_cycle_time_days"]
    cycle = ct[0]["value"] if ct else None
    if cycle is None:
        lint, project = observe.project_of(root)
        gg = project.galley_by_name(galley)
        cycle = observe._days(gg.fm.get("created"), g.get("last_activity") or "") if gg and gg.fm.get("created") else None
    if cycle is None:
        dq.append("cycle time unknown: needs created and last-activity dates")
    rw = [f for f in fs if f.get("category") == "rework" or f.get("rework_cost") not in (None, 0)]
    rcost = [f.get("rework_cost") for f in rw if isinstance(f.get("rework_cost"), (int, float))]
    rework = {"findings": len(rw), "cost": round(sum(rcost), 6) if rcost else None}
    ex = d.get("executions") or []
    hi = [e.get("human_interventions") for e in ex if e.get("human_interventions") is not None]
    interventions = sum(hi) if hi else None
    if interventions is None:
        dq.append("interventions unknown: no executions with intervention counts")
    rec = {"schema_version": telemetry.SCHEMA_VERSION, "kind": "eval", "eval_id": uuid.uuid4().hex[:12],
           "at": telemetry.iso(telemetry.now()), "benchmark_id": bench["id"], "benchmark_kind": bench["kind"],
           "benchmark_sha": bench["sha"], "config": config, "galley_id": g.get("id"),
           "correctness": ok, "acceptance": acceptance, "verification": verification, "findings": findings,
           "cost": cost, "cycle_time_days": cycle, "rework": rework, "interventions": interventions,
           "data_quality": dq}
    store.append("evals.jsonl", "eval", [rec])
    return rec


def latest(store, bench_id, config):
    rows = [r for r in telemetry.read_jsonl(store.path("evals.jsonl"))
            if r.get("benchmark_id") == bench_id and r.get("config") == config]
    return rows[-1] if rows else None


def flat(rec):
    a, v, f, c, r = (rec.get(k) or {} for k in ("acceptance", "verification", "findings", "cost", "rework"))
    return [("correctness (gates pass)", rec.get("correctness")),
            ("acceptance ratio", a.get("ratio")),
            ("verified independently", v.get("verified")),
            ("verification tickets", v.get("tickets")),
            ("findings", f.get("total")),
            ("cost tokens (input+output)", c.get("tokens")),
            ("cost amount", c.get("amount")),
            ("cost basis", c.get("basis")),
            ("cycle time (days)", rec.get("cycle_time_days")),
            ("rework findings", r.get("findings")),
            ("human interventions", rec.get("interventions"))]


def compare(store, bench_id, configs):
    if len(configs) < 2 or len(set(configs)) != len(configs):
        raise EvalError("compare needs two or more distinct --config labels")
    recs = []
    for cfg in configs:
        r = latest(store, bench_id, cfg)
        if not r:
            raise EvalError("no eval record for benchmark %s, config %s" % (bench_id, cfg))
        recs.append(r)
    shas = {r["benchmark_sha"] for r in recs}
    if len(shas) > 1:
        raise EvalError("not comparable: the records were made against different benchmark specs (%s)" %
                        ", ".join(sorted(s[:12] for s in shas)))
    return recs


def show(v):
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v)


def print_compare(recs):
    w = 28
    print("eval compare — benchmark %s (%s), spec %s" % (recs[0]["benchmark_id"], recs[0].get("benchmark_kind") or "—",
                                                        recs[0]["benchmark_sha"][:12]))
    print("%-*s %s" % (w, "", "  ".join("%-18s" % r["config"] for r in recs)))
    rows = [flat(r) for r in recs]
    for i, (label, _) in enumerate(rows[0]):
        print("%-*s %s" % (w, label, "  ".join("%-18s" % show(rw[i][1]) for rw in rows)))
    for r in recs:
        for q in r.get("data_quality") or []:
            print("  data quality [%s]: %s" % (r["config"], q))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress eval")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--bench", required=True)
    r.add_argument("--galley", required=True)
    r.add_argument("--config", required=True)
    r.add_argument("--no-gates", action="store_true")
    r.add_argument("--json", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("--bench", required=True)
    c.add_argument("--config", action="append", default=[])
    c.add_argument("--json", action="store_true")
    l = sub.add_parser("list")
    l.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    store = telemetry.Store(root, telemetry.load_config(root))
    try:
        if a.cmd == "run":
            if not telemetry.safe(a.config):
                raise EvalError("config label %r is not id-like" % a.config)
            rec = evaluate(root, store, benchmark(a.bench), a.galley, a.config, not a.no_gates)
            if a.json:
                print(json.dumps(rec, indent=2, sort_keys=True))
            else:
                print("eval %s: benchmark %s, config %s, galley %s" % (rec["eval_id"], rec["benchmark_id"], rec["config"],
                                                                       rec["galley_id"]))
                for label, v in flat(rec):
                    print("  %-28s %s" % (label, show(v)))
                for q in rec["data_quality"]:
                    print("  data quality: %s" % q)
            return 0
        if a.cmd == "compare":
            recs = compare(store, a.bench, a.config)
            if a.json:
                print(json.dumps({"benchmark_id": a.bench, "benchmark_sha": recs[0]["benchmark_sha"],
                                  "dimensions": [k for k, _ in flat(recs[0])],
                                  "configs": {r["config"]: dict(flat(r)) for r in recs},
                                  "data_quality": {r["config"]: r.get("data_quality") or [] for r in recs}},
                                 indent=2, sort_keys=True))
            else:
                print_compare(recs)
            return 0
        if a.cmd == "list":
            rows = telemetry.read_jsonl(store.path("evals.jsonl"))
            if a.json:
                print(json.dumps(rows, indent=2, sort_keys=True))
            for x in rows if not a.json else []:
                print("%s  %s  %-14s %-16s %s" % (x.get("at"), x.get("eval_id"), x.get("benchmark_id"), x.get("config"),
                                                  x.get("galley_id")))
            return 0
    except EvalError as e:
        print("✗ %s" % e)
        return 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
