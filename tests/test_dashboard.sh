#!/usr/bin/env bash
# CP08: the optional reference dashboard renders the read model honestly and nothing depends on it.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
source "$(dirname "${BASH_SOURCE[0]}")/observe_fixture.sh"
TESTS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# section <html> <id> — the HTML of one view, up to the next <h2
section() { printf '%s' "$1" | python3 -c 'import sys,re; h=sys.stdin.read(); i=h.find("<h2 id=\"%s\">" % sys.argv[1]); j=h.find("<h2", i+4); print(h[i:j] if i>=0 else "")' "$2"; }

test_missing_not_rendered_as_zero() {
  local d; d=$(obs_rich_project)
  # 1. live read model: estimated / missing usage stays missing
  cp_run "$d" dashboard --render
  eq "render: exit 0" "$RC" "0"
  local h="$OUT"
  has "render: html page" "$h" "<title>CodePress Dashboard</title>"
  local v; for v in delivery execution economics quality intelligence portfolio; do
    has "view present: $v" "$h" "id=\"$v\""
  done
  has "drill-down: galley anchor" "$h" 'id="g-g-done"'
  has "drill-down: slug anchor" "$h" 'id="s-g-done-d1"'
  has "drill-down: execution anchor" "$h" 'id="e-g-done-ex1"'
  has "drill-down: evidence path" "$h" "executions.jsonl#ex1"
  has "drill-down: back to portfolio" "$h" 'href="#portfolio"'
  local ex; ex=$(section "$h" execution)
  has "missing tokens render as —" "$ex" "<td><span class=\"missing\" title=\"no data\">—</span></td>"
  # 2. a saved envelope with gaps: nulls, a missing section, stale and incomplete coverage
  python3 - "$TESTS_DIR/fixtures/observe-v1.json" "$d/env.json" <<'PY'
import json, sys
env = json.load(open(sys.argv[1]))
env["generated"] = "2026-01-01T00:00:00Z"
env["coverage"] = {"complete": False, "instances_expected": 2, "instances_present": 1, "missing": ["instB"]}
env["data_quality"] = ["telemetry ingest has not run"]
d = env["data"]
del d["patterns"]
for c in d["costs"]:
    c["consumed"] = {"amount": None, "tokens": None, "source": None, "from": {}}
    c["cache_savings"] = None
for m in d["metrics"]:
    m["value"] = None
for v in d["verification"]:
    v["tickets"] = None
json.dump(env, open(sys.argv[2], "w"))
PY
  cp_run "$d" dashboard --from "$d/env.json"
  h="$OUT"
  has "banner: partial (missing section named)" "$h" "Partial read model: no data for patterns"
  has "banner: stale" "$h" "Stale: this read model was generated 2026-01-01T00:00:00Z"
  has "banner: incomplete coverage" "$h" "missing instances instB"
  has "banner: data quality" "$h" "telemetry ingest has not run"
  local eco qual; eco=$(section "$h" economics); qual=$(section "$h" quality)
  lacks "economics: null cost is not \$0" "$eco" '$0.0000'
  lacks "economics: null value is not 0" "$eco" "<td>0</td>"
  has "economics: null shown as —" "$eco" "no data"
  lacks "quality: null tickets are not 0" "$qual" "<td>0</td>"
  lacks "nothing renders NaN/None/null" "$h" ">None<"
  # 3. escaping: read-model strings never become markup
  python3 -c 'import json,sys; e=json.load(open(sys.argv[1])); e["data"]["galleys"][0]["next_action"]="<script>x</script>"; json.dump(e,open(sys.argv[1],"w"))' "$d/env.json"
  cp_run "$d" dashboard --from "$d/env.json"
  lacks "escapes read-model text" "$OUT" "<script>x</script>"
}

test_lifecycle_runs_without_dashboard() {
  local d; d=$(obs_rich_project)
  local inst; inst=$(mktemp -d); CLEANUP+=("$inst")
  cp "$REPO_ROOT/codepress" "$inst/codepress"
  mkdir -p "$inst/.codepress"; cp -R "$REPO_ROOT/.codepress/system" "$inst/.codepress/system"
  rm "$inst/.codepress/system/lib/dashboard.py"
  local cmd full bare
  for cmd in "status" "status --json --galleys" "lint" "observe --json" "costs g-done" "telemetry list" "galley list"; do
    full=$(cd "$d" && "$CODEPRESS" $cmd 2>&1 | sed -e 's/"generated": "[^"]*"/"generated": "<ts>"/' -e 's/"days_since_activity": [0-9]*/<n>/g'; echo "rc=${PIPESTATUS[0]}")
    bare=$(cd "$d" && "$inst/codepress" $cmd 2>&1 | sed -e 's/"generated": "[^"]*"/"generated": "<ts>"/' -e 's/"days_since_activity": [0-9]*/<n>/g'; echo "rc=${PIPESTATUS[0]}")
    eq "without dashboard.py: '$cmd' unchanged" "$bare" "$full"
  done
  cp_run "$d" dashboard --render; local ok=$RC
  RC=0; OUT=$(cd "$d" && "$inst/codepress" dashboard --render 2>&1) || RC=$?
  eq "without dashboard.py: dashboard says it is optional" "$RC" "1"
  has "without dashboard.py: clear message" "$OUT" "not installed (optional"
  eq "with it: renders" "$ok" "0"
  lacks "no core module imports the dashboard" "$(grep -l 'import dashboard\|from dashboard' "$REPO_ROOT"/.codepress/system/lib/*.py 2>/dev/null || true)" ".py"
}

# Found in the CP08 demo on real data: millisecond timestamps, metric units, reported-zero costs,
# the main thread shown as unknown, and executions not reachable from their slug.
test_live_drilldown_and_units() {
  local d; d=$(obs_rich_project)
  cp_run "$d" dashboard --render
  local h="$OUT"
  lacks "fresh read model (millisecond timestamp): no age banner" "$h" "Unknown age"
  lacks "fresh read model: not stale" "$h" "Stale:"
  local eco; eco=$(section "$h" economics)
  has "metric: ratio as a percentage" "$eco" "100%"
  has "metric: interventions per execution, not a percentage" "$eco" "0.33 per execution"
  has "metric: rework per closed slug" "$eco" "per closed slug"
  local ex; ex=$(section "$h" execution)
  has "execution view: one row per execution" "$ex" 'href="#e-g-done-ex1"'
  has "execution view: links to its slug" "$ex" 'href="#s-g-done-d1"'
  has "execution view: agent" "$ex" "implementation-engineer"
  has "execution view: main thread named, not unknown" "$ex" "main thread"
  has "execution view: actual cost" "$ex" '$0.2040'
  local slug; slug=$(printf '%s' "$h" | python3 -c 'import sys; h=sys.stdin.read(); i=h.find("id=\"s-g-done-d1\""); print(h[i:h.find("</section>", i)])')
  has "slug drill-down lists its executions" "$slug" 'href="#e-g-done-ex1"'
  local xs; xs=$(printf '%s' "$h" | python3 -c 'import sys; h=sys.stdin.read(); i=h.find("id=\"e-g-done-ex1\""); print(h[i:h.find("</section>", i)])')
  has "execution drill-down: up to its slug" "$xs" 'href="#s-g-done-d1"'
  has "execution drill-down: up to its galley" "$xs" 'href="#g-g-done"'
  has "execution drill-down: evidence" "$xs" "executions.jsonl#ex1"
  has "execution drill-down: tokens" "$xs" "10,000"
  lacks "execution drill-down: no session id" "$xs" "sA"
  # a reported $0 alongside tokens is shown as reported, and flagged
  python3 - "$TESTS_DIR/fixtures/observe-v1.json" "$d/env.json" <<'PY'
import json, sys
env = json.load(open(sys.argv[1]))
c = env["data"]["costs"][0]
c["consumed"] = {"amount": 0.0, "tokens": 900, "source": "signals", "from": {"self-reported": 1}}
c["anomalies"] = [{"slug": "s1", "file": "x.md", "flags": ["zero_cost_with_tokens"]}]
json.dump(env, open(sys.argv[2], "w"))
PY
  cp_run "$d" dashboard --from "$d/env.json"
  has "reported zero cost: flagged" "$(section "$OUT" economics)" "reported \$0 with tokens"
}

test_missing_not_rendered_as_zero
test_live_drilldown_and_units
test_lifecycle_runs_without_dashboard
summary
