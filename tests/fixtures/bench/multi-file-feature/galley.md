---
benchmark: multi-file-feature
kind: multi-file-feature
status: shaped
---

# Benchmark: multi-file-feature

## Problem
Galley templates and lint disagree on a new optional section.

## Success
Template, lint rule and docs agree on an optional `## Risks` section.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: the template has `## Risks`
- [ ] AC2 · manual: lint accepts a galley without it
- [ ] AC3 · manual: docs/structure.md lists it
