---
name: inbox
description: Show what needs the human right now (approvals, confirmations, verification) as short cards, and run the chosen action. Use when asked what needs approval or what is waiting on me.
---

# CodePress: inbox

Run `codepress inbox` and show its cards as they are. Do not infer state from files yourself.

- Empty: say "nothing needs you" and stop.
- For each card, give the decision in two lines: what is being asked, and the acceptance criteria that bound it.
- Run an action only after the user picks it in this conversation. `codepress galley approve` always prompts for permission, so never add `--by` for the user or bypass the prompt.
- After acting, run `codepress inbox` again and report the new count.
