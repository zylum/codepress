#!/usr/bin/env bash
# CP05: FinOps — pricing execution records with a versioned registry, keeping each basis apart,
# separate token and money budgets, and a cost-check gate that is scoped to its galley and can fail.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# A test provider with round rates (USD per million tokens).
PRICING_V1=$'provider: testprov\ncurrency: USD\nunit: per-million-tokens\nversions:\n  - pricing_version: testprov-v1\n    effective_from: 2026-01-01\n    models:\n      m1:\n        input: 1.00\n        output: 10.00\n        cache_read: 0.10\n        cache_write_5m: 1.25\n        cache_write_1h: 2.00\n'

cproject() { # cproject <budget lines> — galley g at building with slugs s1, s2
  local d; d=$(mk_project)
  mkdir -p "$d/.codepress/system/pricing" "$d/.codepress/telemetry"
  printf '%s' "$PRICING_V1" > "$d/.codepress/system/pricing/testprov.yaml"
  printf '  cost-check: "${CODEPRESS_BIN:-codepress}" costs check "$CODEPRESS_GALLEY"\n' > "$d/cc.txt"
  python3 - "$d/.codepress/system/codepress.md" "$d/cc.txt" <<'PY'
import sys; p, cc = sys.argv[1], open(sys.argv[2]).read()
s = open(p).read(); open(p, "w").write(s.replace("  test: true\n", "  test: true\n" + cc, 1))
PY
  rm "$d/cc.txt"
  mk_galley "$d" g building $'verify: [cost-check]\n'"${1:-}"
  mk_slug "$d" g s1 closed
  mk_slug "$d" g s2 closed
  echo "$d"
}

# ex <id> <galley> <slug|null> <agent> <session> <source> <in> <out> <cread> <ccreate> [mode] [model]
ex() {
  local slug="null" mode="null"
  [[ "$3" != "null" ]] && slug="\"$3\""
  [[ -n "${11:-}" ]] && mode="\"${11}\""
  printf '{"kind":"execution","schema_version":1,"execution_id":"%s","galley_id":"%s","slug_id":%s,"agent_id":"%s","session_id":"%s","thread":"main","engine":"eng1","provider":"testprov","model":"%s","started_at":"2026-06-01T10:00:00Z","usage_source":"%s","usage":{"input_tokens":%s,"output_tokens":%s,"cache_read_tokens":%s,"cache_creation_tokens":%s,"reasoning_tokens":null},"mode":%s}\n' \
    "$1" "$2" "$slug" "$4" "$5" "${12:-m1}" "$6" "$7" "$8" "$9" "${10}" "$mode"
}

costs_json() { (cd "$1" && "$CODEPRESS" costs "$2" --json); }
jq_py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

test_by_slug_agent_session() {
  local d; d=$(cproject)
  {
    ex e1 g s1 implementation-engineer sA native 1000000 100000 2000000 800000
    ex e2 g s2 test-engineer sB native 500000 50000 0 0
    ex e3 g s2 implementation-engineer sB native 500000 50000 0 0
  } > "$d/.codepress/telemetry/executions.jsonl"
  local j; j=$(costs_json "$d" g)
  eq "by slug: s1 actual amount" "$(echo "$j" | jq_py 'd["by"]["slug"]["s1"]["actual"]["amount"]')" "3.2"
  eq "by slug: s2 sums its executions" "$(echo "$j" | jq_py 'd["by"]["slug"]["s2"]["actual"]["amount"]')" "2.0"
  eq "by agent" "$(echo "$j" | jq_py 'd["by"]["agent"]["test-engineer"]["actual"]["amount"]')" "1.0"
  eq "by engine" "$(echo "$j" | jq_py 'd["by"]["engine"]["eng1"]["actual"]["records"]')" "3"
  eq "by session" "$(echo "$j" | jq_py 'd["by"]["session"]["sB"]["actual"]["tokens"]')" "1100000"
  eq "every figure carries its basis" "$(echo "$j" | jq_py 'sorted({b for dim in d["by"].values() for row in dim.values() for b in row})')" "['actual']"
  cp_run "$d" costs g
  has "report: by-slug section" "$OUT" "By slug:"
  has "report: by-session section" "$OUT" "By session:"
  has "report: names the pricing version" "$OUT" "pricing: testprov-v1"
}

test_cache_rates_separate() {
  local d; d=$(cproject)
  ex e1 g s1 a sA native 1000000 100000 2000000 800000 > "$d/.codepress/telemetry/executions.jsonl"
  (cd "$d" && "$CODEPRESS" costs price >/dev/null)
  local c; c=$(head -1 "$d/.codepress/telemetry/costs.jsonl")
  eq "input at its rate" "$(echo "$c" | jq_py 'd["amounts"]["input"]')" "1.0"
  eq "output at its rate" "$(echo "$c" | jq_py 'd["amounts"]["output"]')" "1.0"
  eq "cache read at its own rate" "$(echo "$c" | jq_py 'd["amounts"]["cache_read"]')" "0.2"
  eq "cache creation at its own rate" "$(echo "$c" | jq_py 'd["amounts"]["cache_creation"]')" "1.0"
  eq "total is the sum of the categories" "$(echo "$c" | jq_py 'd["amounts"]["total"]')" "3.2"
  eq "cache savings reported separately" "$(echo "$c" | jq_py 'd["cache_savings"]')" "1.8"
  has "cache-write TTL limitation recorded" "$c" "5-minute write rate"
  cp_run "$d" costs g --markdown
  has "markdown: cache savings row" "$OUT" '| Cache savings | — | $1.8000 |'
  has "markdown: cache tokens shown outside the quota" "$OUT" "2,000,000 / 800,000"
}

test_pricing_version_retained() {
  local d; d=$(cproject)
  ex e1 g s1 a sA native 1000000 0 0 0 > "$d/.codepress/telemetry/executions.jsonl"
  (cd "$d" && "$CODEPRESS" costs price >/dev/null)
  local first; first=$(cat "$d/.codepress/telemetry/costs.jsonl")
  (cd "$d" && "$CODEPRESS" costs price >/dev/null)
  eq "repricing without a change appends nothing" "$(wc -l < "$d/.codepress/telemetry/costs.jsonl" | tr -d ' ')" "1"
  # a version that starts after the execution does not apply to it
  printf '  - pricing_version: testprov-v3\n    effective_from: 2026-09-01\n    models:\n      m1:\n        input: 9.00\n' >> "$d/.codepress/system/pricing/testprov.yaml"
  (cd "$d" && "$CODEPRESS" costs price >/dev/null)
  eq "a later-dated version leaves the execution's pricing alone" "$(wc -l < "$d/.codepress/telemetry/costs.jsonl" | tr -d ' ')" "1"
  # a correction effective on the execution's date appends a new record
  printf '  - pricing_version: testprov-v2\n    effective_from: 2026-01-01\n    models:\n      m1:\n        input: 2.00\n        output: 10.00\n' >> "$d/.codepress/system/pricing/testprov.yaml"
  (cd "$d" && "$CODEPRESS" costs price >/dev/null)
  eq "a price change appends a record" "$(wc -l < "$d/.codepress/telemetry/costs.jsonl" | tr -d ' ')" "2"
  eq "the original record is unchanged" "$(head -1 "$d/.codepress/telemetry/costs.jsonl")" "$first"
  local second; second=$(sed -n 2p "$d/.codepress/telemetry/costs.jsonl")
  eq "original keeps its pricing_version" "$(echo "$first" | jq_py 'd["pricing_version"]')" "testprov-v1"
  eq "new record names the new version" "$(echo "$second" | jq_py 'd["pricing_version"]')" "testprov-v2"
  eq "new record supersedes the original" "$(echo "$second" | jq_py 'd["supersedes"]')" "$(echo "$first" | jq_py 'd["cost_id"]')"
  eq "reports read the latest" "$(costs_json "$d" g | jq_py 'd["basis"]["actual"]["amount"]')" "2.0"
}

slug_with_signal() { # slug_with_signal <dir> <galley> <id> <signal lines>
  printf -- '---\nid: %s\nstatus: closed\ngalley: %s\n---\n# Slug: %s\n\n## Acceptance checklist\n- [x] AC1 · check: true\n\n## Evidence\nshipped\n\n## Signals\n\n```yaml\n---\ntype: cost\nslug: %s\n%s\n---\n```\n' \
    "$3" "$2" "$3" "$3" "$4" > "$1/.codepress/product/galleys/$2/slugs/$3.md"
}

test_basis_actual_estimated_missing() {
  local d; d=$(cproject)
  {
    ex e1 g s1 a sA native 1000000 0 0 0
    ex e2 g s1 a sB estimated 2000000 0 0 0
    printf '{"kind":"execution","schema_version":1,"execution_id":"e3","galley_id":"g","slug_id":"s2","session_id":"sC","provider":"testprov","model":"m1","usage_source":"missing","usage":{"input_tokens":null,"output_tokens":null,"cache_read_tokens":null,"cache_creation_tokens":null,"reasoning_tokens":null}}\n'
    ex e4 g s2 a sD native 100 100 0 0 "" unpriced-model
  } > "$d/.codepress/telemetry/executions.jsonl"
  slug_with_signal "$d" g s3 $'tokens-in: 3500\ntokens-out: 800\nmodel: free-model\ncost-estimate: 0.00\nsource: self-reported'
  local before; before=$(shasum "$d/.codepress/product/galleys/g/slugs/s3.md")
  local j; j=$(costs_json "$d" g)
  eq "actual is native usage only" "$(echo "$j" | jq_py 'd["basis"]["actual"]["amount"]')" "1.0"
  eq "estimated kept apart" "$(echo "$j" | jq_py 'd["basis"]["estimated"]["amount"]')" "2.0"
  eq "self-reported kept apart" "$(echo "$j" | jq_py 'd["basis"]["self-reported"]["token_quota"]')" "4300"
  eq "missing counted, not zeroed (no usage, unpriced model)" "$(echo "$j" | jq_py 'd["basis"]["missing"]["records"]')" "2"
  local m; m=$(grep '"e3"' "$d/.codepress/telemetry/costs.jsonl")
  eq "missing amounts are null, never 0" "$(echo "$m" | jq_py 'd["amounts"]["total"]')" "None"
  has "unpriced model is explained" "$(grep '"e4"' "$d/.codepress/telemetry/costs.jsonl")" "no price for testprov/unpriced-model"
  eq "legacy signal labelled self-reported" "$(echo "$j" | jq_py 'd["self_reported"][0]["basis"]')" "self-reported"
  eq "legacy zero-cost signal flagged" "$(echo "$j" | jq_py 'd["anomalies"][0]["flags"]')" "['zero_cost_with_tokens']"
  eq "legacy signal file unchanged" "$(shasum "$d/.codepress/product/galleys/g/slugs/s3.md")" "$before"
  cp_run "$d" costs g
  has "report states bases are not summed" "$OUT" "never added together"
  has "report shows the anomaly" "$OUT" "zero_cost_with_tokens"
}

test_token_and_money_budgets_distinct() {
  local d
  # tokens: input + output only (cache tokens would push it over)
  d=$(cproject $'budget:\n  tokens: 1200000')
  ex e1 g s1 a sA native 1000000 100000 9000000 9000000 > "$d/.codepress/telemetry/executions.jsonl"
  cp_run "$d" costs check g
  eq "token quota excludes cache tokens → within" "$RC" "0"
  has "token quota is input + output" "$OUT" "tokens 1100000/1200000 ok"
  lacks "money budget absent → not checked" "$OUT" "cost "
  # money: cache read and creation are billed at their rates
  d=$(cproject $'budget:\n  cost: 3.00')
  ex e1 g s1 a sA native 1000000 100000 2000000 800000 > "$d/.codepress/telemetry/executions.jsonl"
  cp_run "$d" costs check g
  eq "money includes cache → over" "$RC" "1"
  has "money judged on its own measure" "$OUT" "FAIL: cost 3.2 > 3.0"
  lacks "token budget absent → not checked" "$OUT" "tokens "
  # both set: each judged independently
  d=$(cproject $'budget:\n  tokens: 2000000\n  cost: 3.00')
  ex e1 g s1 a sA native 1000000 100000 2000000 800000 > "$d/.codepress/telemetry/executions.jsonl"
  cp_run "$d" costs check g
  has "both: tokens within" "$OUT" "tokens 1100000/2000000 ok"
  has "both: cost over" "$OUT" "cost 3.2/3.0 OVER"
  eq "both: one overrun fails" "$RC" "1"
  # no budget
  d=$(cproject)
  ex e1 g s1 a sA native 1000000 100000 2000000 800000 > "$d/.codepress/telemetry/executions.jsonl"
  cp_run "$d" costs check g
  eq "no budget → passes" "$RC" "0"
  has "no budget → says so" "$OUT" "no budget — not checked"
}

test_check_scoped_and_enforced() {
  local d; d=$(cproject $'budget:\n  tokens: 1000')
  mk_galley "$d" h building $'verify: [cost-check]\nbudget:\n  tokens: 1000000'
  mk_slug "$d" h t1 closed
  {
    ex e1 g s1 a sA native 4000 1000 0 0
    ex e2 h t1 a sB native 400 100 0 0
  } > "$d/.codepress/telemetry/executions.jsonl"
  cp_run "$d" check g
  has "check g: the gate runs for g" "$OUT" "❌ cost-check"
  has "check g: fails with the overrun" "$OUT" "FAIL: tokens 5000 > 1000 (g)"
  lacks "check g: h is not judged" "$OUT" "(h)"
  cp_run "$d" check h
  has "check h: only h's usage is used → passes" "$OUT" "✅ cost-check"
  lacks "check h: g's usage is not added" "$OUT" "5500"
  cp_run "$d" costs check
  eq "costs check without a galley refuses" "$RC" "2"
  has "…and says why" "$OUT" "needs CODEPRESS_GALLEY"
}

# The done ai-finops galley's budget and six self-reported cost signals, as recorded. Built here, so the suite
# does not depend on a real galley being in the checkout.
mk_ai_finops() {
  local g="$1/.codepress/product/galleys/ai-finops" row n tin tout
  mkdir -p "$g/slugs"
  printf -- '---\nid: af-v1\nstatus: done\ncreated: 2026-06-15\nverify: [cost-check]\nholdout: false\nbudget:\n  wall-clock: 2d\n  tokens: 40000\n  cost: 2.00\nlegacy: true\n---\n# Galley: AI FinOps v1\n' > "$g/galley.md"
  for row in 1:3500:800 2:2000:400 3:2500:500 4:4000:700 5:3500:600 6:2000:400; do
    IFS=: read -r n tin tout <<< "$row"
    printf -- '---\nid: af-v1-s%s\nstatus: closed\ngalley: af-v1\n---\n# Slug: s%s\n\n## Signals\n\n```yaml\n---\ntype: cost\nslug: af-v1-s%s\ntokens-in: %s\ntokens-out: %s\nmodel: deepseek-v4-flash-free\ncost-estimate: 0.00\nsource: self-reported\n---\n```\n' \
      "$n" "$n" "$n" "$tin" "$tout" > "$g/slugs/$n-s$n.md"
  done
}

test_existing_cost_check_behaviour() {
  local d; d=$(mk_project)
  mk_ai_finops "$d"
  mk_galley "$d" nobudget done
  cp "$REPO/.codepress/system/codepress.md" "$d/.codepress/system/codepress.md"
  local before; before=$(cd "$d" && find .codepress/product -type f | sort | xargs shasum)
  cp_run "$d" costs check --all --dry-run
  eq "dry run exits 0" "$RC" "0"
  # the line recorded in cp05-finops Evidence before the gate was switched
  has "ai-finops matches the recorded dry run" "$OUT" "ai-finops                    tokens 20900/40000 ok; cost 0.0/2.0 ok  [basis: self-reported 6]  ⚠️ 6 anomaly flag(s): zero_cost_with_tokens"
  has "galleys without budgets are not checked" "$OUT" "nobudget                     no budget — not checked"
  assert "dry run writes nothing" test ! -e "$d/.codepress/telemetry/costs.jsonl"
  local gate; gate=$(grep '^  cost-check:' "$d/.codepress/system/codepress.md" | sed 's/^  cost-check:[ ]*//')
  local out rc=0
  out=$(cd "$d" && CODEPRESS_GALLEY=ai-finops CODEPRESS_BIN="$CODEPRESS" bash -c "$gate" 2>&1) || rc=$?
  eq "the shipped gate passes ai-finops, as the old gate did" "$rc" "0"
  has "legacy type: cost signals still count" "$out" "[basis: self-reported 6]"
  eq "no artefact was rewritten" "$(cd "$d" && find .codepress/product -type f | sort | xargs shasum)" "$before"
}

# Found in the CP08 dashboard demo: a galley with no cost records reported consumed 0 / $0, and signals
# without a cost-estimate reported $0. Unknown must be null, and printed as —.
test_unknown_cost_is_null_not_zero() {
  local d; d=$(cproject $'budget:\n  tokens: 1000')
  local j; j=$(costs_json "$d" g)
  eq "no records: consumed tokens null" "$(printf '%s' "$j" | jq_py 'd["consumed"]["tokens"]')" "None"
  eq "no records: consumed amount null" "$(printf '%s' "$j" | jq_py 'd["consumed"]["amount"]')" "None"
  eq "no records: no source" "$(printf '%s' "$j" | jq_py 'd["consumed"]["source"]')" "None"
  eq "no records: cache savings null" "$(printf '%s' "$j" | jq_py 'd["cache_savings"]')" "None"
  eq "no records: basis sums null" "$(printf '%s' "$j" | jq_py 'd["basis"]["actual"]["amount"], d["basis"]["actual"]["token_quota"]')" "None None"
  cp_run "$d" costs g --markdown
  has "markdown: unknown consumed is —" "$OUT" "| Token quota (input + output) | 1000 | — | — |"
  cp_run "$d" costs check g
  eq "check: unknown consumption is not judged over budget" "$RC" "0"
  has "check: says there is no data" "$OUT" "tokens —/1000 no data"
  slug_with_signal "$d" g s1 $'tokens-in: 100\ntokens-out: 50\nmodel: m1\nsource: wrapper'
  j=$(costs_json "$d" g)
  eq "signal without cost-estimate: tokens known" "$(printf '%s' "$j" | jq_py 'd["consumed"]["tokens"]')" "150"
  eq "signal without cost-estimate: amount null, not 0" "$(printf '%s' "$j" | jq_py 'd["consumed"]["amount"]')" "None"
  slug_with_signal "$d" g s1 $'tokens-in: 100\ntokens-out: 50\nmodel: m1\ncost-estimate: 0.00\nsource: wrapper'
  j=$(costs_json "$d" g)
  eq "explicit 0.00 with tokens: reported 0 kept" "$(printf '%s' "$j" | jq_py 'd["consumed"]["amount"]')" "0.0"
  has "explicit 0.00 with tokens: flagged" "$j" "zero_cost_with_tokens"
}

test_by_slug_agent_session
test_unknown_cost_is_null_not_zero
test_cache_rates_separate
test_pricing_version_retained
test_basis_actual_estimated_missing
test_token_and_money_budgets_distinct
test_check_scoped_and_enforced
test_existing_cost_check_behaviour
summary
