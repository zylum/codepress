#!/usr/bin/env bash
# CP07: the read model — `codepress observe --json` envelope, scopes and coverage, compatibility of the
# existing CLI, opt-in pending actions, and the consumer contract (docs + fixture + reference consumer).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
source "$(dirname "${BASH_SOURCE[0]}")/observe_fixture.sh"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIB="$REPO/.codepress/system/lib"

observe() { (cd "$1" && shift && "$CODEPRESS" observe --json "$@"); }
py() { python3 -c "import json,sys; d=json.load(sys.stdin); $1"; }
tree_state() { (cd "$1" && find . -path ./.git -prune -o -type f -print | sort | xargs shasum 2>/dev/null); }

test_all_galleys_returned_and_traceable() {
  local d; d=$(obs_rich_project)
  local j; j=$(observe "$d")
  eq "every galley is returned" "$(echo "$j" | py 'print(sorted(g["id"] for g in d["data"]["galleys"]))')" \
    "['g-build', 'g-done', 'g-shaped', 'g-verify']"
  eq "lifecycle states" "$(echo "$j" | py 'print(sorted(g["status"] for g in d["data"]["galleys"]))')" \
    "['building', 'done', 'shaped', 'verifying']"
  eq "all sections present" "$(echo "$j" | py 'print(sorted(d["data"]))')" \
    "['costs', 'dependencies', 'executions', 'findings', 'galleys', 'knowledge', 'loops', 'metrics', 'patterns', 'pending', 'signals', 'slugs', 'verification']"
  eq "dependencies" "$(echo "$j" | py 'print([(x["slug_id"], x["depends_on"]) for x in d["data"]["dependencies"]])')" "[('s2', 's1')]"
  eq "pending actions" "$(echo "$j" | py 'print(sorted(p["galley_id"] for p in d["data"]["pending"]))')" "['g-build', 'g-shaped', 'g-verify']"
  eq "executions by usage source" "$(echo "$j" | py 'print({e["galley_id"]: e["by_usage_source"] for e in d["data"]["executions"]})')" \
    "{'g-build': {'estimated': 1, 'missing': 1}, 'g-done': {'native': 1}}"
  eq "costs kept by basis" "$(echo "$j" | py 'c={x["galley_id"]:x for x in d["data"]["costs"]}; print(c["g-done"]["basis"]["actual"]["records"], c["g-build"]["basis"]["estimated"]["records"])')" "1 1"
  eq "verification" "$(echo "$j" | py 'v={x["galley_id"]:x for x in d["data"]["verification"]}; print(v["g-done"]["verified_by"], v["g-done"]["tickets"])')" "eng2 1"
  eq "findings" "$(echo "$j" | py 'print([(f["galley_id"], f["id"], f["category"]) for f in d["data"]["findings"]])')" "[('g-done', 'F1', 'rework')]"
  eq "signals" "$(echo "$j" | py 'print([s["id"] for s in d["data"]["signals"]])')" "['sig-2026-11-08-a']"
  eq "loops" "$(echo "$j" | py 'print(sorted(d["data"]["loops"]))')" "['delivery', 'learning', 'optimisation']"
  eq "six metrics, each with formula and basis" "$(echo "$j" | py 'print(len([m for m in d["data"]["metrics"] if m["formula"] and m["basis"]]))')" "6"
  eq "metric: cost per verified galley from actual cost" "$(echo "$j" | py 'print({m["id"]:m["value"] for m in d["data"]["metrics"]}["cost_per_verified_galley"])')" "0.204"
  # every source resolves to a file, or to a record id inside a telemetry file / review findings
  local bad
  bad=$(echo "$j" | python3 -c '
import json, os, sys
root, d = sys.argv[1], json.load(sys.stdin)
tel = os.path.join(root, ".codepress", "telemetry")
def walk(v):
    if isinstance(v, dict):
        for k, x in v.items():
            if k == "sources":
                yield from x
            else:
                yield from walk(x)
    elif isinstance(v, list):
        for x in v:
            yield from walk(x)
bad, n = [], 0
for s in walk(d["data"]):
    n += 1
    path, _, rid = s.partition("#")
    if path in ("executions.jsonl", "verifications.jsonl"):
        ok = any(rid in (r.get("execution_id"), r.get("ticket")) for r in map(json.loads, open(os.path.join(tel, path))))
    else:
        ok = os.path.isfile(os.path.join(root, path)) and (not rid or ("id: " + rid) in open(os.path.join(root, path)).read())
    if not ok:
        bad.append(s)
print(n, bad)' "$d")
  eq "every aggregate's sources[] resolves to its records" "${bad#* }" "[]"
  assert "…and there are sources to check" test "${bad%% *}" -gt 20
  eq "--galley filters" "$(observe "$d" --galley g-done | py 'print([g["id"] for g in d["data"]["galleys"]])')" "['g-done']"
  eq "--since filters telemetry" "$(observe "$d" --since 2026-11-06 | py 'print([e["galley_id"] for e in d["data"]["executions"]])')" "['g-build']"
  eq "signals --json is the signals section" "$(cd "$d" && "$CODEPRESS" signals --json | py 'print(sorted(d["data"]))')" "['signals']"
  eq "reviews --json is findings + verification" "$(cd "$d" && "$CODEPRESS" reviews --json | py 'print(sorted(d["data"]))')" "['findings', 'verification']"
}

test_envelope_scope_coverage_quality() {
  local d; d=$(obs_rich_project)
  local scope f
  printf '\ntelemetry:\n  repository:\n    share: aggregates\n    instances: [inst00000000000a]\n' >> "$d/.codepress/system/codepress.md"
  (cd "$d" && "$CODEPRESS" telemetry share >/dev/null)
  for scope in instance repository published; do
    f="$d/env-$scope.json"
    observe "$d" --scope "$scope" > "$f"
    eq "$scope: envelope fields" "$(py 'print(d["schema_version"], d["scope"], sorted(d["coverage"]), type(d["data_quality"]).__name__)' < "$f")" \
      "1 $scope ['complete', 'instances_expected', 'instances_present', 'missing'] list"
    cp_run "$d" observe --json >/dev/null
    has "$scope: validates against schema/observe.schema.json" "$(python3 -B "$LIB/observe.py" validate "$f")" "observe envelope: valid"
  done
  eq "repository scope: only allow-listed aggregate fields" "$(py 'print(sorted({k for g in d["data"]["galleys"] for k in g}))' < "$d/env-repository.json")" \
    "['cost', 'executions', 'findings', 'galley_id', 'instances', 'partial', 'sources', 'tokens', 'verification']"
  eq "published scope: only allow-listed aggregate fields" "$(py 'print(sorted({k for g in d["data"]["galleys"] for k in g}))' < "$d/env-published.json")" \
    "['cost', 'executions', 'findings', 'galley_id', 'tokens', 'verification']"
  lacks "published: no session ids" "$(cat "$d/env-published.json")" '"sA"'
  lacks "repository: no execution ids" "$(cat "$d/env-repository.json")" '"ex1"'
  has "published: says it is a preview" "$(cat "$d/env-published.json")" "preview only"
  # a tampered envelope fails validation
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); d["data"]["galleys"][0]["session_id"]="sA"; json.dump(d,open(sys.argv[1],"w"))' "$d/env-repository.json"
  has "a non-allow-listed field fails the schema" "$(python3 -B "$LIB/observe.py" validate "$d/env-repository.json" || true)" "unexpected field session_id"
}

test_missing_instance_and_data_explicit() {
  local d; d=$(mk_project)
  mk_galley "$d" g building
  mkdir -p "$d/.codepress/telemetry/shared"
  printf '{"schema_version":1,"instance_id":"i1","level":"galley","fields":["galley_id","tokens","cost"],"galleys":[{"galley_id":"g","tokens":100,"cost":0.5}]}\n' > "$d/.codepress/telemetry/shared/i1.json"
  printf '{"schema_version":1,"instance_id":"i2","level":"galley","fields":["galley_id","tokens","cost"],"galleys":[{"galley_id":"g","tokens":50,"cost":null}]}\n' > "$d/.codepress/telemetry/shared/i2.json"
  printf '\ntelemetry:\n  repository:\n    instances: [i1, i2, i3]\n' >> "$d/.codepress/system/codepress.md"
  local j; j=$(observe "$d" --scope repository)
  eq "coverage is not complete" "$(echo "$j" | py 'print(d["coverage"]["complete"])')" "False"
  eq "the missing instance is named" "$(echo "$j" | py 'print(d["coverage"]["missing"])')" "['i3']"
  has "data quality says so" "$(echo "$j" | py 'print(d["data_quality"])')" "missing shares from: i3"
  eq "aggregates are marked partial" "$(echo "$j" | py 'print(d["data"]["galleys"][0]["partial"])')" "True"
  eq "present values are summed" "$(echo "$j" | py 'print(d["data"]["galleys"][0]["tokens"])')" "150"
  eq "an unshared value is null, not 0" "$(echo "$j" | py 'print(d["data"]["galleys"][0]["executions"])')" "None"
  sed -i.bak '/instances:/d' "$d/.codepress/system/codepress.md"
  j=$(observe "$d" --scope repository)
  eq "unknown expected set: never complete" "$(echo "$j" | py 'print(d["coverage"]["complete"], d["coverage"]["instances_expected"])')" "False None"
  has "unknown expected set: explained" "$(echo "$j" | py 'print(d["data_quality"])')" "expected instances unknown"
  d=$(obs_project)
  j=$(observe "$d")
  has "no telemetry: said in data_quality" "$(echo "$j" | py 'print(d["data_quality"])')" "no local execution telemetry"
  eq "no telemetry: metric values null, not 0" "$(echo "$j" | py 'm={x["id"]:x["value"] for x in d["data"]["metrics"]}; print(m["cost_per_verified_galley"], m["human_intervention_rate"])')" "None None"
}

test_existing_cli_compatible() {
  local d; d=$(obs_project)
  obs_fake_fswatch "$d"
  local c
  for c in $OBS_CLI_CASES; do
    eq "legacy: '$c' output unchanged byte-for-byte" "$(obs_cli "$d" "$c")" "$(cat "$REPO/tests/fixtures/cli-golden/$c.txt")"
  done
  (cd "$d" && "$CODEPRESS" status >/dev/null)   # boards are regenerated once; after that status is stable
  d=$(obs_rich_project)
  (cd "$d" && "$CODEPRESS" status >/dev/null)
  local before; before=$(tree_state "$d")
  for c in "observe --json" "observe --json --scope repository" "observe --json --scope published" \
           "status --json" "status --json --galleys" "status" "signals --json" "reviews --json" "costs g-done --json"; do
    (cd "$d" && $CODEPRESS $c >/dev/null 2>&1) || true
  done
  # costs <galley> appends cost records to the local (gitignored) telemetry store; everything else is untouched
  eq "read commands leave the working tree unmodified" "$(tree_state "$d" | grep -v '/telemetry/costs.jsonl' | grep -v '/telemetry/.gitignore')" \
    "$(printf '%s\n' "$before" | grep -v '/telemetry/.gitignore')"
  before=$(tree_state "$d")
  (cd "$d" && "$CODEPRESS" observe --json >/dev/null)
  eq "observe writes nothing at all" "$(tree_state "$d")" "$before"
}

test_pending_actions_opt_in() {
  local d; d=$(obs_project)
  printf '\ncli:\n  pending-actions: all\n' >> "$d/.codepress/system/codepress.md"
  cp_run "$d" status --json
  eq "all: every action on its own line" "$(printf '%s\n' "$OUT" | grep -c '|')" "4"
  has "all: type, priority and needs_human" "$OUT" "create-galley|init-a|Initiative 'init-a' is approved but no Galley exists|shape|3|yes"
  has "all: release needs a human" "$OUT" "release+learn|g-verify|Galley 'g-verify' review done, ready to release, capture knowledge, and mark done|release|1|yes"
  cp_run "$d" status
  has "all: status text shows type, priority and human" "$OUT" "[verify · P1 · needs human: no]"
  OUT=$(cd "$d" && "$CODEPRESS" run --all < /dev/null 2>&1) || true
  has "all: run --all reaches every action" "$OUT" "Executing 4 pending action(s)"
  has "all: run --all shows each action's type" "$OUT" "type: shape · priority: P3 · needs human: yes"
  obs_fake_fswatch "$d"
  OUT=$(cd "$d" && PATH="$d/bin:$PATH" "$CODEPRESS" watch 1 < /dev/null 2>&1) || true
  has "all: watch lists them with their type" "$OUT" "[shape · P3 · needs human: yes]"
  has "all: watch survives its first scan and runs every action" "$OUT" "4 pending action(s) — running..."
  d=$(obs_project)
  cp_run "$d" status --json
  eq "legacy: still only today's single action" "$OUT" "release+learn|g-verify|Galley 'g-verify' review done, ready to release, capture knowledge, and mark done"
}

test_consumer_reads_fixture() {
  local fx="$REPO/tests/fixtures/observe-v1.json" consumer="$REPO/docs/examples/observe_consumer.py"
  local d; d=$(obs_rich_project)
  # the fixture is what the fixture project produces today (regenerate: CODEPRESS_UPDATE_FIXTURE=1)
  local live; live=$(observe "$d" | python3 -c 'import json,sys; d=json.load(sys.stdin); d["generated"]="<ts>"
for g in d["data"]["galleys"]: g["last_activity"]=None; g["days_since_activity"]=None
print(json.dumps(d, indent=2, sort_keys=True))')
  if [[ -n "${CODEPRESS_UPDATE_FIXTURE:-}" ]]; then printf '%s\n' "$live" > "$fx"; fi
  has "the fixture is a valid v1 envelope" "$(python3 -B "$LIB/observe.py" validate "$fx")" "observe envelope: valid"
  local tmp; tmp=$(mktemp -d); CLEANUP+=("$tmp")
  cp "$fx" "$tmp/env.json"
  local out; out=$(cd "$tmp" && python3 -I "$consumer" env.json)
  has "consumer: delivery" "$out" '"galleys_by_status"'
  has "consumer: cost" "$out" '"actual_total": 0.204'
  has "consumer: quality" "$out" '"findings_by_severity"'
  has "consumer: intelligence" "$out" '"metrics"'
  # live output, read through a pipe from outside the project (no CodePress file is reachable)
  out=$(observe "$d" | (cd "$tmp" && python3 -I "$consumer"))
  has "consumer: reads live output too" "$out" '"actual_total": 0.204'
  has "the contract is documented" "$(cat "$REPO/docs/observability.md")" "schema_version"
  eq "the fixture matches live output (schema drift guard)" "$live" "$(cat "$fx")"
}

# Found in the CP08 dashboard demo against this repo's own data.
test_verdict_template_and_execution_items() {
  local d; d=$(obs_rich_project)
  cp "$REPO/.codepress/system/templates/review.md" "$d/.codepress/product/galleys/g-build/review.md"
  local v; v=$(observe "$d" | py 'print([(r["galley_id"], r["verified_by"], r["verified_on"]) for r in d["data"]["verification"] if r["galley_id"] in ("g-build","g-done")])')
  eq "the review template's commented example verdict is not a verdict" "$v" "[('g-build', None, None), ('g-done', 'eng2', '2026-11-07')]"
  local it; it=$(observe "$d" | py 'import json
items=[i for x in d["data"]["executions"] for i in x.get("items") or []]
print(json.dumps(sorted(items, key=lambda i: i["execution_id"]), sort_keys=True))')
  eq "one item per execution" "$(printf '%s' "$it" | py 'print(len(d))')" "3"
  eq "item: actual cost and tokens for native usage" "$(printf '%s' "$it" | py 'print(d[0]["execution_id"], d[0]["token_quota"], d[0]["cost"], d[0]["cost_basis"], d[0]["agent_id"])')" "ex1 10000 0.204 actual implementation-engineer"
  eq "item: estimated usage has no token quota" "$(printf '%s' "$it" | py 'print(d[1]["token_quota"], d[1]["usage_source"])')" "None estimated"
  eq "item: missing usage is null, not 0" "$(printf '%s' "$it" | py 'print(d[2]["token_quota"], d[2]["cost"], d[2]["cost_basis"])')" "None None missing"
  eq "item: evidence points at the execution record" "$(printf '%s' "$it" | py 'print(d[0]["sources"])')" "['executions.jsonl#ex1']"
  lacks "items: no session id" "$it" '"sA"'
  lacks "items: no session_id key" "$it" "session_id"
  eq "the instance envelope with items is a valid v1 envelope" "$(observe "$d" > "$d/e.json"; python3 -B "$LIB/observe.py" validate "$d/e.json")" "observe envelope: valid"
  lacks "repository scope carries no per-execution items" "$(observe "$d" --scope repository)" '"items"'
}

test_all_galleys_returned_and_traceable
test_verdict_template_and_execution_items
test_envelope_scope_coverage_quality
test_missing_instance_and_data_explicit
test_existing_cli_compatible
test_pending_actions_opt_in
test_consumer_reads_fixture
summary
