#!/usr/bin/env bash
# `codepress inbox`: what needs a human, as cards; and the status-line count.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

test_inbox() {
  local d out; d=$(mk_project)
  out=$(cd "$d" && "$CODEPRESS" inbox)
  has "inbox: empty project says nothing needs you" "$out" "nothing needs you"
  mk_galley "$d" g1 shaped '' '- [ ] AC1 · check: true'
  out=$(cd "$d" && "$CODEPRESS" inbox)
  has "inbox: shaped galley is an approval card" "$out" "APPROVE · g1"
  has "inbox: card carries the exact command" "$out" "codepress galley approve g1"
  has "inbox: card carries the acceptance criteria" "$out" "AC1"
  eq "inbox: count is 1" "$(cd "$d" && "$CODEPRESS" inbox --count)" "1"
  has "inbox: status line shows the count" "$(cd "$d" && "$CODEPRESS" statusline)" "1 needs you"
  (cd "$d" && "$CODEPRESS" galley approve g1 --by tester >/dev/null)
  lacks "inbox: approved galley is no longer an approval" "$(cd "$d" && "$CODEPRESS" inbox)" "APPROVE"
  has "inbox: --json is valid" "$(cd "$d" && "$CODEPRESS" inbox --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["count"])')" "0"
}

test_inbox
summary
