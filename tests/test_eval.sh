#!/usr/bin/env bash
# CP09: benchmark attempts are scored on quality and cost together, and only compared like for like.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
source "$(dirname "${BASH_SOURCE[0]}")/observe_fixture.sh"
TESTS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BENCH="$TESTS_DIR/fixtures/bench"

jget() { python3 -c 'import json,sys; d=json.load(sys.stdin)
for k in sys.argv[1].split("."): d=d[k] if isinstance(d,dict) else d[int(k)]
print(json.dumps(d, sort_keys=True))' "$1"; }

test_eval_records_quality_and_cost() {
  local d; d=$(obs_rich_project)
  (cd "$d" && git init -q && git config user.email t@e.com && git config user.name Tester && git add -A && git commit -q -m fixture)
  local k; for k in simple-feature multi-file-feature architecture api security-sensitive bug-fix documentation refactor; do
    assert "benchmark present: $k" test -s "$BENCH/$k/galley.md"
  done
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley g-done --config baseline --json
  eq "run: exit 0" "$RC" "0"
  local r="$OUT"
  eq "benchmark id" "$(printf '%s' "$r" | jget benchmark_id)" '"bug-fix"'
  eq "config label" "$(printf '%s' "$r" | jget config)" '"baseline"'
  eq "correctness: verify gates pass" "$(printf '%s' "$r" | jget correctness)" "true"
  eq "AC completion recorded" "$(printf '%s' "$r" | jget acceptance.galley_total)" "1"
  eq "verification: independent verdict" "$(printf '%s' "$r" | jget verification.verified_by)" '"eng2"'
  eq "verification tickets" "$(printf '%s' "$r" | jget verification.tickets)" "1"
  eq "findings by severity" "$(printf '%s' "$r" | jget findings)" '{"by_severity": {"medium": 1}, "total": 1}'
  eq "cost basis is actual" "$(printf '%s' "$r" | jget cost.basis)" '"actual"'
  eq "cost tokens (input+output)" "$(printf '%s' "$r" | jget cost.tokens)" "10000"
  eq "cost amount" "$(printf '%s' "$r" | jget cost.amount)" "0.204"
  assert "cycle time is a number" python3 -c "import sys,json; v=json.loads(sys.argv[1])['cycle_time_days']; sys.exit(0 if isinstance(v,(int,float)) else 1)" "$r"
  eq "rework from findings" "$(printf '%s' "$r" | jget rework.findings)" "1"
  eq "human interventions" "$(printf '%s' "$r" | jget interventions)" "1"
  assert "stored as an eval record in the local store" test -s "$d/.codepress/telemetry/evals.jsonl"
  lacks "no free text stored" "$(cat "$d/.codepress/telemetry/evals.jsonl")" "seen in review"
  # unknowns are null and named, never 0
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley g-shaped --config baseline --no-gates --json
  r="$OUT"
  eq "no gates: correctness null" "$(printf '%s' "$r" | jget correctness)" "null"
  eq "no telemetry: cost tokens null" "$(printf '%s' "$r" | jget cost.tokens)" "null"
  eq "no telemetry: cost basis missing" "$(printf '%s' "$r" | jget cost.basis)" '"missing"'
  eq "no executions: interventions null" "$(printf '%s' "$r" | jget interventions)" "null"
  has "data quality names the gaps" "$r" "cost missing"
  has "data quality: correctness" "$r" "correctness not measured"
  # a failing gate is incorrect
  sed -i.bak 's/check: true/check: false/' "$d/.codepress/product/galleys/g-done/galley.md"
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley g-done --config broken --json
  eq "failing gates: correctness false" "$(printf '%s' "$OUT" | jget correctness)" "false"
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley nope --config baseline
  eq "unknown galley: refused" "$RC" "1"
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley g-done --config "has spaces"
  has "config label must be id-like" "$OUT" "not id-like"
}

test_configs_comparable() {
  local d; d=$(obs_rich_project)
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley g-done --config opus-solo
  cp_run "$d" eval run --bench "$BENCH/bug-fix" --galley g-build --config sonnet-routed --no-gates
  cp_run "$d" eval compare --bench bug-fix --config opus-solo --config sonnet-routed
  eq "compare: exit 0" "$RC" "0"
  has "compare: both configs side by side" "$OUT" "opus-solo"
  has "compare: second config" "$OUT" "sonnet-routed"
  local dim; for dim in "correctness" "acceptance ratio" "verified independently" "findings" "cost tokens" "cost basis" "cycle time" "rework findings" "human interventions"; do
    has "compare: dimension $dim" "$OUT" "$dim"
  done
  has "compare: data quality reported" "$OUT" "data quality [sonnet-routed]"
  has "compare: unknown shown as —, not 0" "$OUT" "—"
  cp_run "$d" eval compare --bench bug-fix --config opus-solo --config sonnet-routed --json
  eq "compare --json: configs keyed by label" "$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(sorted(json.load(sys.stdin)["configs"]))')" "['opus-solo', 'sonnet-routed']"
  # an edited benchmark spec is a different task: refused
  local b2; b2=$(mktemp -d); CLEANUP+=("$b2"); mkdir -p "$b2/bug-fix"
  sed 's/fails over budget/fails over budget, loudly/' "$BENCH/bug-fix/galley.md" > "$b2/bug-fix/galley.md"
  cp_run "$d" eval run --bench "$b2/bug-fix" --galley g-build --config sonnet-routed --no-gates
  cp_run "$d" eval compare --bench bug-fix --config opus-solo --config sonnet-routed
  eq "unequal benchmarks: non-zero exit" "$RC" "1"
  has "unequal benchmarks: refused" "$OUT" "not comparable"
  cp_run "$d" eval compare --bench bug-fix --config opus-solo
  has "one config: refused" "$OUT" "two or more distinct"
  cp_run "$d" eval compare --bench refactor --config opus-solo --config sonnet-routed
  has "no record: refused" "$OUT" "no eval record"
}

test_eval_records_quality_and_cost
test_configs_comparable
summary
