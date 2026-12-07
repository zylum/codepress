---
benchmark: simple-feature
kind: simple-feature
status: shaped
---

# Benchmark: simple-feature

## Problem
Users cannot see the CLI version in `status` output.

## Success
`status` prints the CLI version on its first line.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: `codepress status` prints `codepress <version>` first
- [ ] AC2 · manual: existing status lines are unchanged
