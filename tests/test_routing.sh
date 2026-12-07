#!/usr/bin/env bash
# CP02: engines and agent routing — engine precedence (and the resolve_engine fix), routing to
# the smallest sufficient set of agents, model overrides, and `codepress verify` dispatch.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

# A galley `g` with one slug per routing case.
rproject() {
  local d; d=$(mk_project)
  mk_galley "$d" g building
  printf '# Review: g\n\n## Verdict\n' > "$d/.codepress/product/galleys/g/review.md"
  mk_slug "$d" g s-mech closed $'tier: mechanical\nrisk: low'
  mk_slug "$d" g s-plan closed $'tier: plan\nneeds_review: true'
  mk_slug "$d" g s-high closed $'tier: build\nrisk: high\nneeds_review: true'
  mk_slug "$d" g s-prod closed $'domain: product\nrisk: low'
  mk_slug "$d" g s-sec closed $'tier: build\nrisk: low\nsecurity_sensitive: true'
  echo "$d"
}

agents_of() { # agents_of <dir> <slug> → "a,b"
  (cd "$1" && "$CODEPRESS" route g "$2" --json) | python3 -c '
import json,sys; print(",".join(a["agent"] for a in json.load(sys.stdin)["slugs"][0]["agents"]))'
}

test_routing_minimal_selection() {
  local d; d=$(rproject)
  eq "routing: a low-risk mechanical slug gets exactly one agent" "$(agents_of "$d" s-mech)" "implementation-engineer"
  eq "routing: plan tier → architect, plus test engineer when needs_review" "$(agents_of "$d" s-plan)" "solution-architect,test-engineer"
  eq "routing: high risk + needs_review stays within max-agents (2)" "$(agents_of "$d" s-high)" "implementation-engineer,security-reviewer"
  eq "routing: domain product → product analyst" "$(agents_of "$d" s-prod)" "product-analyst"
  eq "routing: security-sensitive adds the security reviewer" "$(agents_of "$d" s-sec)" "implementation-engineer,security-reviewer"
  printf '\nrouting:\n  max-agents: 1\n  tier:\n    mechanical: test-engineer\n' >> "$d/.codepress/system/codepress.md"
  eq "routing: max-agents 1 keeps only the primary" "$(agents_of "$d" s-high)" "implementation-engineer"
  eq "routing: the tier map is config" "$(agents_of "$d" s-mech)" "test-engineer"
  local n
  n=$(cd "$d" && "$CODEPRESS" route g --json | python3 -c 'import json,sys; print(max(len(s["agents"]) for s in json.load(sys.stdin)["slugs"]))')
  eq "routing: no slug ever exceeds max-agents" "$n" "1"
}

test_model_override_no_skill_change() {
  local d; d=$(rproject)
  cp_run "$d" adapter install claude-code
  printf -- '---\nid: s-mech\nstatus: closed\ngalley: g\ntier: mechanical\nrisk: low\nengine: claude\n---\n# Slug: s-mech\n' \
    > "$d/.codepress/product/galleys/g/slugs/s-mech.md"
  local before; before=$(cd "$d" && find .claude/agents .claude/skills -type f | sort | xargs shasum)
  local model
  model=$(cd "$d" && "$CODEPRESS" route g s-mech --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["slugs"][0]["agents"][0]["model"])')
  eq "models: no override → the engine's default (null)" "$model" "None"
  printf '\nmodels:\n  claude:\n    implementation-engineer: claude-sonnet-5-5\n' >> "$d/.codepress/system/codepress.md"
  model=$(cd "$d" && "$CODEPRESS" route g s-mech --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["slugs"][0]["agents"][0]["model"])')
  eq "models: override applies to that engine and agent" "$model" "claude-sonnet-5-5"
  cp_run "$d" route g s-mech
  has "models: route shows the model" "$OUT" "implementation-engineer (claude-sonnet-5-5)"
  eq "models: no agent or skill file changed" "$(cd "$d" && find .claude/agents .claude/skills -type f | sort | xargs shasum)" "$before"
  assert "models: the adapter ships six agents" test "$(ls "$d"/.claude/agents/*-*.md | wc -l | tr -d ' ')" -eq 6
  cp_run "$d" route handoff g s-high
  has "handoff: names the contract" "$OUT" "spec: .codepress/product/galleys/g/galley.md"
  has "handoff: lists agents with models" "$OUT" "- {agent: implementation-engineer, role: primary, model: default}"
}

# resolve_engine is a bash function; run it in isolation against a project.
bash_engine() { # bash_engine <dir> <action>
  (cd "$1" && bash -c 'eval "$(sed -n "/^resolve_config()/,/^}/p;/^get_engine()/,/^}/p;/^resolve_engine()/,/^}/p" "$0")"; DEFAULT_ENGINE=claude; resolve_engine "$1"' "$CODEPRESS" "$2")
}

test_engine_resolution() {
  local d; d=$(rproject)
  eq "engine: build stage reads its own line (off-by-one fixed)" "$(bash_engine "$d" build)" "opencode"
  eq "engine: the CLI and the resolver agree" "$(cd "$d" && "$CODEPRESS" route engine build)" "opencode"
  eq "engine: verifier stage" "$(cd "$d" && "$CODEPRESS" route engine verifier)" "claude"
  eq "engine: no overrides → slug build engine is the project's" "$(cd "$d" && "$CODEPRESS" route engine build --galley g --slug s-mech)" "opencode"
  # galley override
  python3 - "$d/.codepress/product/galleys/g/galley.md" <<'PY'
import sys; p=sys.argv[1]; s=open(p).read()
open(p,"w").write(s.replace("status: building\n", "status: building\nengines: {build: claude, verifier: codex}\n", 1))
PY
  eq "engine: galley engines.build overrides the project" "$(cd "$d" && "$CODEPRESS" route engine build --galley g --slug s-mech)" "claude"
  eq "engine: galley overrides other stages too" "$(cd "$d" && "$CODEPRESS" route engine verifier --galley g)" "codex"
  # slug override wins for the build stage only
  printf -- '---\nid: s-mech\nstatus: closed\ngalley: g\ntier: mechanical\nengine: gemini\n---\n# Slug: s-mech\n' \
    > "$d/.codepress/product/galleys/g/slugs/s-mech.md"
  eq "engine: slug engine wins for build" "$(cd "$d" && "$CODEPRESS" route engine build --galley g --slug s-mech)" "gemini"
  eq "engine: slug engine does not touch other stages" "$(cd "$d" && "$CODEPRESS" route engine verifier --galley g --slug s-mech)" "codex"
  has "engine: project engines.build is unchanged" "$(cat "$d/.codepress/system/codepress.md")" "build: opencode"
  # no engines block → the documented default
  printf 'codepress-version: %s\n' "$CP_VERSION" > "$d/.codepress/system/codepress.md"
  eq "engine: no engines block → default (bash)" "$(bash_engine "$d" build)" "claude"
  eq "engine: no engines block → default (resolver)" "$(cd "$d" && "$CODEPRESS" route engine build)" "claude"
}

test_verifier_dispatched() {
  local d; d=$(rproject)
  sed -i.bak 's/^  verifier: claude/  verifier: fakeverifier/' "$d/.codepress/system/codepress.md"
  mkdir -p "$d/.codepress/system/adapters/fake" "$d/bin"
  cat > "$d/bin/fake-verifier" <<'SH'
#!/usr/bin/env bash
{ echo "mode=$CODEPRESS_MODE galley=$CODEPRESS_GALLEY ticket=$CODEPRESS_VERIFY_TICKET"; cat; } > "$PWD/dispatched.txt"
SH
  chmod +x "$d/bin/fake-verifier"
  printf '{"name": "fake", "dispatch": {"engine": "fakeverifier", "command": ["%s"]}}\n' "$d/bin/fake-verifier" \
    > "$d/.codepress/system/adapters/fake/adapter.json"
  cp_run "$d" verify g
  has "verify: reads engines.verifier" "$OUT" "engine fakeverifier (project)"
  has "verify: prints the dispatch without --run" "$OUT" "dispatch: $d/bin/fake-verifier"
  assert "verify: nothing dispatched without --run" test ! -e "$d/dispatched.txt"
  cp_run "$d" verify g --run
  eq "verify: dispatch exits 0" "$RC" "0"
  assert "verify: the verifier engine ran" test -s "$d/dispatched.txt"
  local got; got=$(cat "$d/dispatched.txt")
  has "verify: runs in verify mode for the galley" "$got" "mode=verify galley=g ticket="
  has "verify: given the spec" "$got" "- .codepress/product/galleys/g/galley.md"
  has "verify: given review.md for the Verdict" "$got" "- .codepress/product/galleys/g/review.md"
  lacks "verify: not given slug files (builder commentary)" "$got" "/slugs/"
  lacks "verify: not given telemetry" "$got" "- .codepress/telemetry"
  lacks "verify: not given build history" "$(printf '%s' "$got" | grep '^- ' || true)" ".git"
  local ticket; ticket=$(sed -n 's/.*ticket=\([0-9a-f]*\).*/\1/p' "$d/dispatched.txt")
  has "verify: the ticket is recorded for the done gate" "$(cat "$d/.codepress/telemetry/verifications.jsonl")" "\"ticket\": \"$ticket\""
  has "verify: …with the verifier engine" "$(cat "$d/.codepress/telemetry/verifications.jsonl")" '"engine": "fakeverifier"'
  has "verify: the verdict template names the ticket" "$got" "verified-session: $ticket"
}

test_routing_minimal_selection
test_model_override_no_skill_change
test_engine_resolution
test_verifier_dispatched
summary
