---
paths:
  - ".codepress/**"
---

# CodePress artefact rules

- State lives in frontmatter. Change lifecycle status only with `codepress galley move` and approval only
  with `codepress galley approve` — never by editing `status:`/`approved_by:` by hand.
- Keep `status:` lines bare (no inline comment).
- Acceptance criteria are one line each: `- [ ] ACn · Given … · When … · Then … · test: <file>::<fn>`,
  `- [ ] ACn · check: <command>`, or `- [ ] ACn · manual: <step>`. Never tick a `manual:` line.
- Fill a slug's Signals block before its commit; galley-close needs a complete review.md.
- Run `codepress lint` after editing artefacts.
