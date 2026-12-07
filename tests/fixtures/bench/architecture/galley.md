---
benchmark: architecture
kind: architecture
status: shaped
---

# Benchmark: architecture

## Problem
Two modules each parse frontmatter differently.

## Success
One parser is used everywhere, with a decision record.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: a decision record names the parser
- [ ] AC2 · manual: both call sites use it
- [ ] AC3 · manual: no behaviour change in lint output
