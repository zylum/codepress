#!/usr/bin/env bash
# CP04: local-first execution telemetry — capture, ingest, attribution, dedupe, the privacy
# floor, and retention. Transcript fixtures live in tests/fixtures/telemetry/ (see its README).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

FIX="$REPO_ROOT/tests/fixtures/telemetry"
TLIB="$REPO_ROOT/.codepress/system/lib"
NOW=2026-11-27T12:00:00Z

# A project with galley `walk` building (slug s1 building, s2 open) and galley `old` done.
tproject() {
  local d; d=$(mk_project)
  mk_galley "$d" walk building
  mk_slug "$d" walk s1 building
  mk_slug "$d" walk s2 open
  mk_complete_galley "$d" old done
  mk_git "$d"
  mkdir -p "$d/tx"
  cp -R "$FIX"/* "$d/tx/"
  echo "$d"
}

# hook <dir> <Event> <session> [transcript-fixture] [now] [extra json fields] — what the adapter's
# hook scripts do: pipe the hook JSON to `codepress telemetry event`.
hook() {
  local d="$1" ev="$2" sid="$3" tx="${4:-}" at="${5:-$NOW}" extra="${6:-}"
  local tp=""
  [[ -n "$tx" ]] && tp=",\"transcript_path\":\"$d/tx/$tx\""
  (cd "$d" && printf '{"session_id":"%s","hook_event_name":"%s"%s%s}' "$sid" "$ev" "$tp" "$extra" \
     | CODEPRESS_NOW="$at" "$CODEPRESS" telemetry event "$ev" --engine claude)
}

# q <dir> <python expression over `ex` (list of executions)> — query executions.jsonl.
q() {
  python3 - "$1/.codepress/telemetry/executions.jsonl" "$2" <<'PYEOF'
import json, sys
ex = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
by = {}
for e in ex:
    by.setdefault(e["session_id"], []).append(e)
main = {s: [e for e in v if e["thread"] == "main"] for s, v in by.items()}
print(eval(sys.argv[2]))
PYEOF
}

tree_hash() { (cd "$1" && find . -path ./.git -prune -o -type f -print | sort | xargs shasum 2>/dev/null | shasum); }

test_local_only_default() {
  local d; d=$(mktemp -d); CLEANUP+=("$d")
  (cd "$d" && git init -q && git config user.email t@e.com && git config user.name T)
  cp_run "$d" init
  has "default: init keeps the telemetry store out of git" "$(cat "$d/.gitignore")" ".codepress/telemetry/*"
  has "default: …except the opt-in shared/ directory" "$(cat "$d/.gitignore")" "!.codepress/telemetry/shared/"
  lacks "default: codepress.md has no telemetry block" "$(cat "$d/.codepress/system/codepress.md")" "telemetry:"
  mkdir -p "$d/tx" && cp -R "$FIX"/* "$d/tx/"
  hook "$d" SessionStart s-local
  hook "$d" Stop s-local full.jsonl
  assert "default: executions recorded locally" test -s "$d/.codepress/telemetry/executions.jsonl"
  eq "default: ingest produced the execution" "$(q "$d" "main['s-local'][0]['usage_source']")" "native"
  eq "default: nothing under the telemetry path is visible to git" \
     "$(cd "$d" && git status --porcelain --untracked-files=all | grep -c '.codepress/telemetry' || true)" "0"
  rm "$d/.gitignore"
  eq "default: the store's own .gitignore keeps it out of git without the root entry" \
     "$(cd "$d" && git status --porcelain --untracked-files=all | grep -c '.codepress/telemetry' || true)" "0"
  eq "default: shared/ and outbox/ are not written" \
     "$(ls -d "$d/.codepress/telemetry/shared" "$d/.codepress/telemetry/outbox" 2>/dev/null | wc -l | tr -d ' ')" "0"
  assert "default: the loop-events outbox is untouched" test ! -e "$d/.codepress/loop-events"
  eq "default: telemetry code imports nothing that can reach the network" \
     "$(grep -nE '^\s*(import|from)\s+(socket|ssl|urllib|http|requests|ftplib|smtplib|asyncio)' "$TLIB/telemetry.py" || true)" ""
}

test_capture_off_writes_nothing() {
  local d; d=$(tproject)
  printf '\ntelemetry:\n  capture: off\n' >> "$d/.codepress/system/codepress.md"
  cp_run "$d" adapter install claude-code
  (cd "$d" && git add -A && git commit -q -m adapter)
  local before; before=$(tree_hash "$d")
  local s rc
  for s in session-start post-tool-use stop pre-compact session-end; do
    rc=0
    printf '{"session_id":"s-off","transcript_path":"%s/tx/full.jsonl"}' "$d" \
      | CLAUDE_PROJECT_DIR="$d" CODEPRESS_BIN="$CODEPRESS" "$d/.claude/hooks/codepress/$s.sh" || rc=$?
    eq "off: $s hook exits 0" "$rc" "0"
  done
  cp_run "$d" telemetry ingest
  has "off: ingest says capture is off" "$OUT" "capture is off"
  cp_run "$d" telemetry context --galley walk --slug s1
  cp_run "$d" telemetry list
  assert "off: no telemetry directory is created" test ! -e "$d/.codepress/telemetry"
  eq "off: no file in the project is created or modified" "$(tree_hash "$d")" "$before"
}

test_record_created_and_missing_null() {
  local d; d=$(tproject)
  hook "$d" SessionStart s-full
  hook "$d" Stop s-full full.jsonl
  hook "$d" SessionStart s-part
  hook "$d" Stop s-part partial.jsonl
  hook "$d" SessionStart s-none
  hook "$d" Stop s-none nousage.jsonl
  hook "$d" SessionStart s-gone
  hook "$d" Stop s-gone missing.jsonl
  (cd "$d" && CODEPRESS_NOW=$NOW "$CODEPRESS" telemetry event Estimate --engine opencode --session s-est \
     --input-tokens 100 --output-tokens 40 </dev/null)
  cp_run "$d" telemetry ingest
  eq "record: one main-thread execution per session" \
     "$(q "$d" "sorted((s, len(v)) for s, v in main.items())")" \
     "[('s-est', 1), ('s-full', 1), ('s-gone', 1), ('s-none', 1), ('s-part', 1)]"
  eq "record: full usage summed once per message" \
     "$(q "$d" "main['s-full'][0]['usage']")" \
     "{'cache_creation_tokens': 120, 'cache_read_tokens': 300, 'input_tokens': 15, 'output_tokens': 70, 'reasoning_tokens': 12}"
  eq "record: full is native, with counts" \
     "$(q "$d" "[main['s-full'][0][k] for k in ('usage_source','messages','tool_calls','tool_failures','human_interventions','compactions','errors','retries')]")" \
     "['native', 3, 1, 1, 1, 1, 1, None]"
  eq "record: the subagent is its own execution, named by role" \
     "$(q "$d" "[(e['thread'], e['agent_id'], e['model'], e['usage']['input_tokens'], e['usage']['cache_creation_tokens']) for e in by['s-full'] if e['thread'] != 'main']")" \
     "[('agent-a1b2', 'Explore', 'claude-haiku-5-5', 7, 11)]"
  eq "record: partial keeps known values and nulls the unknown (never 0)" \
     "$(q "$d" "[main['s-part'][0]['usage'][k] for k in ('input_tokens','output_tokens','cache_read_tokens','cache_creation_tokens','reasoning_tokens')]")" \
     "[10, 15, None, None, None]"
  has "record: partial explains what is missing" "$(q "$d" "main['s-part'][0]['data_quality']")" "cache_read_tokens unavailable for 1 of 2 messages"
  eq "record: transcript without usage is missing, all null" \
     "$(q "$d" "(main['s-none'][0]['usage_source'], set(main['s-none'][0]['usage'].values()), main['s-none'][0]['human_interventions'])")" \
     "('missing', {None}, 1)"
  eq "record: no transcript at all is missing, counts unknown" \
     "$(q "$d" "(main['s-gone'][0]['usage_source'], set(main['s-gone'][0]['usage'].values()), main['s-gone'][0]['tool_calls'])")" \
     "('missing', {None}, None)"
  eq "record: an engine-reported estimate is estimated, not native" \
     "$(q "$d" "(main['s-est'][0]['usage_source'], main['s-est'][0]['engine'], main['s-est'][0]['usage']['input_tokens'], main['s-est'][0]['usage']['cache_read_tokens'])")" \
     "('estimated', 'opencode', 100, None)"
  eq "record: cache tokens are never folded into input" \
     "$(q "$d" "main['s-full'][0]['usage']['input_tokens'] == 15")" "True"
  eq "record: every execution carries schema version, instance and provider" \
     "$(q "$d" "sorted(set((e['schema_version'], len(e['instance_id']), e['provider']) for e in ex if e['engine'] == 'claude'))")" \
     "[(1, 16, 'anthropic')]"
  cp_run "$d" telemetry list
  has "record: list shows unknown values as —, not 0" "$OUT" "—"
}

test_multi_session_attribution() {
  local d; d=$(tproject)
  head -3 "$d/tx/full.jsonl" > "$d/tx/a.jsonl"
  cp "$d/tx/partial.jsonl" "$d/tx/b.jsonl"
  # session A starts with no explicit context: SessionStart resolves the active slug (walk/s1)
  hook "$d" SessionStart s-a "" 2026-11-27T09:59:00Z
  eq "attribution: SessionStart resolves the building slug" "$(cd "$d" && "$CODEPRESS" telemetry context)" "walk / s1  (active-slug)"
  hook "$d" Stop s-a a.jsonl 2026-11-27T10:00:06Z
  hook "$d" PreCompact s-a a.jsonl 2026-11-27T10:00:08Z ',"trigger":"auto"'
  tail -n +4 "$d/tx/full.jsonl" >> "$d/tx/a.jsonl"         # the session continues after compaction
  hook "$d" SessionStart s-a a.jsonl 2026-11-27T10:00:09Z ',"source":"compact"'
  hook "$d" Stop s-a a.jsonl 2026-11-27T10:00:30Z
  # session B is a restart, with the context now set explicitly
  cp_run "$d" telemetry context --galley walk --slug s1
  hook "$d" SessionStart s-b b.jsonl 2026-11-27T10:59:00Z ',"source":"resume"'
  hook "$d" SessionEnd s-b b.jsonl 2026-11-27T11:00:30Z ',"reason":"exit"'
  eq "attribution: every execution is walk / s1" \
     "$(q "$d" "sorted(set((e['galley_id'], e['slug_id']) for e in ex))")" "[('walk', 's1')]"
  eq "attribution: one main execution per session" \
     "$(q "$d" "sorted((s, len(v)) for s, v in main.items())")" "[('s-a', 1), ('s-b', 1)]"
  eq "attribution: usage across the compaction is one execution" \
     "$(q "$d" "(main['s-a'][0]['usage']['input_tokens'], main['s-a'][0]['compactions'])")" "(15, 1)"
  eq "attribution: the ended session is ended, the other open" \
     "$(q "$d" "(main['s-a'][0]['status'], main['s-b'][0]['status'])")" "('open', 'ended')"
  local ids; ids=$(q "$d" "sorted(e['execution_id'] for e in ex)")
  rm "$d/.codepress/telemetry/ingest-state.json" "$d/.codepress/telemetry/executions.jsonl"
  cp_run "$d" telemetry ingest
  eq "attribution: execution ids are stable across re-ingest" "$(q "$d" "sorted(e['execution_id'] for e in ex)")" "$ids"
  # an env override wins over context.json
  OUT=$(cd "$d" && CODEPRESS_GALLEY=walk CODEPRESS_SLUG=s2 "$CODEPRESS" telemetry context)
  eq "attribution: CODEPRESS_GALLEY/SLUG take precedence" "$OUT" "walk / s2  (env)"
}

test_dedupe() {
  local d; d=$(tproject)
  hook "$d" SessionStart s-d
  hook "$d" Stop s-d full.jsonl
  hook "$d" Stop s-d full.jsonl
  cp_run "$d" telemetry ingest
  cp_run "$d" telemetry ingest
  local want="{'cache_creation_tokens': 120, 'cache_read_tokens': 300, 'input_tokens': 15, 'output_tokens': 70, 'reasoning_tokens': 12}"
  eq "dedupe: usage counted once across repeated hooks and ingests" "$(q "$d" "main['s-d'][0]['usage']")" "$want"
  local n; n=$(wc -l < "$d/.codepress/telemetry/ledger.jsonl")
  rm "$d/.codepress/telemetry/ingest-state.json"             # force a full re-read
  cp_run "$d" telemetry ingest
  eq "dedupe: re-reading the whole transcript adds nothing" "$(wc -l < "$d/.codepress/telemetry/ledger.jsonl")" "$n"
  eq "dedupe: totals unchanged after the re-read" "$(q "$d" "main['s-d'][0]['usage']")" "$want"
  eq "dedupe: the message split over two lines is one message" "$(q "$d" "main['s-d'][0]['messages']")" "3"
}

test_no_prohibited_content_on_disk() {
  local d; d=$(tproject)
  echo "SENTINEL-FILECONTENT" > "$d/notes.txt"
  export CODEPRESS_TEST_SECRET="SENTINEL-ENV sk-ant-api03-SENTINELFAKESECRET"
  local x='"prompt":"SENTINEL-HOOKPROMPT","tool_input":{"command":"SENTINEL-HOOKTOOLARG"},"tool_response":{"stdout":"SENTINEL-HOOKOUTPUT"},"cwd":"/SENTINEL-CWD","source":"startup"'
  hook "$d" SessionStart s-p full.jsonl "$NOW" ",$x"
  hook "$d" PostToolUse s-p full.jsonl "$NOW" ",$x"
  hook "$d" PreCompact s-p full.jsonl "$NOW" ",$x"
  hook "$d" Stop s-p full.jsonl "$NOW" ",$x"
  hook "$d" SessionStart s-q partial.jsonl "$NOW" ",$x"
  hook "$d" SessionEnd s-q partial.jsonl "$NOW" ",$x"
  local out=""
  cp_run "$d" telemetry ingest;        out+="$OUT"
  cp_run "$d" telemetry list;          out+="$OUT"
  cp_run "$d" telemetry list --json;   out+="$OUT"
  local json="$OUT"
  cp_run "$d" telemetry context;       out+="$OUT"
  cp_run "$d" telemetry prune;         out+="$OUT"
  cp_run "$d" telemetry purge --galley nothing-here; out+="$OUT"
  unset CODEPRESS_TEST_SECRET
  assert "privacy: list --json is valid JSON" python3 -c 'import json,sys; json.loads(sys.argv[1])' "$json"
  assert "privacy: something was captured (the scan is not vacuous)" test -s "$d/.codepress/telemetry/ledger.jsonl"
  eq "privacy: no sentinel in any file under the telemetry path" \
     "$(grep -rl 'SENTINEL' "$d/.codepress/telemetry" || true)" ""
  eq "privacy: no fake secret under the telemetry path" "$(grep -rl 'sk-ant-' "$d/.codepress/telemetry" || true)" ""
  eq "privacy: no sentinel on stdout of any telemetry command" "$(printf '%s' "$out" | grep -c SENTINEL || true)" "0"
  assert "privacy: the loop-events outbox is untouched" test ! -e "$d/.codepress/loop-events"
  eq "privacy: no prohibited key anywhere under the telemetry path" \
     "$(cat "$d"/.codepress/telemetry/*.jsonl "$d"/.codepress/telemetry/events/*.jsonl | grep -oE '"(prompt|tool_input|tool_response|cwd|content|text|thinking|description)"' | sort -u || true)" ""
  # the write path itself: a floor key is refused, an unknown key is refused, config cannot lower the floor
  OUT=$(cd "$TLIB" && python3 -B - <<'PYEOF'
import telemetry as t
for rec in ({"kind": "event", "prompt": "x"}, {"kind": "event", "usage": {"tool_input": "x"}}, {"kind": "event", "made_up": 1}):
    try:
        t.persist("event", rec, t.FLOOR); print("accepted")
    except t.PrivacyError:
        print("refused")
PYEOF
)
  eq "privacy: persist refuses floor keys at any depth and unknown keys" "$(echo $OUT)" "refused refused refused"
  printf '\ntelemetry:\n  never-persist: [model]\n' >> "$d/.codepress/system/codepress.md"
  OUT=$(cd "$TLIB" && python3 -B -c 'import sys, telemetry as t; c=t.load_config(sys.argv[1]); print(t.FLOOR <= c["floor"], "model" in c["floor"])' "$d")
  eq "privacy: config extends the floor and never removes from it" "$OUT" "True True"
}

test_retention_prune_and_purge() {
  local d; d=$(tproject)
  local T="$d/.codepress/telemetry"
  mkdir -p "$T/events" "$T/receipts"
  # events (30 days): old+terminal → pruned; old+building galley → held; recent → kept
  cat > "$T/events/2026-10-01.jsonl" <<'EOF'
{"at":"2026-10-01T10:00:00.000Z","context_source":"env","event":"Stop","galley_id":"old","kind":"event","schema_version":1,"session_id":"e1"}
{"at":"2026-10-01T10:00:00.000Z","context_source":"env","event":"Stop","galley_id":"walk","kind":"event","schema_version":1,"session_id":"e2"}
EOF
  echo '{"at":"2026-11-20T10:00:00.000Z","context_source":"env","event":"Stop","galley_id":"old","kind":"event","schema_version":1,"session_id":"e3"}' > "$T/events/2026-11-20.jsonl"
  # ledger → executions (180 days)
  (cd "$TLIB" && python3 -B - "$d" <<'PYEOF'
import sys, telemetry as t
root = sys.argv[1]
store = t.Store(root, t.load_config(root))
def row(session, galley, at, fact="usage", key=None):
    r = {"schema_version": 1, "kind": "ledger", "fact": fact, "key": key or session + fact, "session_id": session,
         "thread": "main", "agent_id": None, "engine": "claude", "provider": "anthropic", "model": "m",
         "at": at, "galley_id": galley, "slug_id": None, "context_source": "env"}
    if fact == "usage":
        r["usage"] = {k: 1 for k in t.USAGE_KEYS}
    return r
rows = [row("x-old", "old", "2026-04-01T10:00:00.000Z"),        # expired, terminal        → pruned
        row("x-walk", "walk", "2026-04-01T10:00:00.000Z"),      # expired, building galley → held
        row("x-ovr", "gone", "2026-04-01T10:00:00.000Z"),       # expired, open override   → held
        row("x-rcpt", "old", "2026-03-15T10:00:00.000Z"),       # expired, receipt window  → held
        row("x-new", "old", "2026-11-01T10:00:00.000Z")]        # recent                   → kept (purged later)
store.append("ledger.jsonl", "ledger", rows)
t.rebuild_executions(store, rows)
PYEOF
)
  cat > "$T/costs.jsonl" <<'EOF'
{"at":"2025-10-01T10:00:00.000Z","galley_id":"old","execution_id":"zz"}
{"at":"2026-11-01T10:00:00.000Z","galley_id":"old","execution_id":"yy"}
EOF
  cat > "$T/audit.jsonl" <<'EOF'
{"action":"prune","at":"2025-09-01T10:00:00.000Z","counts":{},"kind":"audit","schema_version":1}
{"action":"override","at":"2025-09-01T10:00:00.000Z","kind":"audit","refs":{"galley_ids":["gone"]},"schema_version":1,"status":"open"}
EOF
  echo '{"key":"k1","payload_sha256":"ab","receipt_id":"r1","status":"spooled","window_from":"2026-03-01","window_to":"2026-03-31","at":"2024-01-01T00:00:00Z"}' > "$T/receipts/demo.jsonl"
  local rsum; rsum=$(shasum "$T/receipts/demo.jsonl")

  OUT=$(cd "$d" && CODEPRESS_NOW=$NOW "$CODEPRESS" telemetry prune 2>&1)
  has "prune: reports what it removed" "$OUT" "removed 4 record(s): events 1, executions 1, costs 1, audit 1"
  has "prune: reports held records" "$OUT" "held"
  has "prune: …because a galley is not done" "$OUT" "galley walk is not done"
  has "prune: …because of an open override" "$OUT" "referenced by an open override"
  has "prune: …because of an unconfirmed receipt" "$OUT" "inside an unconfirmed receipt's window"
  eq "prune: expired terminal event removed, held and recent kept" \
     "$(cat "$T"/events/*.jsonl | python3 -c 'import json,sys; print(sorted(json.loads(l)["session_id"] for l in sys.stdin))')" "['e2', 'e3']"
  eq "prune: executions left are the held and the recent" \
     "$(q "$d" "sorted(e['session_id'] for e in ex)")" "['x-new', 'x-ovr', 'x-rcpt', 'x-walk']"
  eq "prune: the open override survives its retention" "$(grep -c '"override"' "$T/audit.jsonl")" "1"
  eq "prune: receipts are never pruned" "$(shasum "$T/receipts/demo.jsonl")" "$rsum"

  OUT=$(cd "$d" && CODEPRESS_NOW=$NOW "$CODEPRESS" telemetry purge --galley old 2>&1)
  has "purge: removes the galley's unheld records" "$OUT" "events 1, executions 1, costs 1"
  eq "purge: the receipt-held execution of that galley survives" \
     "$(q "$d" "sorted(e['session_id'] for e in ex)")" "['x-ovr', 'x-rcpt', 'x-walk']"
  OUT=$(cd "$d" && CODEPRESS_NOW=$NOW "$CODEPRESS" telemetry purge --galley walk 2>&1)
  has "purge: a non-terminal galley's records are held, not removed" "$OUT" "removed 0 record(s)"
  has "purge: …and reported as held" "$OUT" "galley walk is not done"
  eq "purge: receipts still untouched" "$(shasum "$T/receipts/demo.jsonl")" "$rsum"
  eq "audit: prune and purge are recorded with counts only" \
     "$(python3 -c '
import json,sys
rows=[json.loads(l) for l in open(sys.argv[1])]
print(sorted({(r["action"], tuple(sorted(r))) for r in rows if r["action"] in ("prune","purge") and r["at"].startswith("2026-11-27")}))' "$T/audit.jsonl")" \
     "[('prune', ('action', 'at', 'counts', 'held', 'kind', 'schema_version')), ('purge', ('action', 'at', 'counts', 'galley_id', 'held', 'kind', 'schema_version'))]"
  cp_run "$d" telemetry purge
  eq "purge: refuses to run without a scope" "$RC" "2"
}

test_local_only_default
test_capture_off_writes_nothing
test_record_created_and_missing_null
test_multi_session_attribution
test_dedupe
test_no_prohibited_content_on_disk
test_retention_prune_and_purge
summary
