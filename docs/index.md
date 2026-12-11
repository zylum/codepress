---
layout: default
title: CodePress
---

{% include nav.html %}

<div class="codepress-hero">

<h1>Shape the work. Verify it independently. Keep what it taught you.</h1>

<div class="sub">
CodePress is a delivery operating system for teams that work with AI agents. It is a small CLI and a folder of
markdown files that you add to any repository. It turns an idea into a shaped piece of work with a contract,
checks the result with someone who did not do it, and keeps the lessons for next time.
</div>

<div class="ctas">
  <a class="primary" href="quick-start.html">Get started →</a>
  <a class="secondary" href="concepts.html">How it works</a>
</div>

</div>

---

## The problem

AI agents can produce work faster than a team can decide what to do, check it was done right, and remember what
went wrong. CodePress puts structure around those three things and leaves the doing to the agent or the person:

- **Decide before doing.** Each piece of work is a written contract, approved by a human.
- **Check with someone who didn't do it.** Gates are enforced by a linter, not by good intentions.
- **Remember what happened.** Every delivery leaves signals behind. The ones that recur become rules and checks.

## Not only software

A **galley** is any bounded piece of work with a contract, gates, and a record of how it went. Its acceptance
criteria can be an automated test, a command, or a step a person checks, and its evidence can be a commit, a
document, a dataset or a decision. So the same method fits:

| Kind of delivery | A galley might be | A criterion might be |
|---|---|---|
| Product development | Add export to the reports screen | `test: tests/export.sh::csv_matches_screen` |
| Data engineering | Move the orders pipeline to the new warehouse | `check: python checks/row_counts.py --source old --target new` |
| Research and analysis | Size the market for a new product line | `manual: two sources agree on the total within 10%` |
| Due diligence | Assess the target's technology risks | `manual: every finding cites a document from the data room` |
| Consulting delivery | Deliver the operating-model recommendation | `manual: the sponsor has signed off the options paper` |
| Operational improvement | Cut invoice processing time | `check: python checks/cycle_time.py --max-days 3` |
| Agentic business process | Automate first-line triage of supplier queries | `test: tests/triage.sh::routes_known_suppliers` |

Code-specific parts, such as git hooks and the push leak check, are optional layers. The core works on any work
that can be written down, split and checked.

## In one paragraph

You shape the work into a **galley**: problem, approach and acceptance criteria, approved by a human. You split it
into **slugs**, small units that an agent or a person delivers one at a time, each with its own checklist and
evidence. A verifier that did not do the work checks it and records *how* each criterion passed. Then you record
what you learned, so the next galley starts from better knowledge. All state is YAML frontmatter in markdown,
versioned by git, with no database or server.

```text
proposed ──► shaped ──► building ──► verifying ──► done
   shape      split +      deliver      independent    evidence +
              approve      slugs        verdict        lessons
```

## What is in the box

**Core** (always on): the lifecycle and its gates, acceptance criteria bound to evidence, independent verdicts that
say how each criterion passed, signal capture, and the knowledge files. `codepress lint` enforces the rules.

**Optional** (you switch these on per project):

| Layer | What it adds |
|---|---|
| [Claude Code adapter](claude-code.html) | Native skills, hooks, permissions and a status line for one agent tool |
| [Execution controls](controls.html) | Checks on an agent's tool calls: protected paths, approvals, budgets |
| [Safe push](safe-push.html) | A pre-push check for secrets, private emails and private terms |
| [Telemetry](telemetry.html) | Local-only execution metadata: sessions, tokens, tool calls. Never content |
| [Costs and budgets](costs.html) | Cost records and a `cost-check` gate |

**Beta** (works and is tested, but gets no new work until the core is proven):
[pattern analysis and routing](learning.html#governed-learning-beta), the [read model](observability.html),
[evaluation](evaluation.html), [loop interop](interop.html), and [publishing](publishing.html), which is
being removed.

## How much to adopt

| Level | You use | Good for |
|---|---|---|
| **Files only** | The `.codepress/` folder, templates and skills, followed by hand or by your agent | Trying it out |
| **Gated** | Plus the CLI: `galley move` runs each gate, `lint` runs in a hook and CI | Most teams |
| **Automated** | Plus engines in config: `codepress run`, `verify` tickets, optional adapters | Teams running agents at volume |

## What CodePress is not

- **Not an agent.** It tells agents what to do and checks what they did.
- **Not a tracker.** There are no tickets and no hosted service. Boards are generated from the files.
- **Not tied to one tool.** Engines are names in config. Tool-specific integrations are optional adapters.
- **Not a security boundary.** Its controls guide and check agents. They do not isolate them.

| Approach | Primary focus |
|---|---|
| Jira | Tracking work |
| Shape Up | Shaping work before building |
| Compound Engineering | Building faster with AI |
| BMAD Method | Agent personas for agile AI development |
| **CodePress** | Shaping, independently verified delivery, and kept lessons, as files in your repo |

## Common questions

**Do I need the CLI?** No, but you will want it. The skills are plain markdown any agent can follow. The CLI adds
the gates, `check`, `lint` and verification tickets.

**Which agent do I need?** Any agent that can read markdown and run shell commands. Use one to do the work and a
different one, or a person, to verify it.

**Does it send data anywhere?** No. There is no hosted service. Optional telemetry stays on your machine, in a
gitignored folder, and never records prompts, content or output.

**A gate is wrong for my case. Do I bypass it?** No. `codepress galley move <galley> <status> --force --reason "…"`
records a dated waiver in `review.md`, and lint treats the waived gate as a warning.

**I have older galleys.** Run `codepress upgrade`, then `codepress migrate-status` (a dry run first). See
[Lifecycle & gates](lifecycle.html#adopting-this-on-an-existing-project).

## Where to go next

| Page | Read it when |
|---|---|
| [Get started](quick-start.html) | You want to try it: install, first galley, done, with real output |
| [How it works](concepts.html) | You want the mental model: pillars, artefacts, lifecycle, verification, the learning loop, layout |
| [Lifecycle & gates](lifecycle.html) | You need the exact transitions, gates, fields and lint codes |
| [Verification](engines.html) | You need to know what makes a verdict count, or route work to agents |
| [Learning loop](learning.html) | You want signals to become gates and patterns |
| [Reference](quick-reference.html) | You need a command or field fast |
