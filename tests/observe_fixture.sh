#!/usr/bin/env bash
# Shared by tests/test_observe.sh and tests/test_publish.sh: a deterministic project with one galley
# in each lifecycle state and several pending actions, plus the golden-output runner for the
# existing CLI (status, status --json, status --json --galleys, run, run --all, watch).

obs_project() {
  local d; d=$(mk_project)
  printf -- '---\nid: init-a\nstatus: approved\n---\n# Initiative: A\n' > "$d/.codepress/product/initiatives/init-a.md"
  mk_galley "$d" g-shaped shaped $'approved_by: Pat Example\napproved_on: 2026-10-02'
  mk_galley "$d" g-build building
  mk_slug "$d" g-build s1 closed $'risk: low\ndepends_on: []'
  mk_slug "$d" g-build s2 closed $'risk: high\ndepends_on: [s1]'
  mk_galley "$d" g-verify verifying
  mk_slug "$d" g-verify v1 closed
  mk_galley "$d" g-done done
  mk_slug "$d" g-done d1 closed
  echo "$d"
}

# fake fswatch: one change event, then exit (so `watch` runs one cycle and returns)
obs_fake_fswatch() {
  mkdir -p "$1/bin"
  printf '#!/usr/bin/env bash\nprintf %%s\\\\0 "%s/.codepress/product/galleys/g-build/galley.md"\n' "$1" > "$1/bin/fswatch"
  chmod +x "$1/bin/fswatch"
}

# obs_cli <dir> <name> — run one legacy CLI command, normalised (temp dir and timestamps)
obs_cli() {
  local d="$1" out rc=0
  case "$2" in
    status) out=$(cd "$d" && "$CODEPRESS" status 2>&1) || rc=$? ;;
    status-json) out=$(cd "$d" && "$CODEPRESS" status --json 2>&1) || rc=$? ;;
    status-json-galleys) out=$(cd "$d" && "$CODEPRESS" status --json --galleys 2>&1) || rc=$? ;;
    run) out=$(cd "$d" && "$CODEPRESS" run < /dev/null 2>&1) || rc=$? ;;
    run-all) out=$(cd "$d" && "$CODEPRESS" run --all < /dev/null 2>&1) || rc=$? ;;
    watch) out=$(cd "$d" && PATH="$d/bin:$PATH" "$CODEPRESS" watch 1 < /dev/null 2>&1) || rc=$? ;;
  esac
  printf '%s\nexit=%s\n' "$out" "$rc" | sed -e "s|$d|<dir>|g" \
    -e 's/"generated": "[^"]*"/"generated": "<ts>"/' -e 's/"last_activity": "[^"]*"/"last_activity": "<ts>"/g' \
    -e 's/"days_since_activity": [0-9]*/"days_since_activity": <n>/g'
}
OBS_CLI_CASES="status status-json status-json-galleys run run-all watch"

# obs_rich_project — obs_project plus telemetry, a verification ticket, findings and a signal,
# so every read-model section has data.
obs_rich_project() {
  local d; d=$(obs_project)
  local t="$d/.codepress/telemetry"
  mkdir -p "$t"
  printf '{"instance_id": "inst00000000000a"}\n' > "$t/instance.json"
  {
    printf '{"kind":"execution","schema_version":1,"execution_id":"ex1","galley_id":"g-done","slug_id":"d1","session_id":"sA","thread":"main","engine":"eng1","agent_id":"implementation-engineer","provider":"anthropic","model":"claude-opus-5-5","started_at":"2026-11-05T10:00:00Z","usage_source":"native","usage":{"input_tokens":1000,"output_tokens":9000,"cache_read_tokens":50000,"cache_creation_tokens":2000,"reasoning_tokens":null},"human_interventions":1}\n'
    printf '{"kind":"execution","schema_version":1,"execution_id":"ex2","galley_id":"g-build","slug_id":"s2","session_id":"sB","thread":"main","engine":"eng1","agent_id":"test-engineer","provider":"anthropic","model":"claude-opus-5-5","started_at":"2026-11-06T10:00:00Z","usage_source":"estimated","usage":{"input_tokens":500,"output_tokens":500,"cache_read_tokens":null,"cache_creation_tokens":null,"reasoning_tokens":null},"human_interventions":0}\n'
    printf '{"kind":"execution","schema_version":1,"execution_id":"ex3","galley_id":"g-build","slug_id":"s1","session_id":"sC","thread":"main","engine":"eng1","usage_source":"missing","usage":{"input_tokens":null,"output_tokens":null,"cache_read_tokens":null,"cache_creation_tokens":null,"reasoning_tokens":null},"human_interventions":null}\n'
  } > "$t/executions.jsonl"
  printf '{"schema_version":1,"kind":"verification","at":"2026-11-07T10:00:00Z","galley_id":"g-done","ticket":"tk1","engine":"eng2","mode":"verify","inputs":[]}\n' > "$t/verifications.jsonl"
  printf '# Review: g-done\n\n## Findings\n```yaml\n- id: F1\n  source: agent\n  reviewer: test-engineer\n  severity: medium\n  category: rework\n  class: dedupe-missing\n  description: seen in review\n  evidence: tests/x.sh::t\n  corrected: true\n```\n\n## Verdict\nverified-by: eng2\nverified-on: 2026-11-07\n' \
    > "$d/.codepress/product/galleys/g-done/review.md"
  printf -- '---\nrecord: signal\nid: sig-2026-11-08-a\ncreated: 2026-11-08\ngalley: g-done\ncategory: cost\nfailure_class: token-bloat\ncaught_by: review\nshould_have_been_caught_by: none\naction: pattern\nstatus: open\n---\n\n# Signal: context re-read every turn.\n' \
    > "$d/.codepress/knowledge/signals/2026-11-08-token-bloat.md"
  echo "$d"
}
