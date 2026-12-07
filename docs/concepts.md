---
layout: default
title: How it works
---

{% include nav.html %}

# How it works

This page is the mental model. Read it once and the rest of the docs become lookups.

## Three pillars

Everything lives under `.codepress/`, in three directories.

| Pillar | Directory | Question | Holds |
|---|---|---|---|
| **System** | `system/` | How do we work? | `codepress.md` (config), `AGENTS.md` (agent manual), skills, templates, the lifecycle schema, lint |
| **Product** | `product/` | What are we delivering? | Initiatives, galleys and their slugs, releases |
| **Knowledge** | `knowledge/` | What do we know? | Current state, decisions, signals, patterns |

The System changes slowly and is shared across projects (`codepress upgrade` updates it). Product changes every
day. Knowledge grows with each galley you close. Commit all three: they are your delivery record.

An agent starting work reads them in a fixed order, from the most stable to the most specific:

1. `system/codepress.md`: project config, engines, verify gates.
2. `knowledge/current-state.md`: what exists today.
3. `knowledge/patterns/`: lessons that apply.
4. The active galley: what to do now.

## The artefacts

**Initiative.** A free-form idea or problem in `product/initiatives/`. The raw material for galleys.

**Galley.** A shaped, bounded piece of work, in `product/galleys/<name>/`. It need not be code. Named after the
printer's tray that held set type before it went to press.

| File | What it is |
|---|---|
| `galley.md` | The contract: Problem, Users, Success, Constraints, Approach, Acceptance Criteria |
| `slugs/<id>.md` | Small delivery units, each with its own checklist |
| `run-sheet.md` | The order to deliver slugs in, and which can run in parallel |
| `review.md` | Signals, evidence, findings, the verdict, the entropy check |
| `learned.md` | What the galley taught, in plain words. Required for `done` |
| `plan-changes.md` | What the plan said, what changed, and why. Required to send a galley back |

**Slug.** One deliverable with its evidence: a commit, a document, a dataset, a decision. Each has a purpose, a
3–7 item acceptance checklist, an autonomy level (`continuous`, `confirm` or `stop`) and a `risk` (`low`,
`medium`, `high`, `critical`, or `security_sensitive: true`), which decides how independent the verdict must be.
Slugs are designed to be delivered independently and in parallel. Each ends with a `## Signals` block, filled in
when the slug is finished, not at galley close.

**Acceptance criterion.** One line bound to evidence:

```text
- [ ] AC1 · Given … · When … · Then … · test: tests/export.sh::csv_matches_screen
- [ ] AC2 · check: python checks/row_counts.py
- [ ] AC3 · manual: the sponsor has signed off the options paper
```

`test:` and `check:` run automatically. A `manual:` step is never ticked by an agent: the verifier records who
checked it, in the verdict.

**Budget.** Optional limits on a galley or slug: `budget: {tokens: 200000, cost: 2.00, wall-clock: 4h}`. With the
optional [costs](costs.html) layer, a `cost-check` gate fails a galley that goes over.

## The lifecycle

```text
proposed ──► shaped ──► building ──► verifying ──► done
                                                    (or killed / superseded, from any open status)
```

| Status | Means |
|---|---|
| `proposed` | Worth shaping. No contract yet |
| `shaped` | Contract written, slugs split. Waiting for a human to approve |
| `building` | Approved. Slugs being delivered |
| `verifying` | All slugs settled. An independent verifier is judging |
| `done` | Verified, evidenced, learned from. Terminal |

Approval is not a status. It is a gate on `shaped → building`, which `codepress galley approve` records. A
terminal galley is never reopened: if done work turns out wrong, open a new galley. Slugs have a smaller
lifecycle: `open → building → closed`, or `dropped`.

## Gates

Each transition requires **gates**: conditions checked against files or by running something. For example,
`building → verifying` needs every slug settled, every box ticked, signals captured and every criterion passing.
`verifying → done` needs evidence, an independent verdict, every signal triaged, and `learned.md`.

- **Static** gates are decided from files. `codepress lint` checks them, so they are safe in a git hook.
- **Dynamic** gates run something, such as your tests or each `check:` line. `codepress check` and
  `codepress galley move` evaluate them.

When a gate fails, the CLI names it and the fix. When you deliberately accept an exception, you record a
**waiver** (`--force --reason "…"`): it is written to `review.md`, and lint shows that gate as a warning.

The rules are data, in `system/schema/lifecycle.yaml`. If a skill's prose disagrees with the schema, the schema
wins. Full detail: [Lifecycle & gates](lifecycle.html).

## Independent verification

Whoever did the work never verifies it. `codepress verify` hands the spec and artefacts, and nothing else, to the
verifier named in `engines.verifier`. The verifier writes the **verdict** in `review.md`, one line per criterion
saying how it was verified:

```text
AC1: pass-test — tests/export.sh exits 0 on a fresh checkout
AC2: pass-human — Sam compared the totals with the finance report
AC3: exception — sponsor on leave until the 14th — approved-by: marv
s2-load/AC4: pass-agent — opened the dashboard; all five panels show data
```

`pass-test` means a test or check ran; `pass-agent` means an agent judged it; `pass-human` means a person did. An
`exception` needs a reason and a named approver. `not-verified` and `fail` block `done`, and so does a bare
`pass`. Every manual or unticked slug criterion needs its own line, so a galley cannot close over an unmet slug.

How independent the verifier must be scales with risk: a fresh session for `low`, a ticketed session for
`medium`, a different engine for `high`, and a different engine plus a named person for `critical`. See
[Verification](engines.html).

## The learning loop

```text
Signal ──► decision ──► gate or pattern ──► knowledge
```

- A **signal** is an observation captured while the work happens: `codepress signal "what happened" --class
  <kind>`. It is a record in `knowledge/signals/`, with the galley and slug filled in.
- Each signal gets an **action** before the galley closes: a new gate (a check that will catch it next time), a
  pattern (a lesson for people and agents), or an accepted risk. The `signals_triaged` gate enforces it.
- If the same class of failure comes back after it was marked fixed, CodePress says so when you capture it, in
  `codepress signal`, and in lint. A fix that did not hold is the most useful thing the loop can tell you.
- A new galley prints the open lessons when it is created, so shaping starts from them.

The closing question at every review is the **entropy check**: *did we improve the system, or only deliver?* See
[Learning loop](learning.html).

## Where state lives

There is no database. Every status, approval, risk level and verdict is YAML frontmatter or a markdown section in
a file under `.codepress/`, versioned by git.

- `codepress status` reads the frontmatter and regenerates the boards in `.codepress/views/`.
- `codepress lint` compares the files with git history: illegal transitions against `HEAD`, and drift between
  `slug:<id> done` commits and unticked boxes.
- Optional telemetry is the one thing kept out of git, in `.codepress/telemetry/`.

You can do everything with a text editor. The CLI makes it safer and faster.

## Layout

```text
.codepress/
├── system/                # how we work; `codepress upgrade` updates all but codepress.md
│   ├── codepress.md       # project config and version marker
│   ├── AGENTS.md  dod.md  principles.md  capabilities.md
│   ├── skills/            # shape, split, build, verify, review, signal, status, release, …
│   ├── schema/            # the rules as data: lifecycle.yaml and field schemas
│   ├── templates/         # initiative, galley, slug, review, learned, signal, pattern, …
│   ├── lib/               # standard-library Python behind the CLI; no install step
│   ├── pricing/           # dated model prices (optional costs layer)
│   └── adapters/          # optional tool integrations, e.g. claude-code/
├── product/
│   ├── initiatives/
│   ├── galleys/<name>/    # galley.md  run-sheet.md  review.md  learned.md  slugs/<id>.md
│   └── releases/
├── knowledge/
│   ├── current-state.md  concepts.md  glossary.md
│   ├── decisions/  signals/  patterns/
├── telemetry/             # optional, gitignored
└── views/                 # generated boards; don't edit
```

## Glossary

| Term | Meaning |
|---|---|
| **Initiative** | A free-form idea or problem. The raw material for galleys |
| **Galley** | A shaped, bounded piece of work: a contract, gates, and a record of how it went |
| **Slug** | One deliverable within a galley, with its own checklist and evidence |
| **Run sheet** | The order to deliver a galley's slugs in, and which can run in parallel |
| **Acceptance criterion (AC)** | One line bound to evidence: `test:`, `check:` or `manual:` |
| **Gate** | A condition a transition requires. Static gates are checked by lint, dynamic ones by running something |
| **Evidence** | Proof the work was done: a commit, test run, document, dataset, link or decision |
| **Verdict** | One line per criterion in `review.md` saying how it was verified, by a verifier who did not do the work |
| **Signal** | A recorded observation from delivery, with a class so recurrences can be counted |
| **Finding** | A structured issue a reviewer found, in `review.md` under `## Findings` |
| **Pattern** | A reusable lesson that came from signals, in `knowledge/patterns/` |
| **Waiver** | A recorded, dated exception to a gate. Lint shows waived gates as warnings |
| **Engine** | The agent runtime that handles a stage (build, verifier, …), named in `engines:` |
| **Autonomy** | How far a slug may run without a human: `continuous`, `confirm` or `stop` |
| **Drift** | When git and the files disagree, e.g. a `slug:<id> done` commit for a slug with unticked boxes |
| **Entropy check** | The closing question: did this galley improve the system, or only deliver? |
