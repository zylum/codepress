---
benchmark: api
kind: api
status: shaped
---

# Benchmark: api

## Problem
Consumers scrape text output to find pending actions.

## Success
A versioned JSON field lists pending actions.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: `status --json --galleys` includes `pending[]`
- [ ] AC2 · manual: schema_version is unchanged
- [ ] AC3 · manual: old fields keep their meaning
