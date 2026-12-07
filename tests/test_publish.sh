#!/usr/bin/env bash
# CP07 (repository sharing) and CP08 (publishing): sanitised, allow-listed, aggregated payloads only.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
source "$(dirname "${BASH_SOURCE[0]}")/observe_fixture.sh"

test_repository_share_sanitised() {
  local d; d=$(obs_rich_project)
  cp_run "$d" telemetry share
  has "share off (default): says so" "$OUT" "nothing written"
  assert "share off: nothing written" test ! -e "$d/.codepress/telemetry/shared"
  printf '\ntelemetry:\n  repository:\n    share: aggregates\n    level: slug\n    fields: [galley_id, slug_id, agent_id, tokens, cost, executions]\n    redact: [agent_id]\n' >> "$d/.codepress/system/codepress.md"
  cp_run "$d" telemetry share
  local f="$d/.codepress/telemetry/shared/inst00000000000a.json"
  assert "share: one file per instance" test -s "$f"
  local s; s=$(cat "$f")
  eq "share: only allow-listed fields, redactions applied" "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sorted({k for g in d["galleys"] for k in g}))' "$f")" \
    "['cost', 'executions', 'galley_id', 'slug_id', 'tokens']"
  eq "share: aggregated per slug" "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print([(g["galley_id"], g["slug_id"], g["executions"]) for g in d["galleys"]])' "$f")" \
    "[('g-build', 's1', 1), ('g-build', 's2', 1), ('g-done', 'd1', 1)]"
  eq "share: estimated and missing usage are null, not 0" "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print([g["tokens"] for g in d["galleys"]])' "$f")" "[None, None, 10000]"
  lacks "share: no session id" "$s" '"sA"'
  lacks "share: no execution id" "$s" '"ex1"'
  lacks "share: no agent (redacted)" "$s" "implementation-engineer"
  lacks "share: no model or free text" "$s" "claude-opus"
  has "shared/ is the one committed telemetry folder" "$(cat "$d/.codepress/telemetry/.gitignore")" '!shared/'
  # prohibited content is refused even if configured
  printf '    fields: [galley_id, description]\n' >> "$d/.codepress/system/codepress.md"
  cp_run "$d" telemetry share
  lacks "share: a non-shareable field never appears" "$(cat "$f")" "description"
}

# ─── CP08: publisher adapters, against a local stub on 127.0.0.1 only ─────────

# Real publishers live outside this repository. The engine is tested with a demo one, installed into a copy of the CLI.
PUB_CLI=$(mktemp -d)
mkdir -p "$PUB_CLI/.codepress"
cp "$CODEPRESS" "$PUB_CLI/codepress"
cp -R "$REPO_ROOT/.codepress/system" "$PUB_CLI/.codepress/system"
cp -R "$REPO_ROOT/tests/fixtures/adapters/demo" "$PUB_CLI/.codepress/system/adapters/demo"
CODEPRESS="$PUB_CLI/codepress"
STUB_PIDS=()
TESTS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# stub_start <dir> — start tests/fixtures/publish_stub.py; sets STUB (its dir) and STUB_URL.
stub_start() {
  STUB="$1/stub"; mkdir -p "$STUB"
  python3 -B "$TESTS_DIR/fixtures/publish_stub.py" "$STUB" >/dev/null 2>&1 &
  STUB_PIDS+=($!); disown $! 2>/dev/null || true
  local i; for i in $(seq 1 50); do [[ -s "$STUB/port" ]] && break; sleep 0.1; done
  STUB_URL="http://127.0.0.1:$(cat "$STUB/port")"
}
stub_stop() { local p; for p in "${STUB_PIDS[@]:-}"; do [[ -n "$p" ]] && kill "$p" 2>/dev/null || true; done; STUB_PIDS=(); }
requests() { cat "$STUB/requests.log" 2>/dev/null || true; }
nreq() { requests | grep -c "$1" || true; }

# pub_cfg <dir> [key=value ...] — an authorised demo publisher (stub only); overrides replace keys.
pub_cfg() {
  local d="$1"; shift
  mkdir -p "$d/.codepress/knowledge/decisions"
  printf '# Decision: scoped test credential (fixture)\n' > "$d/.codepress/knowledge/decisions/scoped-key.md"
  python3 - "$d/.codepress/system/codepress.md" "$@" <<'PY'
import sys, re
p = sys.argv[1]
keys = [("enabled", "true"), ("granted_by", "Pat Example"), ("granted_on", "2026-11-20"),
        ("credential-decision", ".codepress/knowledge/decisions/scoped-key.md"), ("domain", "engineering"),
        ("domain-registered-on", "2026-11-20"), ("data-classification", "personal"), ("space", "testspace"),
        ("endpoint-env", "CODEPRESS_DEMO_URL"), ("key-env", "CODEPRESS_DEMO_KEY"), ("level", "galley"),
        ("fields", "[galley_id, tokens, cost, executions, verification, findings]")]
over = dict(a.split("=", 1) for a in sys.argv[2:])
text = open(p).read().split("\ntelemetry:\n")[0].rstrip("\n")
body = "".join("      %s: %s\n" % (k, over.pop(k, v)) for k, v in keys)
body += "".join("      %s: %s\n" % kv for kv in over.items())
open(p, "w").write(text + "\n\ntelemetry:\n  publish:\n    demo:\n" + body)
PY
}
receipts_json() { cat "$1/.codepress/telemetry/receipts/demo.jsonl" 2>/dev/null || true; }
latest_status() {
  python3 -c 'import json,sys
rows=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]
last={}
for r in rows: last[r["receipt_id"]]=r
print(" ".join(r["status"] for r in last.values() if r["status"]!="previewed"))' "$1/.codepress/telemetry/receipts/demo.jsonl"
}
body_of() { printf '%s\n' "$1" | awk '/^--- body ---$/{f=1;next} /^--- end ---$/{f=0} f'; }

test_permission_denied_without_grant() {
  local d; d=$(obs_rich_project); stub_start "$d"
  export CODEPRESS_DEMO_URL="$STUB_URL" CODEPRESS_DEMO_KEY="scoped-test-key"
  cp_run "$d" telemetry publish demo --confirm
  eq "no publisher configured: non-zero exit" "$RC" "1"
  has "no publisher configured: says not enabled" "$OUT" "publisher is not enabled"
  local case want
  while IFS='|' read -r case want; do
    pub_cfg "$d" $case
    cp_run "$d" telemetry publish demo --confirm
    [[ "$RC" -ne 0 ]] && pass "denied ($case): non-zero exit" || fail "denied ($case): non-zero exit"
    has "denied ($case): specific reason" "$OUT" "$want"
    has "denied ($case): says nothing was sent" "$OUT" "nothing was sent"
  done <<'CASES'
enabled=false|publisher is not enabled
granted_by=|no recorded grant
credential-decision=|credential-decision is blank
credential-decision=.codepress/knowledge/decisions/missing.md|does not exist
domain=|domain is blank
domain-registered-on=|domain-registered-on is blank
data-classification=work|data-classification must be 'personal'
data-classification=|data-classification must be 'personal'
key-env=|key-env is unset
key-env=DEMO_OWNER_KEY|names the owner credential
key-env=DEMO_OWNER_KEYS|names the owner credential
key-env=CODEPRESS_UNSET_KEY|is not set in the environment
level=session|never sessions
CASES
  DEMO_OWNER_KEY=owner-key-never-read pub_cfg "$d" key-env=DEMO_OWNER_KEY
  DEMO_OWNER_KEY=owner-key-never-read cp_run "$d" telemetry publish demo --confirm
  has "owner key refused even when set" "$OUT" "names the owner credential"
  pub_cfg "$d"; unset CODEPRESS_DEMO_URL
  cp_run "$d" telemetry publish demo --confirm
  has "no endpoint: denied" "$OUT" "endpoint-env CODEPRESS_DEMO_URL is not set"
  export CODEPRESS_DEMO_URL="http://192.0.2.1:8080"
  cp_run "$d" telemetry publish demo --confirm
  has "plain http off loopback: denied" "$OUT" "endpoint must be https"
  eq "stub received zero requests across every denial" "$(requests | wc -l | tr -d ' ')" "0"
  lacks "the owner key never reaches the store" "$(cat "$d"/.codepress/telemetry/*.jsonl "$d"/.codepress/telemetry/receipts/* 2>/dev/null)" "owner-key-never-read"
  # grant / revoke record who, in codepress.md
  pub_cfg "$d" granted_by= granted_on=
  cp_run "$d" telemetry grant demo
  eq "grant needs --by" "$RC" "2"
  cp_run "$d" telemetry grant demo --by "Pat Example"
  has "grant: recorded in codepress.md" "$(cat "$d/.codepress/system/codepress.md")" "granted_by: Pat Example"
  has "grant: audited" "$(cat "$d/.codepress/telemetry/audit.jsonl")" '"action":"publish-grant"'
  cp_run "$d" telemetry revoke demo --by "Pat Example"
  has "revoke: disables the publisher" "$(cat "$d/.codepress/system/codepress.md")" "enabled: false"
  cp_run "$d" telemetry publish demo --confirm
  has "revoked: denied" "$OUT" "no recorded grant"
  stub_stop; unset CODEPRESS_DEMO_URL CODEPRESS_DEMO_KEY
}

test_dry_run_previews_exact_payload() {
  local d; d=$(obs_rich_project); stub_start "$d"; pub_cfg "$d"
  export CODEPRESS_DEMO_URL="$STUB_URL" CODEPRESS_DEMO_KEY="scoped-test-key"
  cp_run "$d" telemetry publish demo
  eq "preview: exit 0" "$RC" "0"
  has "preview: says nothing sent" "$OUT" "nothing sent"
  eq "preview: zero requests" "$(requests | wc -l | tr -d ' ')" "0"
  local preview sha; preview=$(body_of "$OUT"); sha=$(printf '%s\n' "$OUT" | sed -n 's/^payload_sha256: //p' | head -1)
  assert "preview: prints a sha256" test ${#sha} -eq 64
  has "preview: body embeds that sha256" "$preview" "payload_sha256: $sha"
  eq "preview: embedded payload hashes to the printed sha256" "$(printf '%s' "$preview" | python3 -c '
import json,sys,hashlib,re
b=json.loads(sys.stdin.read()); m=re.search(r"```json\n(.*)\n```", b["content"], re.S)
print(hashlib.sha256(json.dumps(json.loads(m.group(1)),sort_keys=True,separators=(",",":")).encode()).hexdigest())')" "$sha"
  cp_run "$d" telemetry publish demo --confirm
  has "confirm: sent" "$OUT" "sent"
  eq "confirm: one POST" "$(nreq 'POST /records')" "1"
  has "confirm: authenticates with the scoped key" "$(requests)" "POST /records auth=yes"
  eq "confirm: byte-identical to the preview" "$(cat "$STUB/bodies.log")" "$preview"
  local allowed='adapter at destination idempotency_key kind payload_sha256 receipt_id record_id schema_version status window_from window_to'
  eq "receipts: metadata keys only" "$(receipts_json "$d" | python3 -c '
import json,sys; ks=set()
for l in sys.stdin: ks|=set(json.loads(l))
print(" ".join(sorted(ks)))')" "$allowed"
  local r; r=$(receipts_json "$d")
  lacks "receipts: no payload content" "$r" "g-done"
  lacks "receipts: no body" "$r" "content"
  stub_stop; unset CODEPRESS_DEMO_URL CODEPRESS_DEMO_KEY
}

test_redaction_and_no_raw_sessions() {
  local d; d=$(obs_rich_project)
  sed -i.bak 's/seen in review/SENTINEL-FINDING-TEXT/' "$d/.codepress/product/galleys/g-done/review.md"
  printf '\nSENTINEL-SLUG-BODY\n' >> "$d/.codepress/product/galleys/g-done/slugs/d1.md"
  pub_cfg "$d" level=slug "redact=[executions, cost]" "fields=[galley_id, slug_id, agent_id, model, tokens, cost, executions, findings, description, session_id]"
  cp_run "$d" telemetry publish demo
  local b; b=$(body_of "$OUT")
  # rows are aggregates: per-execution agent and model never appear; undated executions fall outside
  # every completed-day window (ex3 has no start)
  eq "slug level: one aggregate row per dated slug" "$(printf '%s' "$b" | python3 -c '
import json,sys,re
c=json.loads(sys.stdin.read())["content"]; p=json.loads(re.search(r"```json\n(.*)\n```", c, re.S).group(1))
print(sorted({k for g in p["galleys"] for k in g}), [(g["galley_id"], g["slug_id"]) for g in p["galleys"]])')" \
    "['findings', 'galley_id', 'slug_id', 'tokens'] [('g-build', 's2'), ('g-done', 'd1')]"
  lacks "redacted: executions absent" "$b" '\"executions\"'
  lacks "redacted: cost absent at every depth" "$b" '\"cost\"'
  lacks "not shareable: description never appears" "$b" "description"
  lacks "no session id" "$b" '\"sA\"'
  lacks "no session field" "$b" "session_id"
  lacks "no execution id" "$b" '\"ex1\"'
  lacks "no finding free text" "$b" "SENTINEL-FINDING-TEXT"
  lacks "no slug body" "$b" "SENTINEL-SLUG-BODY"
  lacks "free text off by default: no titles" "$b" '\"title\"'
  pub_cfg "$d" include-free-text=true
  cp_run "$d" telemetry publish demo
  has "include-free-text: true adds titles" "$(body_of "$OUT")" '\"title\"'
  pub_cfg "$d" level=session
  cp_run "$d" telemetry publish demo
  has "level session: rejected in preview too" "$OUT" "never sessions"
  lacks "level session: no body" "$OUT" "--- body ---"
}

test_duplicate_publish_idempotent() {
  local d; d=$(obs_rich_project); stub_start "$d"; pub_cfg "$d"
  export CODEPRESS_DEMO_URL="$STUB_URL" CODEPRESS_DEMO_KEY="scoped-test-key"
  cp_run "$d" telemetry publish demo --confirm
  cp_run "$d" telemetry publish demo --confirm
  eq "republish: exit 0" "$RC" "0"
  has "republish: already published" "$OUT" "already published"
  eq "republish: nothing new sent" "$(nreq 'POST /records')" "1"
  eq "republish: receipt confirmed by read-back" "$(latest_status "$d")" "confirmed"
  # 409 with a matching sha256 → confirmed; a different sha256 → conflict, nothing overwritten
  local e sha; e=$(obs_rich_project); pub_cfg "$e"
  cp_run "$e" telemetry publish demo; sha=$(printf '%s\n' "$OUT" | sed -n 's/^payload_sha256: //p' | head -1)
  local t="codepress-inst00000000000a-daily-v1"
  printf '{"%s": "# earlier\\npayload_sha256: %s\\n"}' "$t" "$sha" > "$STUB/seed.json"; : > "$STUB/requests.log"
  cp_run "$e" telemetry publish demo --confirm
  has "409 + same sha256: confirmed" "$OUT" "confirmed"
  eq "409 + same sha256: receipt confirmed" "$(latest_status "$e")" "confirmed"
  has "409: read back via /record" "$(requests)" "GET /record"
  local f; f=$(obs_rich_project); pub_cfg "$f"
  printf '{"%s": "# other\\npayload_sha256: %064d\\n"}' "$t" 0 > "$STUB/seed.json"
  printf 'reset' > "$STUB/mode"; stub_stop; stub_start "$f"   # fresh in-memory records, seeded
  export CODEPRESS_DEMO_URL="$STUB_URL"
  printf '{"%s": "# other\\npayload_sha256: %064d\\n"}' "$t" 0 > "$STUB/seed.json"
  cp_run "$f" telemetry publish demo --confirm
  eq "409 + different sha256: non-zero exit" "$RC" "1"
  has "409 + different sha256: conflict, nothing overwritten" "$OUT" "nothing overwritten"
  eq "409 + different sha256: receipt conflict" "$(latest_status "$f")" "conflict"
  lacks "never uses /overwrite, /unrelated-a or /unrelated-b" "$(requests)" "/overwrite"
  stub_stop; unset CODEPRESS_DEMO_URL CODEPRESS_DEMO_KEY
}

test_demo_unavailable_spools_and_retries() {
  local d; d=$(obs_rich_project); pub_cfg "$d"
  export CODEPRESS_DEMO_KEY="scoped-test-key" CODEPRESS_PUBLISH_TIMEOUT=1
  cp_run "$d" status; local st0="$OUT"; cp_run "$d" lint; local lint0="$OUT|$RC"
  export CODEPRESS_DEMO_URL="http://127.0.0.1:9"     # nothing listens: connection refused
  cp_run "$d" telemetry publish demo --confirm
  eq "refused: exit 0" "$RC" "0"
  has "refused: spooled" "$OUT" "spooled"
  eq "refused: one spool file" "$(ls "$d/.codepress/telemetry/outbox/demo" | wc -l | tr -d ' ')" "1"
  eq "refused: receipt spooled" "$(latest_status "$d")" "spooled"
  stub_start "$d"; export CODEPRESS_DEMO_URL="$STUB_URL"
  for m in 503 500 timeout; do
    printf '%s' "$m" > "$STUB/mode"
    cp_run "$d" telemetry publish demo --confirm
    has "$m: spooled" "$OUT" "spooled"
  done
  eq "still one spool file (keyed by window)" "$(ls "$d/.codepress/telemetry/outbox/demo" | wc -l | tr -d ' ')" "1"
  eq "no record written while unavailable" "$(nreq 'POST /records')" "0"
  cp_run "$d" status; eq "status unaffected by publishing" "$OUT" "$st0"
  cp_run "$d" lint; eq "lint unaffected by publishing" "$OUT|$RC" "$lint0"
  cp_run "$d" costs check g-build; [[ "$RC" -ne 3 ]] && pass "check runs with a spool present" || fail "check runs with a spool present"
  printf 'ok' > "$STUB/mode"; : > "$STUB/requests.log"
  cp_run "$d" telemetry retry demo
  has "retry: sent" "$OUT" "sent"
  eq "retry: exactly one POST" "$(nreq 'POST /records')" "1"
  assert "retry: spool removed" test -z "$(ls "$d/.codepress/telemetry/outbox/demo")"
  eq "retry: receipt sent" "$(latest_status "$d")" "sent"
  cp_run "$d" telemetry retry demo
  has "retry again: nothing spooled" "$OUT" "nothing spooled"
  eq "retry again: no second POST" "$(nreq 'POST /records')" "1"
  # a revoke stops spooled sends
  local e; e=$(obs_rich_project); pub_cfg "$e"
  printf '503' > "$STUB/mode"
  cp_run "$e" telemetry publish demo --confirm
  cp_run "$e" telemetry revoke demo --by "Pat Example"
  has "revoke: discards the spool" "$OUT" "1 spooled payload(s) discarded"
  printf 'ok' > "$STUB/mode"; : > "$STUB/requests.log"
  cp_run "$e" telemetry retry demo
  eq "revoked: nothing sent" "$(nreq 'POST')" "0"
  eq "revoked: receipt revoked" "$(latest_status "$e")" "revoked"
  stub_stop; unset CODEPRESS_DEMO_URL CODEPRESS_DEMO_KEY CODEPRESS_PUBLISH_TIMEOUT
}

test_repository_share_sanitised
test_permission_denied_without_grant
test_dry_run_previews_exact_payload
test_redaction_and_no_raw_sessions
test_duplicate_publish_idempotent
test_demo_unavailable_spools_and_retries
stub_stop
summary
