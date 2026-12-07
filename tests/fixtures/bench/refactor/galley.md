---
benchmark: refactor
kind: refactor
status: shaped
---

# Benchmark: refactor

## Problem
`cmd_run` and `cmd_watch` duplicate the pending-action parser.

## Success
One parser, identical output.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: one function parses pending actions
- [ ] AC2 · manual: golden outputs for run and watch are unchanged
