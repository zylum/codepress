#!/usr/bin/env bash
# Signals: one-step capture, recurrence after a fix, the summary, lessons at galley creation,
# and the signals_triaged gate on verifying -> done.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

sig() { (cd "$1" && shift && "$CODEPRESS" signal "$@" 2>&1); }

# ── capture ──
d=$(mk_project)
OUT=$(sig "$d" "Dates were parsed in local time" --class timezone --galley g1)
has "capture writes a structured record" "$OUT" "Signal sig-"
f=$(ls "$d"/.codepress/knowledge/signals/*.md | head -1)
rec=$(cat "$f")
has "…marked as a signal record" "$rec" "record: signal"
has "…with the galley given" "$rec" "galley: g1"
has "…its class" "$rec" "failure_class: timezone"
has "…and no action decided yet" "$rec" "action: undecided"
has "…and asks for a decision" "$OUT" "Decide its action"
lint_run "$d" --base none
lacks "the captured record passes the signal schema" "$OUT" "N001"

OUT=$(cd "$d" && CODEPRESS_GALLEY=g7 CODEPRESS_SLUG=s2 "$CODEPRESS" signal "Context comes from the environment" 2>&1)
rec=$(cat "$(grep -l 'Context comes from' "$d"/.codepress/knowledge/signals/*.md)")
has "the galley and slug come from the work context when not given" "$rec" "galley: g7"
has "…slug too" "$rec" "slug: s2"
has "an unclassified signal is nudged to name a class" "$OUT" "Give it a --class"

OUT=$(sig "$d" "" || true)
has "capture with no text is refused" "$OUT" "Say what happened"

# ── recurrence: a fix that did not hold ──
python3 - "$f" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
if "resolved_by" not in s:
    s = s.replace("status: open\n", "status: resolved\nresolved_by: tz-test\n").replace("action: undecided", "action: new-gate")
open(p, "w").write(s)
PY
OUT=$(sig "$d" "Timezone bug again in the export" --class timezone --galley g2)
has "capture warns when a resolved class recurs" "$OUT" "that fix did not hold"
has "…naming what resolved it" "$OUT" "resolved by tz-test"
lint_run "$d" --base none
has "lint reports the recurrence (N005)" "$OUT" "N005"

# ── summary ──
OUT=$(sig "$d")
has "summary counts records" "$OUT" "Signals: 3 recorded"
has "summary says how many fixes held" "$OUT" "0 of 1 resolved signals have not recurred"
has "summary lists what needs a decision" "$OUT" "Needs a decision"
has "summary lists recurrences" "$OUT" "Recurred after a fix"
OUT=$(sig "$d" --galley g2)
has "summary narrows to one galley" "$OUT" "Signals for g2: 1 recorded"

# ── lessons at galley creation ──
OUT=$(cd "$d" && "$CODEPRESS" galley new fresh 2>&1)
has "a new galley is shown earlier lessons" "$OUT" "Lessons from earlier work"
has "…including a fix that did not hold" "$OUT" "recurred after a fix: Timezone bug again"
e=$(mk_project)
OUT=$(cd "$e" && "$CODEPRESS" galley new fresh 2>&1)
lacks "…and nothing when there are no lessons" "$OUT" "Lessons from earlier work"

# ── gate: a galley cannot close over an undecided signal ──
d=$(mk_project)
mk_complete_galley "$d" g verifying
sig "$d" "Flaky upload test" --class flaky-test --galley g >/dev/null
RC=0; OUT=$(cd "$d" && "$CODEPRESS" galley move g done 2>&1) || RC=$?
if [[ "$RC" -ne 0 ]] && printf '%s' "$OUT" | grep -q "signals_triaged"; then
  pass "verifying -> done refused while a signal is undecided"
else
  fail "verifying -> done refused while a signal is undecided"; echo "      rc=$RC $OUT" | head -8
fi
f=$(ls "$d"/.codepress/knowledge/signals/*.md)
python3 - "$f" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
open(p, "w").write(s.replace("action: undecided", "action: accepted-risk\nrisk_note: rare, retried in CI"))
PY
RC=0; OUT=$(cd "$d" && "$CODEPRESS" galley move g done 2>&1) || RC=$?
eq "…and allowed once it has an action" "$RC" "0"

summary
