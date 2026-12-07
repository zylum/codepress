---
name: build
description: Execute a CodePress Galley through its Slugs (build, evidence, signals, commit per slug).
disable-model-invocation: true
---

# CodePress: build

Follow `.codepress/system/skills/build.md` exactly — it is the procedure; this skill only routes to it.

Before you start: `codepress status --json --galleys` — the galley must be `building` and approved. Respect each slug's `autonomy`. Commit as `slug:<name> done — <summary>`.
