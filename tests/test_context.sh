#!/usr/bin/env bash
# `codepress context`: a deterministic manifest of what a slug's agent should load.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/helpers.sh"

cproject() {
  local d; d=$(mk_project)
  mk_galley "$d" g building $'domain: parsing' $'- [ ] AC1 · check: true'
  printf '\n## Constraints\n- stdlib only; see knowledge/decisions/use-stdlib.md\n' >> "$d/.codepress/product/galleys/g/galley.md"
  mk_slug "$d" g base closed '' '- [x] AC1 · check: true' 'commit abc, tests pass'
  mk_slug "$d" g parser-retry open $'depends_on: [base]\npaths: [src/parser/**]' \
    '- [ ] AC1 · Given a 503 · When parsing · Then it retries · test: tests/t.sh::t'
  printf '# Decision: stdlib\nonly stdlib\n' > "$d/.codepress/knowledge/decisions/use-stdlib.md"
  printf '# Pattern: retry with backoff\n' > "$d/.codepress/knowledge/patterns/retry-backoff.md"
  printf '# Pattern: invoicing rules\n' > "$d/.codepress/knowledge/patterns/invoicing.md"
  echo "$d"
}

test_context_manifest() {
  local d out; d=$(cproject)
  out=$(cd "$d" && "$CODEPRESS" context g parser-retry --json)
  roles() { printf '%s' "$out" | python3 -c '
import json,sys
m=json.load(sys.stdin)
print(",".join("%s:%s"%(r["role"][0],r["path"].split("/")[-1]) for r in m["context"]))'; }
  local r; r=$(roles)
  has "context: slug and galley are mandatory" "$r" "m:parser-retry.md,m:galley.md"
  has "context: dependency evidence is mandatory, by section" "$r" "m:base.md#Evidence"
  has "context: an explicitly named decision is mandatory" "$r" "m:use-stdlib.md"
  has "context: a keyword-matched pattern is optional" "$r" "o:retry-backoff.md"
  lacks "context: an unrelated pattern is left out" "$r" "invoicing"
  has "context: the acceptance text is carried" "$out" "Then it retries"
  has "context: test files are listed" "$out" '"tests/t.sh"'
  has "context: write scope is carried" "$out" "src/parser/**"
  has "context: tokens are labelled as estimated" "$out" "bytes/4, estimated"
  eq "context: output is byte-identical on rerun" "$out" "$(cd "$d" && "$CODEPRESS" context g parser-retry --json)"
}

test_context_markdown_and_limits() {
  local d md; d=$(cproject)
  md=$(cd "$d" && "$CODEPRESS" context g parser-retry)
  has "context: markdown has a mandatory section" "$md" "### Mandatory"
  has "context: markdown lists references, not contents" "$md" "~"
  lacks "context: file contents are not copied" "$md" "only stdlib"
  md=$(cd "$d" && "$CODEPRESS" context g parser-retry --max-optional 0)
  lacks "context: --max-optional 0 drops matched knowledge" "$md" "retry-backoff.md"
  assert "context: unknown galley fails" bash -c "cd '$d' && ! '$CODEPRESS' context nope s >/dev/null 2>&1"
  assert "context: missing args print usage" bash -c "cd '$d' && ! '$CODEPRESS' context >/dev/null 2>&1"
}

test_context_manifest
test_context_markdown_and_limits
summary
