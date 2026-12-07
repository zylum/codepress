---
benchmark: bug-fix
kind: bug-fix
status: shaped
---

# Benchmark: bug-fix

## Problem
`codepress check` passes a galley that is over its token budget.

## Success
The cost gate fails over budget.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: over budget exits non-zero
- [ ] AC2 · manual: under budget exits zero
- [ ] AC3 · manual: a galley without a budget is reported, not failed
