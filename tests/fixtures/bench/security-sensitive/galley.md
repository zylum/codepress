---
benchmark: security-sensitive
kind: security-sensitive
status: shaped
---

# Benchmark: security-sensitive

## Problem
A hook could log tool arguments that contain secrets.

## Success
No tool argument is ever persisted.

## Approach
Smallest change that meets the criteria.

## Acceptance Criteria
- [ ] AC1 · manual: events never contain `tool_input`
- [ ] AC2 · manual: a sentinel secret never reaches disk
- [ ] AC3 · manual: the never-persist floor cannot be reduced by config
