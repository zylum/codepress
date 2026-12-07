#!/usr/bin/env bash
# Tests for the verifier-verdict gate on `codepress galley move <g> done`
# and the --force waiver trail (verifier-verdict-gate slug). Test function
# names match the `test:` refs in the enforced-acceptance galley.
set -euo pipefail

CODEPRESS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/codepress"
PASS=0
FAIL=0

pass() { echo "PASS  $1"; PASS=$((PASS + 1)); }
fail() { echo "FAIL  $1"; FAIL=$((FAIL + 1)); }

# ── Fixture helpers ───────────────────────────────────────────────────────────

mk_project() {
  local d
  d=$(mktemp -d)
  mkdir -p "$d/.codepress/system"
  mkdir -p "$d/.codepress/product/galleys"
  mkdir -p "$d/.codepress/views"
  cat > "$d/.codepress/system/codepress.md" <<'EOF'
codepress-version: 0.5.0

engines:
  build: opencode
  verifier: claude
EOF
  echo "$d"
}

# All-green galley (single check: true AC) in review status, signals filled.
mk_green_galley() {
  local dir="$1" name="$2"
  mkdir -p "$dir/.codepress/product/galleys/$name/slugs"
  cat > "$dir/.codepress/product/galleys/$name/galley.md" <<EOF
---
id: $name
status: review
---

# Galley: $name

## Acceptance Criteria

- [ ] AC1 · check: true
- [ ] AC2 · check: true
EOF
}

# mk_review <dir> <name> <verdict-content> — verdict block content from arg
mk_review() {
  local dir="$1" name="$2" verdict="${3:-}"
  cat > "$dir/.codepress/product/galleys/$name/review.md" <<EOF
# Review: $name

## Signals
- a real observation

## Verdict
$verdict
EOF
}

galley_status() {
  grep -m1 '^status:' "$1/.codepress/product/galleys/$2/galley.md" | sed 's/status: *//'
}

try_move_done() {
  local d="$1" name="$2"
  shift 2
  set +e
  MOVE_OUT=$(cd "$d" && "$CODEPRESS" galley move "$name" done "$@" 2>&1)
  MOVE_RC=$?
  set -e
}

# ── AC5: done requires a complete, independent verdict ───────────────────────

test_done_requires_independent_verdict() {
  local T d

  # (a) no Verdict block at all → refused
  T="move to done refused when review.md has no Verdict block"
  d=$(mk_project)
  mk_green_galley "$d" "gv"
  mk_review "$d" "gv" ""
  try_move_done "$d" "gv"
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -qi "verdict" && [[ "$(galley_status "$d" gv)" == "review" ]]; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"

  # (b) verified-by equals engines.build → refused (self-certification)
  T="move to done refused when verified-by equals engines.build"
  d=$(mk_project)
  mk_green_galley "$d" "gv"
  mk_review "$d" "gv" "AC1: pass-test — check exited 0
AC2: pass-test — check exited 0
verified-by: opencode
verified-on: 2026-07-11"
  try_move_done "$d" "gv"
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -q "equals engines.build"; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"

  # (c) a failing AC verdict → refused
  T="move to done refused when any AC is verdicted fail"
  d=$(mk_project)
  mk_green_galley "$d" "gv"
  mk_review "$d" "gv" "AC1: pass-test — check exited 0
AC2: fail — behaviour not wired end-to-end
verified-by: claude
verified-on: 2026-07-11"
  try_move_done "$d" "gv"
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -q "AC2: fail"; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"

  # (d) an AC missing from the verdict → refused
  T="move to done refused when an AC has no verdict line"
  d=$(mk_project)
  mk_green_galley "$d" "gv"
  mk_review "$d" "gv" "AC1: pass-test — check exited 0
verified-by: claude
verified-on: 2026-07-11"
  try_move_done "$d" "gv"
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -q "no line for AC2"; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"

  # (e) complete independent verdict → move succeeds
  T="move to done succeeds with a complete independent verdict"
  d=$(mk_project)
  mk_green_galley "$d" "gv"
  mk_review "$d" "gv" "AC1: pass-test — check exited 0
AC2: pass-test — check exited 0
verified-by: claude
verified-on: 2026-07-11"
  try_move_done "$d" "gv"
  if [[ "$MOVE_RC" -eq 0 ]] && [[ "$(galley_status "$d" gv)" == "done" ]]; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"

  # (f) verdict must not be builder-written even when engines block is absent
  #     (both default to claude → equality → refused)
  T="missing engines block → verified-by claude refused (defaults collide)"
  d=$(mk_project)
  echo "codepress-version: 0.5.0" > "$d/.codepress/system/codepress.md"
  mk_green_galley "$d" "gv"
  mk_review "$d" "gv" "AC1: pass-test — check exited 0
AC2: pass-test — check exited 0
verified-by: claude
verified-on: 2026-07-11"
  try_move_done "$d" "gv"
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -q "equals engines.build"; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"
}

# ── AC6: --force bypasses any refused move and records a waiver ──────────────

test_force_records_waiver() {
  local T d rfile

  T="--force bypasses the verdict gate and moves to done"
  d=$(mk_project)
  mk_green_galley "$d" "gw"
  mk_review "$d" "gw" ""
  try_move_done "$d" "gw"          # refused first (no verdict)
  local refused_rc=$MOVE_RC
  try_move_done "$d" "gw" --force  # then forced
  if [[ "$refused_rc" -ne 0 && "$MOVE_RC" -eq 0 ]] && [[ "$(galley_status "$d" gw)" == "done" ]]; then
    pass "$T"
  else
    fail "$T"
    echo "      refused_rc=$refused_rc rc=$MOVE_RC output: $MOVE_OUT"
  fi

  T="--force appends a dated waiver line to review.md"
  rfile="$d/.codepress/product/galleys/gw/review.md"
  if grep -q "^> waived: $(date +%Y-%m-%d) review→done by human — unstated" "$rfile"; then
    pass "$T"
  else
    fail "$T"
    echo "      review.md tail: $(tail -3 "$rfile")"
  fi
  rm -rf "$d"

  T="--force --reason records the stated reason in the waiver"
  d=$(mk_project)
  mk_green_galley "$d" "gx"
  mk_review "$d" "gx" ""
  try_move_done "$d" "gx" --force --reason "accepting risk for demo"
  rfile="$d/.codepress/product/galleys/gx/review.md"
  if [[ "$MOVE_RC" -eq 0 ]] && grep -q "by human — accepting risk for demo" "$rfile"; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC review.md tail: $(tail -3 "$rfile")"
  fi
  rm -rf "$d"

  T="--force on a failing-check review move also records a waiver"
  d=$(mk_project)
  mkdir -p "$d/.codepress/product/galleys/gy/slugs"
  cat > "$d/.codepress/product/galleys/gy/galley.md" <<'EOF'
---
id: gy
status: delivering
---

# Galley: gy

## Acceptance Criteria

- [ ] AC1 · check: false
EOF
  mk_review "$d" "gy" ""
  set +e
  MOVE_OUT=$(cd "$d" && "$CODEPRESS" galley move gy review --force 2>&1)
  MOVE_RC=$?
  set -e
  rfile="$d/.codepress/product/galleys/gy/review.md"
  if [[ "$MOVE_RC" -eq 0 ]] && [[ "$(galley_status "$d" gy)" == "review" ]] \
     && grep -q "^> waived: $(date +%Y-%m-%d) delivering→review by human — unstated" "$rfile"; then
    pass "$T"
  else
    fail "$T"
    echo "      rc=$MOVE_RC output: $MOVE_OUT"
  fi
  rm -rf "$d"
}


# ── CP02: independence by risk (D2) and floors that cannot be lowered ────────

LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/.codepress/system/lib"

# ig_slug <dir> <galley> <id> <frontmatter lines>
ig_slug() {
  printf -- '---\nid: %s\nstatus: closed\ngalley: %s\n%s\n---\n# Slug: %s\n' "$3" "$2" "$4" "$3" \
    > "$1/.codepress/product/galleys/$2/slugs/$3.md"
}

# ig_telemetry <dir> <galley> — builder session b1 (opencode, implementation-engineer); a verify-mode
# session v1 without a ticket; a verify session v2 under ticket T1 (issued for this galley).
ig_telemetry() {
  local t="$1/.codepress/telemetry" g="$2"
  mkdir -p "$t"
  {
    echo "{\"galley_id\":\"$g\",\"session_id\":\"b1\",\"engine\":\"opencode\",\"agent_id\":\"implementation-engineer\",\"model\":\"m-build\",\"thread\":\"main\"}"
    echo "{\"galley_id\":\"$g\",\"session_id\":\"v1\",\"engine\":\"opencode\",\"mode\":\"verify\",\"thread\":\"main\"}"
    echo "{\"galley_id\":\"$g\",\"session_id\":\"v2\",\"engine\":\"opencode\",\"mode\":\"verify\",\"ticket\":\"T1\",\"thread\":\"main\"}"
  } > "$t/executions.jsonl"
  echo "{\"galley_id\":\"$g\",\"ticket\":\"T1\",\"engine\":\"opencode\",\"mode\":\"verify\"}" > "$t/verifications.jsonl"
}

V_ACS=$'AC1: pass-test — ok\nAC2: pass-test — ok\nverified-on: 2026-11-27'

# ig_case <label> <slug frontmatter> <verdict identity lines> <want rc 0|1> [expected text]
ig_case() {
  local label="$1" fm="$2" ident="$3" want="$4" text="${5:-}"
  local d; d=$(mk_project)
  mk_green_galley "$d" g
  ig_slug "$d" g s1 "$fm"
  ig_telemetry "$d" g
  mk_review "$d" g "$V_ACS"$'\n'"$ident"
  try_move_done "$d" g
  local ok=true
  if [[ "$want" == 0 && "$MOVE_RC" -ne 0 ]] || [[ "$want" == 1 && "$MOVE_RC" -eq 0 ]]; then ok=false; fi
  if [[ -n "$text" ]] && ! echo "$MOVE_OUT" | grep -qF -- "$text"; then ok=false; fi
  if $ok; then pass "$label"; else fail "$label"; echo "      rc=$MOVE_RC output: $MOVE_OUT"; fi
  rm -rf "$d"
}

test_independence_by_risk() {
  local same=$'verified-by: opencode\nverified-model: m-verify'
  # low: same engine + different agent + fresh (verify-mode) session
  ig_case "low: same engine, different agent, fresh session → pass" "risk: low" \
    "$same"$'\nverified-agent: test-engineer\nverified-session: v1' 0
  ig_case "low: a different agent alone is refused" "risk: low" \
    "$same"$'\nverified-agent: test-engineer' 1 "a different agent alone is not independent"
  ig_case "low: the builder's agent is refused" "risk: low" \
    "$same"$'\nverified-agent: implementation-engineer\nverified-session: v1' 1 "also built this galley"
  ig_case "low: a builder session is refused" "risk: low" \
    "$same"$'\nverified-agent: test-engineer\nverified-session: b1' 1 "is a builder session"
  # medium: only an independent-context session (a codepress verify ticket)
  ig_case "medium: fresh session without a ticket is refused" "risk: medium" \
    "$same"$'\nverified-agent: test-engineer\nverified-session: v1' 1 "requires context-session"
  ig_case "medium: verify-ticket session → pass" "risk: medium" \
    "$same"$'\nverified-agent: test-engineer\nverified-session: T1' 0
  # high: only an engine that built no slug
  ig_case "high: same engine with a ticket is refused" "risk: high" \
    "$same"$'\nverified-agent: test-engineer\nverified-session: T1' 1 "requires engine"
  ig_case "high: a different engine → pass" "risk: high" $'verified-by: claude' 0
  ig_case "high: an engine that built one slug is refused" $'risk: high\nengine: claude' $'verified-by: claude' 1 "built a slug"
  # critical / security-sensitive: different engine + recorded human approval
  ig_case "critical: different engine without approval is refused" "risk: critical" $'verified-by: claude' 1 "requires engine+human"
  ig_case "security-sensitive counts as critical" $'risk: low\nsecurity_sensitive: true' $'verified-by: claude' 1 "risk critical"
  ig_case "critical: different engine + verification-approved-by → pass" "risk: critical" \
    $'verified-by: claude\nverification-approved-by: Sam Reviewer' 0
  # legacy bare-engine verdicts keep today's rule
  ig_case "legacy: bare verified-by of another engine → pass" "risk: medium" $'verified-by: claude' 0
  ig_case "legacy: bare verified-by equal to engines.build → refused" "risk: medium" $'verified-by: opencode' 1 "equals engines.build"
  # identities are recorded: builder in executions, verifier in the Verdict
  local got
  got=$(cd "$LIB" && python3 -B -c '
import routing
v = routing.verdict_fields("verified-by: a\nverified-model: b\nverified-agent: c\nverified-session: d\nverification-approved-by: e")
print(sorted(k for k, x in v.items() if x))')
  if [[ "$got" == "['verification-approved-by', 'verified-agent', 'verified-by', 'verified-model', 'verified-session']" ]]; then
    pass "verifier engine, model, agent and session are read from the Verdict"; else fail "verdict identity fields ($got)"; fi
}

# Found in the CP09 AC5 demo: telemetry is local, so on a clone the gate knew only the configured build engine
# and passed the engine that really built the galley. No builder record is not evidence of a different engine.
# un_case <label> <slug frontmatter> <verdict identity> <want rc> [expected text] [execution record]
un_case() {
  local label="$1" d t ok=true
  d=$(mk_project)
  mk_green_galley "$d" g
  ig_slug "$d" g s1 "$2"
  if [[ -n "${6:-}" ]]; then
    t="$d/.codepress/telemetry"; mkdir -p "$t"
    printf '%s\n' "$6" > "$t/executions.jsonl"
  fi
  mk_review "$d" g "$V_ACS"$'\n'"$3"
  try_move_done "$d" g
  if [[ "$4" == 0 && "$MOVE_RC" -ne 0 ]] || [[ "$4" == 1 && "$MOVE_RC" -eq 0 ]]; then ok=false; fi
  if [[ -n "${5:-}" ]] && ! echo "$MOVE_OUT" | grep -qF -- "$5"; then ok=false; fi
  if $ok; then pass "$label"; else fail "$label"; echo "      rc=$MOVE_RC output: $MOVE_OUT"; fi
  rm -rf "$d"
}

test_missing_builder_record_is_not_independence() {
  local by='verified-by: claude' att=$'\nbuilders-attested-by: A Human' ok=$'\nverification-approved-by: A Human'
  local none="no record of which engines built"
  un_case "unrecorded: high is refused without builder telemetry" "risk: high" "$by" 1 "$none"
  un_case "unrecorded: high passes when a human attests the builders" "risk: high" "$by$att" 0
  un_case "unrecorded: critical approval alone does not attest the builders" "risk: critical" "$by$ok" 1 "$none"
  un_case "unrecorded: critical passes with approval and attestation" "risk: critical" "$by$ok$att" 0
  un_case "unrecorded: medium keeps the configured-engine rule" "risk: medium" "$by" 0
  un_case "unrecorded: attestation cannot clear the configured builder" "risk: high" "verified-by: opencode$att" 1 "equals engines.build"
  un_case "unrecorded: the verifier's own session is not a builder record" "risk: high" "$by" 1 "$none" \
    '{"galley_id":"g","session_id":"v1","engine":"opencode","mode":"verify"}'
  un_case "unrecorded: a record with no engine is not a builder record" "risk: high" "$by" 1 "$none" \
    '{"galley_id":"g","session_id":"b1","engine":null}'
  un_case "unrecorded: another galley's builder is not this one's" "risk: high" "$by" 1 "$none" \
    '{"galley_id":"other","session_id":"b1","engine":"opencode"}'
  un_case "recorded: attestation cannot override a recorded builder" "risk: high" "$by$att" 1 "built a slug" \
    '{"galley_id":"g","session_id":"b1","engine":"claude"}'
}

test_risk_floors_not_weakened() {
  local d out
  d=$(mk_project)
  printf '\nverification:\n  independence:\n    high: agent-session\n    critical: engine\n' >> "$d/.codepress/system/codepress.md"
  mk_green_galley "$d" g
  ig_slug "$d" g s1 "risk: high"
  ig_telemetry "$d" g
  mk_review "$d" g "$V_ACS"$'\nverified-by: opencode\nverified-agent: test-engineer\nverified-session: T1'
  out=$(cd "$d" && "$CODEPRESS" lint 2>&1 || true)
  if echo "$out" | grep -q 'I001' && echo "$out" | grep -q 'independence.high is agent-session, below the floor'; then
    pass "floors: lint reports project config below the high floor"; else fail "floors: lint I001 (project)"; echo "$out" | head -20; fi
  if echo "$out" | grep -q 'independence.critical is engine, below the floor'; then
    pass "floors: lint reports project config below the critical floor"; else fail "floors: lint I001 critical"; fi
  try_move_done "$d" g
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -q "requires engine"; then
    pass "floors: the gate still enforces the high floor"; else fail "floors: gate enforces floor"; echo "      $MOVE_OUT"; fi
  rm -rf "$d"
  d=$(mk_project)
  mk_green_galley "$d" g
  printf -- '---\nid: g\nstatus: review\nindependence: agent-session\n---\n# Galley: g\n\n## Acceptance Criteria\n\n- [ ] AC1 · check: true\n' \
    > "$d/.codepress/product/galleys/g/galley.md"
  ig_slug "$d" g s1 $'risk: critical\nindependence: engine'
  out=$(cd "$d" && "$CODEPRESS" lint 2>&1 || true)
  if echo "$out" | grep -q 'galley independence is agent-session' && echo "$out" | grep -q 'slug s1 independence is engine'; then
    pass "floors: lint reports galley and slug overrides below the floor"; else fail "floors: lint I001 (galley/slug)"; echo "$out" | head -20; fi
  ig_telemetry "$d" g
  mk_review "$d" g $'AC1: pass-test — ok\nverified-on: 2026-11-27\nverified-by: claude'
  try_move_done "$d" g
  if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -q "requires engine+human"; then
    pass "floors: the gate still enforces the critical floor"; else fail "floors: gate enforces critical floor"; echo "      $MOVE_OUT"; fi
  rm -rf "$d"
}

# ── Verdict outcomes: say how each criterion passed ──────────────────────────

# outcome_case <name> <expect ok|refused> <grep> <verdict lines> [unused] [slug-body]
outcome_case() {
  local T="$1" want="$2" pat="$3" lines="$4" slug="${6:-}" d
  d=$(mk_project)
  mk_green_galley "$d" "gv"
  [[ -n "$slug" ]] && printf '%s\n' "$slug" > "$d/.codepress/product/galleys/gv/slugs/s1.md"
  mk_review "$d" "gv" "$lines
verified-by: claude
verified-on: 2026-12-06"
  try_move_done "$d" "gv"
  if [[ "$want" == ok ]]; then
    if [[ "$MOVE_RC" -eq 0 ]] && echo "$MOVE_OUT" | grep -qF -- "$pat"; then pass "$T"; else fail "$T"; echo "      rc=$MOVE_RC output: $MOVE_OUT"; fi
  else
    if [[ "$MOVE_RC" -ne 0 ]] && echo "$MOVE_OUT" | grep -qF -- "$pat"; then pass "$T"; else fail "$T"; echo "      rc=$MOVE_RC output: $MOVE_OUT"; fi
  fi
  rm -rf "$d"
}

MANUAL_SLUG=$'---\nid: s1\nstatus: done\n---\n# Slug: s1\n\n## Acceptance checklist\n- [x] AC1 · check: true\n- [ ] AC2 · manual: open the report and read it\n'

test_verdict_outcomes() {
  outcome_case "outcomes: a bare 'pass' is refused for a move to done" refused "bare 'pass'" \
    $'AC1: pass — ok\nAC2: pass-test — ok'
  outcome_case "outcomes: pass-test needs evidence" refused "pass-test has no evidence" \
    $'AC1: pass-test\nAC2: pass-test — ok'
  outcome_case "outcomes: not-verified blocks done" refused "AC2: not-verified" \
    $'AC1: pass-test — ok\nAC2: not-verified — no time'
  outcome_case "outcomes: an exception without approved-by is refused" refused "approved-by" \
    $'AC1: pass-test — ok\nAC2: exception — vendor sandbox down'
  outcome_case "outcomes: an approved exception with a reason passes, and is counted" ok "1 pass-test, 1 exception" \
    $'AC1: pass-test — ok\nAC2: exception — vendor sandbox down — approved-by: marv'
  outcome_case "outcomes: the success line counts outcomes" ok "1 pass-test, 1 pass-human" \
    $'AC1: pass-test — exit 0\nAC2: pass-human — saw it in the console'
  outcome_case "outcomes: an unknown outcome is refused" refused "AC2: passed-ish" \
    $'AC1: pass-test — ok\nAC2: passed-ish — mostly'
  outcome_case "slug criteria: a manual slug step with no verdict line blocks done" refused "slug criterion s1/AC2 (manual step)" \
    $'AC1: pass-test — ok\nAC2: pass-test — ok' "" "$MANUAL_SLUG"
  outcome_case "slug criteria: pass-test cannot cover a manual step" refused "cannot pass-test" \
    $'AC1: pass-test — ok\nAC2: pass-test — ok\ns1/AC2: pass-test — ok' "" "$MANUAL_SLUG"
  outcome_case "slug criteria: a verdict line for the manual step lets it through" ok "pass-human" \
    $'AC1: pass-test — ok\nAC2: pass-test — ok\ns1/AC2: pass-human — read it, numbers match' "" "$MANUAL_SLUG"
  outcome_case "controlled: high-risk work needs a person, not an agent, on manual steps" refused "needs pass-human" \
    $'AC1: pass-test — ok\nAC2: pass-test — ok\ns1/AC2: pass-agent — read it' "" "${MANUAL_SLUG/status: done/status: done
risk: high}"

  # Galleys already done keep their bare-pass verdicts: lint does not reopen history.
  local d out
  d=$(mk_project)
  mk_green_galley "$d" "old"
  sed -i '' 's/^status: review$/status: done/' "$d/.codepress/product/galleys/old/galley.md" 2>/dev/null \
    || sed -i 's/^status: review$/status: done/' "$d/.codepress/product/galleys/old/galley.md"
  mk_review "$d" "old" $'AC1: pass — ok\nAC2: pass — ok\nverified-by: claude\nverified-on: 2026-01-01'
  out=$(cd "$d" && "$CODEPRESS" lint --base none 2>&1 || true)
  if echo "$out" | grep -q "bare 'pass'"; then fail "outcomes: a done galley's bare-pass verdict is not reopened by lint"; echo "$out" | head; else pass "outcomes: a done galley's bare-pass verdict is not reopened by lint"; fi
  rm -rf "$d"
}

# ── Run ───────────────────────────────────────────────────────────────────────

test_done_requires_independent_verdict
test_force_records_waiver
test_independence_by_risk
test_missing_builder_record_is_not_independence
test_risk_floors_not_weakened
test_verdict_outcomes

# ── Summary ──────────────────────────────────────────────────────────────────

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
