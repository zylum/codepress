#!/usr/bin/env bash
# CP06: review findings, cross-galley analysis, and the governed Learning / Optimisation loops
# (Recommend → Approve → Adopt → Evaluate). Nothing unapproved changes configuration.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
export CODEPRESS_TODAY=2026-11-27

# add_findings <dir> <galley> <yaml list body>
add_findings() {
  printf '\n## Findings\n```yaml\n%s\n```\n' "$3" >> "$1/.codepress/product/galleys/$2/review.md"
}

finding() { # finding <id> <category> <class> [source] [severity]
  printf -- '- id: %s\n  source: %s\n  reviewer: test-engineer\n  severity: %s\n  category: %s\n  class: %s\n  description: seen in review\n  evidence: tests/x.sh::t\n  corrected: true\n' \
    "$1" "${4:-agent}" "${5:-medium}" "$2" "$3"
}

# Three done galleys: dedupe-missing rework in a and b; token-bloat cost in a, plus a cost signal from c.
fproject() {
  local d; d=$(mk_project)
  local g
  for g in a b c; do mk_complete_galley "$d" "$g" done; done
  add_findings "$d" a "$(finding F1 rework dedupe-missing; finding F2 cost token-bloat)"
  add_findings "$d" b "$(finding F1 rework dedupe-missing human high)"
  add_findings "$d" c "$(finding F1 quality flaky-test test low)"
  cat > "$d/.codepress/knowledge/signals/2026-11-20-token-bloat.md" <<'MD'
---
record: signal
id: sig-2026-11-20-a
created: 2026-11-20
galley: c
category: cost
failure_class: token-bloat
caught_by: review
should_have_been_caught_by: none
action: pattern
status: open
---

# Signal: context re-read every turn.
MD
  mk_git "$d"
  echo "$d"
}

tree_hash() { (cd "$1" && find . -path ./.git -prune -o -type f -print | sort | xargs shasum | shasum); }

pfm() { # pfm <dir> <id> <python expr over fm>
  python3 -B - "$1/.codepress/knowledge/patterns/$2.md" "$3" "$REPO_ROOT/.codepress/system/lib" <<'PY'
import sys; sys.path.insert(0, sys.argv[3]); import miniyaml
fm, _ = miniyaml.frontmatter(open(sys.argv[1]).read()); print(eval(sys.argv[2]))
PY
}

test_finding_has_category_severity_source() {
  local d; d=$(fproject)
  lint_run "$d"
  eq "findings: valid findings lint clean" "$(printf '%s' "$OUT" | grep -cE 'Q00[12]' || true)" "0"
  eq "findings: …and lint passes" "$RC" "0"
  mk_complete_galley "$d" plain done
  lint_run "$d"
  eq "findings: a review without ## Findings still lints clean" "$RC" "0"
  add_findings "$d" plain "$(printf -- '- id: F1\n  source: robot\n  severity: medium\n  description: x\n- id: F2\n  source: test\n  severity: low\n  category: rework\n  description: y\n  rework_cost: 0\n- id: F2\n  source: human\n  severity: low\n  category: quality\n  description: z')"
  lint_run "$d"
  has "findings: missing category is an error" "$OUT" "finding F1: missing required field 'category'"
  has "findings: source must be human, agent or test" "$OUT" "'source' must be one of human|agent|test"
  has "findings: rework_cost 0 is refused (null until costs exist)" "$OUT" "rework_cost is 0"
  has "findings: duplicate ids are an error" "$OUT" "Q002"
  eq "findings: lint fails" "$RC" "1"
  cp_run "$d" pattern findings --json
  has "findings: listed with their galley" "$OUT" '"galley": "a"'
}

test_recommendation_from_evidence() {
  local d; d=$(fproject)
  cp_run "$d" pattern analyse
  has "analyse: a recurring rework finding becomes a candidate" "$OUT" "proposed  cand-rework-dedupe-missing  (2 galleys)"
  has "analyse: recurring cost becomes a recommendation" "$OUT" "proposed  cand-cost-token-bloat  (2 galleys)"
  lacks "analyse: a one-off finding does not" "$OUT" "flaky-test"
  eq "candidate: status proposed, Learning loop" "$(pfm "$d" cand-rework-dedupe-missing "(fm['status'], fm['kind'], fm['target'])")" "('proposed', 'pattern', 'knowledge')"
  eq "recommendation: Optimisation loop, targets the model" "$(pfm "$d" cand-cost-token-bloat "(fm['status'], fm['kind'], fm['target'])")" "('proposed', 'optimisation', 'model')"
  eq "provenance: links every source finding" "$(pfm "$d" cand-rework-dedupe-missing "fm['provenance']")" \
     "['finding .codepress/product/galleys/a/review.md/F1', 'finding .codepress/product/galleys/b/review.md/F1']"
  has "provenance: links the source signal" "$(pfm "$d" cand-cost-token-bloat "fm['provenance']")" "signal sig-2026-11-20-a (knowledge/signals/2026-11-20-token-bloat.md)"
  lint_run "$d"
  eq "analyse: candidates lint clean" "$RC" "0"
  local h; h=$(tree_hash "$d")
  cp_run "$d" pattern analyse
  eq "analyse: idempotent" "$(tree_hash "$d")" "$h"
}

# set_change <dir> <id> <change_path> <content> — what a person or agent does before approval
set_change() {
  python3 -B - "$1/.codepress/knowledge/patterns/$2.md" "$3" "$4" <<'PY'
import sys, re
p, path, content = sys.argv[1:4]
s = open(p).read()
s = re.sub(r"(?m)^change_path:.*$", "change_path: " + path, s, count=1)
s = re.sub(r"(?s)## Change\n.*", "## Change\n```markdown\n" + content + "\n```\n", s)
open(p, "w").write(s)
PY
}

test_unapproved_cannot_change_configuration() {
  local d; d=$(fproject)
  cp_run "$d" adapter install claude-code
  printf '\nrouting:\n  max-agents: 2\nmodels:\n  claude:\n    implementation-engineer: m1\n' >> "$d/.codepress/system/codepress.md"
  cp_run "$d" pattern analyse
  set_change "$d" cand-cost-token-bloat .claude/agents/implementation-engineer.md "replaced instructions"
  set_change "$d" cand-rework-dedupe-missing .claude/rules/dedupe.md "always dedupe by message id"
  (cd "$d" && git add -A && git commit -q -m candidates)
  local h; h=$(tree_hash "$d")
  cp_run "$d" pattern adopt cand-cost-token-bloat
  eq "unapproved: adopting a proposed recommendation is refused" "$RC" "1"
  has "unapproved: …and says nothing changed" "$OUT" "Nothing was changed"
  cp_run "$d" pattern adopt cand-rework-dedupe-missing
  eq "unapproved: promoting a proposed pattern into a rule is refused" "$RC" "1"
  eq "unapproved: refused adoption changed no file at all" "$(tree_hash "$d")" "$h"
  cp_run "$d" pattern reject cand-rework-dedupe-missing --by Reviewer --reason "not general"
  local h2; h2=$(tree_hash "$d")
  cp_run "$d" pattern adopt cand-rework-dedupe-missing
  eq "unapproved: a rejected pattern cannot be adopted" "$RC" "1"
  eq "unapproved: reject changed only its own file" \
     "$(cd "$d" && git status --porcelain | tr -d ' ')" "M.codepress/knowledge/patterns/cand-rework-dedupe-missing.md"
  # a hand edit to `approved` (no approval record) is caught by lint and still cannot adopt
  sed -i.bak 's/^status: proposed/status: approved/' "$d/.codepress/knowledge/patterns/cand-cost-token-bloat.md"
  rm "$d/.codepress/knowledge/patterns/cand-cost-token-bloat.md.bak"
  lint_run "$d"
  has "unapproved: lint flags approved without an approval record" "$OUT" "K001"
  cp_run "$d" pattern adopt cand-cost-token-bloat
  eq "unapproved: hand-set approved status still cannot adopt" "$RC" "1"
  (cd "$d" && git checkout -q -- .codepress/knowledge/patterns/cand-cost-token-bloat.md)
  eq "unapproved: agents, rules, skills, routing, models and knowledge untouched" "$(tree_hash "$d")" "$h2"
  assert "unapproved: no rule file was generated" test ! -e "$d/.claude/rules/dedupe.md"
  has "unapproved: agent instructions unchanged" "$(cat "$d/.claude/agents/implementation-engineer.md")" "You implement one slug."
}

test_adoption_versioned_with_baseline() {
  local d; d=$(fproject)
  cp_run "$d" adapter install claude-code
  cp_run "$d" pattern analyse
  set_change "$d" cand-rework-dedupe-missing .claude/rules/codepress-artefacts.md "# rule v2"
  cp_run "$d" pattern approve cand-rework-dedupe-missing
  eq "approve: needs --by" "$RC" "1"
  cp_run "$d" pattern approve cand-rework-dedupe-missing --by "Sam Reviewer"
  eq "approve: records the approver" "$(pfm "$d" cand-rework-dedupe-missing "(fm['status'], fm['approved_by'], str(fm['approved_on']))")" "('approved', 'Sam Reviewer', '2026-11-27')"
  has "approve: signs the change" "$(pfm "$d" cand-rework-dedupe-missing "len(fm['change_sha256'])")" "64"
  # tampering after approval is refused
  local f="$d/.codepress/knowledge/patterns/cand-rework-dedupe-missing.md"
  cp "$f" "$f.orig"
  sed -i.bak 's/^# rule v2$/# rule v2 — edited after approval/' "$f"
  cp_run "$d" pattern adopt cand-rework-dedupe-missing
  eq "adopt: a change edited after approval is refused" "$RC" "1"
  has "adopt: …saying why" "$OUT" "differs from what was approved"
  mv "$f.orig" "$f"; rm -f "$f.bak"
  local before; before=$(cat "$d/.claude/rules/codepress-artefacts.md")
  cp_run "$d" pattern adopt cand-rework-dedupe-missing
  eq "adopt: exits 0" "$RC" "0"
  eq "adopt: the change is applied" "$(cat "$d/.claude/rules/codepress-artefacts.md")" "# rule v2"
  local prev; prev=$(pfm "$d" cand-rework-dedupe-missing "fm['previous_version']")
  eq "adopt: the previous version is kept" "$(cat "$d/$prev")" "$before"
  eq "adopt: new version number" "$(pfm "$d" cand-rework-dedupe-missing "(fm['status'], fm['version'])")" "('adopted', 2)"
  eq "adopt: baseline recorded on the v1 definitions" \
     "$(pfm "$d" cand-rework-dedupe-missing "(fm['baseline']['definition'], fm['baseline']['galleys'], fm['baseline']['recurrence_rate'], fm['baseline_galleys'])")" \
     "('v1', 3, 0.667, ['a', 'b', 'c'])"
  has "adopt: missing telemetry is explicit, not 0" "$(pfm "$d" cand-rework-dedupe-missing "(fm['baseline']['tokens_per_slug'], fm['data_quality'])")" "(None, ['tokens_per_slug unavailable"
  eq "adopt: provenance retained" "$(pfm "$d" cand-rework-dedupe-missing "len(fm['provenance'])")" "2"
  lint_run "$d"
  eq "adopt: the adopted file lints clean" "$RC" "0"
}

test_evaluation_before_after() {
  local d; d=$(fproject)
  cp_run "$d" pattern analyse
  cp_run "$d" pattern approve cand-rework-dedupe-missing --by "Sam Reviewer"
  cp_run "$d" pattern adopt cand-rework-dedupe-missing
  cp_run "$d" pattern evaluate cand-rework-dedupe-missing
  has "evaluate: nothing to compare before a later galley finishes" "$OUT" "nothing to compare yet"
  eq "evaluate: …status stays adopted" "$(pfm "$d" cand-rework-dedupe-missing "fm['status']")" "adopted"
  mk_complete_galley "$d" e done
  mk_complete_galley "$d" f done
  add_findings "$d" e "$(finding F1 quality other)"
  cp_run "$d" pattern evaluate cand-rework-dedupe-missing
  eq "evaluate: exits 0" "$RC" "0"
  eq "evaluate: compares on the same definitions" \
     "$(pfm "$d" cand-rework-dedupe-missing "(fm['status'], fm['baseline']['definition'], fm['after']['definition'], fm['baseline']['recurrence_rate'], fm['after']['recurrence_rate'], fm['after']['galleys'])")" \
     "('evaluated', 'v1', 'v1', 0.667, 0.0, 2)"
  eq "evaluate: result" "$(pfm "$d" cand-rework-dedupe-missing "fm['result']")" "improved"
  has "evaluate: data quality carried" "$(pfm "$d" cand-rework-dedupe-missing "fm['data_quality']")" "after: tokens_per_slug unavailable"
  cp_run "$d" pattern evaluate cand-rework-dedupe-missing
  eq "evaluate: only once" "$RC" "1"
}

test_pre_adoption_signal_not_a_recurrence() {
  # the signal a lesson was learned from must not count against it once its galley finishes
  local d; d=$(fproject)
  cp_run "$d" pattern analyse
  cp_run "$d" pattern approve cand-cost-token-bloat --by "Sam Reviewer"
  mk_complete_galley "$d" g building
  cat > "$d/.codepress/knowledge/signals/2026-11-26-token-bloat.md" <<'MD'
---
record: signal
id: sig-2026-11-26-a
created: 2026-11-26
galley: g
category: cost
failure_class: token-bloat
caught_by: review
should_have_been_caught_by: none
action: pattern
status: open
---

# Signal: context re-read again.
MD
  cp_run "$d" pattern adopt cand-cost-token-bloat
  eq "window: adopt exits 0" "$RC" "0"
  cp_run "$d" galley move g verifying
  cp_run "$d" galley move g done
  local st; st=$(cd "$d" && python3 - <<'PY'
import re;print(re.search(r"^status: *(\S+)", open(".codepress/product/galleys/g/galley.md").read(), re.M).group(1))
PY
)
  if [ "$st" != "done" ]; then sed -i.bak 's/^status: .*/status: done/' "$d/.codepress/product/galleys/g/galley.md"; fi
  cp_run "$d" pattern evaluate cand-cost-token-bloat
  eq "window: evaluate exits 0" "$RC" "0"
  eq "window: the pre-adoption signal is not counted as a recurrence" \
     "$(pfm "$d" cand-cost-token-bloat "(fm['after']['recurrence_rate'], fm['result'])")" "(0.0, 'improved')"
  has "window: …and the exclusion is named" "$(pfm "$d" cand-cost-token-bloat "fm['data_quality']")" "created before adoption"
}

test_finding_has_category_severity_source
test_recommendation_from_evidence
test_unapproved_cannot_change_configuration
test_adoption_versioned_with_baseline
test_evaluation_before_after
test_pre_adoption_signal_not_a_recurrence
summary
