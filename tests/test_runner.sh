#!/usr/bin/env bash
# run_tests.sh must not report "0 failed" for a suite that died part-way (found in the CP09 AC5 demo).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

# run_with <suite body> — a one-suite tree under the real runner; sets OUT and RC
run_with() {
  local d; d=$(mktemp -d)
  cp "$(dirname "${BASH_SOURCE[0]}")/run_tests.sh" "$d/"
  printf '%s\n' "$1" > "$d/test_x.sh"
  RC=0; OUT=$(bash "$d/run_tests.sh" 2>&1) || RC=$?
  rm -rf "$d"
}

test_aborted_suite_is_reported() {
  run_with 'echo "PASS  a"; exit 3'
  eq "aborted: the runner exits 1" "$RC" "1"
  has "aborted: the total says so" "$OUT" "TOTAL: 1 passed, 0 failed, 1 suite(s) ABORTED"
  has "aborted: the suite is named" "$OUT" "FAILED SUITES: test_x(aborted,exit=3)"
  run_with 'echo "FAIL  a"; exit 1'
  eq "failed: the runner exits 1" "$RC" "1"
  eq "failed: an ordinary failure is not called an abort" "$(printf '%s' "$OUT" | grep -c ABORTED || true)" "0"
  run_with 'echo "PASS  a"'
  eq "green: the runner exits 0" "$RC" "0"
}

test_aborted_suite_is_reported
summary
