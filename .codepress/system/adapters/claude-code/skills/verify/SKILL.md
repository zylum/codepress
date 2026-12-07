---
name: verify
description: Independently verify a CodePress Galley and write its Verdict. Run only as the verifier, never as the builder.
disable-model-invocation: true
---

# CodePress: verify

Follow `.codepress/system/skills/verify.md` exactly — it is the procedure; this skill only routes to it.

Run `codepress check <galley>` first. Never tick `manual:` lines. The verdict's `verified-by` must satisfy the independence rule in `codepress.md`.
