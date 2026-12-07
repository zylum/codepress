#!/usr/bin/env python3
"""Reference consumer of the CodePress read model (docs/observability.md).

Reads one `codepress observe --json` envelope from a file argument or stdin, and nothing else:
no CodePress file, no telemetry directory. Prints delivery, cost, quality and intelligence
summaries as JSON. Standard library only; copy it as a starting point for a dashboard or feed.
"""
import json
import sys


def main(argv):
    env = json.load(open(argv[1], encoding="utf-8")) if len(argv) > 1 else json.load(sys.stdin)
    if env.get("schema_version") != 1:
        raise SystemExit("unsupported read model schema_version %r" % env.get("schema_version"))
    d = env.get("data") or {}
    galleys, costs = d.get("galleys") or [], d.get("costs") or []
    by_status = {}
    for g in galleys:
        by_status[g["status"]] = by_status.get(g["status"], 0) + 1
    actual = [c["basis"]["actual"]["amount"] for c in costs if c["basis"]["actual"]["records"]]
    findings = d.get("findings") or []
    sev = {}
    for f in findings:
        sev[f.get("severity")] = sev.get(f.get("severity"), 0) + 1
    out = {
        "scope": env["scope"],
        "coverage_complete": env["coverage"]["complete"],
        "data_quality": env["data_quality"],
        "delivery": {"galleys_by_status": by_status, "pending": len(d.get("pending") or []),
                     "needs_human": len([p for p in d.get("pending") or [] if p["needs_human"]])},
        "cost": {"actual_total": round(sum(actual), 4) if actual else None,       # null = unknown, never 0
                 "galleys_over_budget": [c["galley_id"] for c in costs
                                         if c["budget"]["tokens"] is not None and c["consumed"]["tokens"] > c["budget"]["tokens"]]},
        "quality": {"findings_by_severity": sev,
                    "verified": len([v for v in d.get("verification") or [] if v["verified_by"]])},
        "intelligence": {"signals": len(d.get("signals") or []), "patterns": len(d.get("patterns") or []),
                         "metrics": {m["id"]: m["value"] for m in d.get("metrics") or []}},
    }
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
