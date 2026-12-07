#!/usr/bin/env bash
# safe-push: the pre-push leak check reads every outgoing commit, and treats a remote it cannot classify as public.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"
LEAK="$REPO_ROOT/.codepress/system/lib/leakcheck.py"
FAKE="sk-ant-api03-$(printf 'Z%.0s' {1..40})"   # secret-shaped, built at run time so this file holds none

# A fake `git` that answers the credential-free visibility probe; everything else goes to the real git.
REAL_GIT=$(command -v git)
mk_fakegit() { # mk_fakegit <dir> <public|private|unknown>
  mkdir -p "$1"
  cat > "$1/git" <<EOF
#!/usr/bin/env bash
for a in "\$@"; do
  if [[ "\$a" == https://* ]]; then
    case "$2" in
      public) echo "0000000000000000000000000000000000000000 HEAD"; exit 0 ;;
      private) echo "fatal: could not read Username for 'https://example.com': terminal prompts disabled" >&2; exit 128 ;;
      *) echo "fatal: unable to access: Could not resolve host" >&2; exit 128 ;;
    esac
  fi
done
exec "$REAL_GIT" "\$@"
EOF
  chmod +x "$1/git"
}

mk_repo() { # a repo with private settings; prints its dir
  local d; d=$(mktemp -d); CLEANUP+=("$d")
  git -C "$d" init -q -b main
  git -C "$d" config user.name Dev; git -C "$d" config user.email dev@example.org
  mkdir -p "$d/priv"
  printf 'dev@example.org\n' > "$d/priv/allowed-emails.txt"
  printf '# private terms\nacmecorp\n' > "$d/priv/private-terms.txt"
  echo base > "$d/a.txt"; git -C "$d" add a.txt; git -C "$d" commit -qm base
  echo "$d"
}

run_leak() { # run_leak <repo> <visibility> <args...> — sets OUT, RC
  local d="$1" v="$2"; shift 2
  mk_fakegit "$d/bin" "$v"
  RC=0; OUT=$(cd "$d" && PATH="$d/bin:$PATH" CODEPRESS_PRIVATE_DIR="$d/priv" python3 -B "$LEAK" "$@" 2>&1) || RC=$?
}

test_blocks_leaks_in_history() {
  local d; d=$(mk_repo)
  local base; base=$(git -C "$d" rev-parse HEAD)
  echo "key=$FAKE" > "$d/b.txt"; git -C "$d" add b.txt; git -C "$d" commit -qm "add config"
  git -C "$d" rm -q b.txt; git -C "$d" commit -qm "remove it again"
  run_leak "$d" public --remote https://example.com/o/r "$base..HEAD"
  eq "secret added then removed: refused" "$RC" "1"
  has "secret: named by kind and file" "$OUT" "API key in b.txt"
  lacks "secret: never printed" "$OUT" "ZZZZZZZZ"
  run_leak "$d" private --remote https://example.com/o/r "$base..HEAD"
  eq "secret: refused even on a private remote" "$RC" "1"

  d=$(mk_repo); base=$(git -C "$d" rev-parse HEAD)
  git -C "$d" -c user.email=me@personal.example commit -q --allow-empty -m "wip"
  echo "see the AcmeCorp runbook" > "$d/notes.md"; git -C "$d" add notes.md; git -C "$d" commit -qm notes
  git -C "$d" mv notes.md acmecorp-notes.md; git -C "$d" commit -qm rename
  git -C "$d" rm -q acmecorp-notes.md; git -C "$d" commit -qm "clean up for AcmeCorp"
  run_leak "$d" public --remote https://example.com/o/r "$base..HEAD"
  eq "email and term in history: refused on a public remote" "$RC" "1"
  has "unapproved email: found" "$OUT" "unapproved author email in commit metadata"
  has "private term: found in a line" "$OUT" "private term 1 in notes.md"
  has "private term: found in a file name, which is not printed" "$OUT" "private term 1 in a file name"
  has "private term: found in a commit message" "$OUT" "private term 1 in the commit message"
  lacks "the term is never printed" "$(printf '%s' "$OUT" | tr 'A-Z' 'a-z')" "acmecorp"
  lacks "the email is never printed" "$OUT" "me@personal.example"

  local id; id=$(printf '%s\n' "$OUT" | sed -n 's/.*unapproved author email.*\[\([0-9a-f]*\)\]/\1/p' | head -1)
  echo "$id" >> "$d/priv/allowed-findings.txt"
  run_leak "$d" public --remote https://example.com/o/r "$base..HEAD"
  lacks "a finding a human approved by id is not reported again" "$OUT" "unapproved author email"
  eq "…but the others still refuse the push" "$RC" "1"
}

test_visibility_policy() {
  local d; d=$(mk_repo)
  local base; base=$(git -C "$d" rev-parse HEAD)
  git -C "$d" -c user.email=me@personal.example commit -q --allow-empty -m "wip"
  run_leak "$d" public --remote https://example.com/o/r "$base..HEAD"
  has "public: says so" "$OUT" "remote is PUBLIC"
  eq "public: an unapproved email is refused" "$RC" "1"
  run_leak "$d" unknown --remote git@example.com:o/r "$base..HEAD"
  has "unknown: treated as public" "$OUT" "unknown, treated as PUBLIC"
  eq "unknown: refused" "$RC" "1"
  run_leak "$d" private --remote ssh://git@example.com/o/r "$base..HEAD"
  has "private: says so" "$OUT" "remote is private"
  eq "private: an email is only a warning" "$RC" "0"
  has "private: the warning is shown" "$OUT" "⚠"
  run_leak "$d" public --remote "$d" "$base..HEAD"
  has "a local path: local" "$OUT" "remote is local"
  eq "local: a warning" "$RC" "0"
  rm "$d/priv/allowed-emails.txt"
  run_leak "$d" public --remote https://example.com/o/r "$base..HEAD"
  has "no approved emails set: says where to set them" "$OUT" "no approved emails set"
  eq "no approved emails set: every email counts as unapproved" "$RC" "1"
}

test_pre_push_hook_end_to_end() {
  local d; d=$(mk_repo)
  local bare; bare=$(mktemp -d); CLEANUP+=("$bare"); git init -q --bare "$bare"
  mk_fakegit "$d/bin" public
  (cd "$d" && CODEPRESS_BIN="$CODEPRESS" "$CODEPRESS" hook install >/dev/null)
  assert "hook install adds a pre-push hook" test -x "$d/.git/hooks/pre-push"
  has "the hook runs the leak check" "$(cat "$d/.git/hooks/pre-push")" "leak-check --pre-push"
  git -C "$d" remote add origin "$bare"
  # push through an https name for the same bare repo, so the hook sees a URL it must classify
  git -C "$d" config "url.$bare.insteadOf" https://example.com/o/r
  git -C "$d" remote set-url origin https://example.com/o/r
  push() { RC=0; OUT=$(cd "$d" && PATH="$d/bin:$PATH" CODEPRESS_BIN="$CODEPRESS" CODEPRESS_PRIVATE_DIR="$d/priv" \
    CODEPRESS_HOOK_GATES=lint git -c core.hooksPath=.git/hooks push -q origin "$1" 2>&1) || RC=$?; }
  push main
  eq "a clean branch pushes" "$RC" "0"
  git -C "$d" checkout -q -b leak
  echo "$FAKE" > "$d/k.txt"; git -C "$d" add k.txt; git -C "$d" commit -qm k --no-verify
  git -C "$d" rm -q k.txt; git -C "$d" commit -qm "remove" --no-verify
  push leak
  [[ "$RC" -ne 0 ]] && pass "a branch that once held a secret is refused" || fail "a branch that once held a secret is refused"
  has "the refusal says why" "$OUT" "Push refused"
  eq "the remote did not receive it" "$(git -C "$bare" branch --list leak)" ""
  git -C "$d" checkout -q main; git -C "$d" -c user.email=me@personal.example commit -q --allow-empty -m wip --no-verify
  push main
  [[ "$RC" -ne 0 ]] && pass "an unapproved email on a public remote is refused" || fail "an unapproved email on a public remote is refused"
  git -C "$d" reset -q --hard HEAD~1
  git -C "$d" tag -a v1 -m "release for acmecorp"
  push v1
  [[ "$RC" -ne 0 ]] && pass "an annotated tag's message is checked" || fail "an annotated tag's message is checked"
  has "…refused for the private term in the tag message" "$OUT" "private term 1 in the tag message"
  push :refs/heads/nothing-here
  [[ "$OUT" != *"Push refused"* ]] && pass "deleting a remote branch publishes nothing" || fail "deleting a remote branch publishes nothing"
  (cd "$d" && "$CODEPRESS" hook uninstall >/dev/null)
  assert "hook uninstall removes the pre-push hook" test ! -e "$d/.git/hooks/pre-push"
}

test_blocks_leaks_in_history
test_visibility_policy
test_pre_push_hook_end_to_end
summary
