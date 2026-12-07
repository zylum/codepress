#!/usr/bin/env bash
# CP01: the Claude Code adapter — opt-in install, upgrade that keeps local edits,
# skills that route to core, no author-specific paths, and core behaviour unchanged.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

ADAPTER_SRC="$REPO_ROOT/.codepress/system/adapters/claude-code"
HOOK_EVENTS="SessionStart UserPromptSubmit PreToolUse PostToolUse Stop PreCompact SessionEnd"

# A project made by `codepress init`, in git.
init_project() {
  local d
  d=$(mktemp -d); CLEANUP+=("$d")
  (cd "$d" && git init -q && git config user.email t@e.com && git config user.name Tester)
  cp_run "$d" init
  echo "$d"
}

json_get() { # json_get <file> <python expression over d>
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$1" "$2"
}

test_install_fresh() {
  local d; d=$(init_project)
  cp_run "$d" adapter install claude-code
  eq "install: exits 0" "$RC" "0"
  local x
  for x in skills/build/SKILL.md skills/shape/SKILL.md skills/split/SKILL.md skills/verify/SKILL.md \
           skills/learn/SKILL.md skills/signal/SKILL.md skills/status/SKILL.md \
           agents/README.md rules/codepress-artefacts.md commands/build.md settings.json; do
    assert "install: .claude/$x present" test -f "$d/.claude/$x"
  done
  local ev script
  for ev in $HOOK_EVENTS; do
    script=$(json_get "$d/.claude/settings.json" "d['hooks']['$ev'][0]['hooks'][0]['command']")
    has "install: hook $ev registered under CLAUDE_PROJECT_DIR" "$script" '"${CLAUDE_PROJECT_DIR}"/.claude/hooks/codepress/'
    script="$d/.claude/hooks/codepress/${script##*/}"
    assert "install: $ev script is executable" test -x "$script"
    if [[ "$ev" == "PreToolUse" ]]; then
      # CP03: the guard fails closed — without the CLI it blocks; with it, an empty call has no opinion
      assert "install: $ev hook exits 0 on empty input" bash -c "echo '{}' | CLAUDE_PROJECT_DIR='$d' CODEPRESS_BIN='$CODEPRESS' '$script'"
      assert "install: $ev hook blocks (exit 2) when the CLI is missing" bash -c "echo '{}' | CLAUDE_PROJECT_DIR='$d' CODEPRESS_BIN= PATH=/usr/bin:/bin '$script'; test \$? -eq 2"
    else
      assert "install: $ev hook exits 0 on empty input" bash -c "echo '{}' | CLAUDE_PROJECT_DIR='$d' '$script'"
    fi
  done
  has "install: permissions deny secrets" "$(cat "$d/.claude/settings.json")" '"Read(./.env)"'
  has "install: status line configured" "$(json_get "$d/.claude/settings.json" "d['statusLine']['command']")" "statusline.sh"
  has "install: CLAUDE.md points at the operating manual" "$(cat "$d/CLAUDE.md")" "@.codepress/system/AGENTS.md"
  assert "install: rule is path-scoped to .codepress" grep -q '".codepress/\*\*"' "$d/.claude/rules/codepress-artefacts.md"
  assert "install: record written" test -f "$d/.claude/codepress-adapter.json"
  cp_run "$d" adapter status claude-code
  has "status: reports installed with nothing to attend to" "$OUT" "0 need attention"

  # the status line names the active galley and slug
  cp_run "$d" galley new walk
  sed -i.bak 's/^status: proposed/status: building/' "$d/.codepress/product/galleys/walk/galley.md"
  mkdir -p "$d/.codepress/product/galleys/walk/slugs"
  printf -- '---\nid: s1\nstatus: open\n---\n# Slug: s1\n' > "$d/.codepress/product/galleys/walk/slugs/01-s1.md"
  cp_run "$d" statusline
  eq "statusline: galley and next slug" "$OUT" "CodePress · walk [building] · s1 [open]"
  OUT=$(cd "$d" && echo '{"model":{"display_name":"M"},"context_window":{"used_percentage":12},"workspace":{"project_dir":"'"$d"'"}}' \
        | CODEPRESS_BIN="$CODEPRESS" "$d/.claude/hooks/codepress/statusline.sh")
  eq "statusline hook: adds model and context" "$OUT" "CodePress · walk [building] · s1 [open] · M · ctx 12%"
}

test_engine_defaults_unchanged() {
  local d; d=$(init_project)
  assert "init alone creates no .claude/ (tool integration is opt-in)" test ! -e "$d/.claude"
  cp_run "$d" galley new walk
  (cd "$d" && git add -A && git commit -q -m base)
  local cfg_before status_before lint_before check_before run_before list_before
  cfg_before=$(shasum "$d/.codepress/system/codepress.md")
  cp_run "$d" status;           status_before="$RC|$OUT"
  cp_run "$d" lint;             lint_before="$RC|$OUT"
  cp_run "$d" check walk;       check_before="$RC|$OUT"
  run_before=$(cd "$d" && "$CODEPRESS" run </dev/null 2>&1 || true)
  cp_run "$d" galley list;      list_before="$RC|$OUT"

  cp_run "$d" adapter install claude-code
  eq "defaults: install exits 0" "$RC" "0"
  eq "defaults: codepress.md (engines) untouched by install" "$(shasum "$d/.codepress/system/codepress.md")" "$cfg_before"
  cp_run "$d" adapter upgrade claude-code
  eq "defaults: codepress.md untouched by upgrade" "$(shasum "$d/.codepress/system/codepress.md")" "$cfg_before"
  has "defaults: engines.build still opencode" "$(cat "$d/.codepress/system/codepress.md")" "build: opencode"

  cp_run "$d" status;      eq "defaults: status output unchanged" "$RC|$OUT" "$status_before"
  cp_run "$d" lint;        eq "defaults: lint output unchanged" "$RC|$OUT" "$lint_before"
  cp_run "$d" check walk;  eq "defaults: check output unchanged" "$RC|$OUT" "$check_before"
  eq "defaults: run output unchanged" "$(cd "$d" && "$CODEPRESS" run </dev/null 2>&1 || true)" "$run_before"
  cp_run "$d" galley list; eq "defaults: galley list unchanged" "$RC|$OUT" "$list_before"
}

test_upgrade_preserves_local() {
  local d; d=$(init_project)
  printf '# my own instructions\n' > "$d/CLAUDE.md"
  mkdir -p "$d/.claude"
  printf '{\n  "permissions": {"allow": ["Bash(make test)"]},\n  "statusLine": {"type": "command", "command": "mine.sh"}\n}\n' > "$d/.claude/settings.json"
  cp_run "$d" adapter install claude-code
  eq "pre-existing: CLAUDE.md not overwritten" "$(cat "$d/CLAUDE.md")" "# my own instructions"
  has "pre-existing: reported as kept" "$OUT" "kept      CLAUDE.md"
  eq "pre-existing: project status line kept" "$(json_get "$d/.claude/settings.json" "d['statusLine']['command']")" "mine.sh"
  has "pre-existing: project permission kept" "$(cat "$d/.claude/settings.json")" '"Bash(make test)"'

  # a local edit, then a new adapter version: one changed file, one new file, one new permission
  echo "local note" >> "$d/.claude/skills/build/SKILL.md"
  local src="$d/.codepress/system/adapters/claude-code"
  echo "Upstream change." >> "$src/skills/shape/SKILL.md"
  mkdir -p "$src/skills/extra" && printf -- '---\nname: extra\ndescription: x\n---\nRun `codepress status`.\n' > "$src/skills/extra/SKILL.md"
  python3 - "$src/settings.json" <<'PYEOF'
import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["permissions"]["allow"].append("Bash(codepress version)"); json.dump(d,open(p,"w"),indent=2)
PYEOF
  cp_run "$d" adapter upgrade claude-code
  eq "upgrade: exits 0" "$RC" "0"
  has "upgrade: local edit kept" "$(cat "$d/.claude/skills/build/SKILL.md")" "local note"
  has "upgrade: …and reported" "$OUT" "kept      .claude/skills/build/SKILL.md  (local edit kept)"
  has "upgrade: unedited file updated" "$(cat "$d/.claude/skills/shape/SKILL.md")" "Upstream change."
  has "upgrade: …and reported" "$OUT" "updated   .claude/skills/shape/SKILL.md"
  assert "upgrade: new file added" test -f "$d/.claude/skills/extra/SKILL.md"
  has "upgrade: new permission merged" "$(cat "$d/.claude/settings.json")" '"Bash(codepress version)"'
  has "upgrade: project permission still kept" "$(cat "$d/.claude/settings.json")" '"Bash(make test)"'
  eq "upgrade: hooks not duplicated" "$(json_get "$d/.claude/settings.json" "len(d['hooks']['PreToolUse'])")" "1"
  eq "upgrade: CLAUDE.md still the project's" "$(cat "$d/CLAUDE.md")" "# my own instructions"
  cp_run "$d" adapter upgrade claude-code --dry-run
  lacks "upgrade: idempotent — nothing more to update" "$OUT" "updated"
}

test_skills_reference_core() {
  local f ref n
  for f in "$ADAPTER_SRC"/skills/*/SKILL.md "$ADAPTER_SRC"/commands/*.md; do
    n="${f#$ADAPTER_SRC/}"
    ref=$(grep -o '\.codepress/system/skills/[a-z-]*\.md' "$f" | head -1 || true)
    if [[ -n "$ref" ]]; then
      assert "skills: $n routes to an existing core procedure ($ref)" test -f "$REPO_ROOT/$ref"
    else
      assert "skills: $n routes to a codepress command" grep -q '`codepress ' "$f"
    fi
    assert "skills: $n is a router, not a restatement (≤ 20 lines)" test "$(wc -l < "$f")" -le 20
  done
  for f in "$ADAPTER_SRC"/skills/*/SKILL.md; do
    assert "skills: ${f#$ADAPTER_SRC/} has a description" grep -q '^description: .' "$f"
  done
}

test_no_author_paths() {
  local hits
  # machine paths, plus the name of whoever runs the tests (no names are written into this file)
  hits=$( { grep -rnE '/Users/|/home/|[A-Z]:\\' "$ADAPTER_SRC"; grep -rniwF -e "$(id -un)" -e "$(git config user.name 2>/dev/null || id -un)" "$ADAPTER_SRC"; } || true)
  eq "no author-specific paths, names or machine-local dependencies in the adapter" "$hits" ""
  hits=$(python3 - "$ADAPTER_SRC/settings.json" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1]))
cmds = [h["command"] for ev in d["hooks"].values() for e in ev for h in e["hooks"]] + [d["statusLine"]["command"]]
print("\n".join(c for c in cmds if not c.startswith('"${CLAUDE_PROJECT_DIR}"/')))
PYEOF
)
  eq "every hook and status-line command is project-relative" "$hits" ""
}

test_install_fresh
test_engine_defaults_unchanged
test_upgrade_preserves_local
test_skills_reference_core
test_no_author_paths
summary
