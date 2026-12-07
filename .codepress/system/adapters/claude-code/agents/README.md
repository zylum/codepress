# CodePress agents

Six specialist subagents, selected by `codepress route` from slug metadata only (`tier`, `risk`, `domain`,
`needs_review`, `security_sensitive`). Agent is a role; engine is the tool that runs it. They are recorded
separately (`agent_id`, `engine`). This README has no frontmatter, so Claude Code does not load it as an agent.

| Agent | Selected for | Tools | Writes |
|---|---|---|---|
| product-analyst | `domain: product` | Read, Grep, Glob | nothing |
| solution-architect | `tier: plan` | Read, Grep, Glob, Edit, Write | galley, slug, run-sheet artefacts |
| implementation-engineer | `tier: build` / `mechanical` (runs in its own worktree) | Read, Grep, Glob, Edit, Write, Bash | code, tests, slug evidence |
| test-engineer | reviewer when `needs_review: true` | Read, Grep, Glob, Edit, Write, Bash | tests, signals |
| security-reviewer | reviewer when risk is high, critical or security-sensitive | Read, Grep, Glob, Bash | nothing (findings as signals) |
| knowledge-engineer | `domain: knowledge`; galley close | Read, Grep, Glob, Edit, Write | `knowledge/` |

Models are not set here. `models.<engine>.<agent>` in `codepress.md` overrides a model without editing these
files. `codepress route` prints the model to pass when the agent is invoked.
