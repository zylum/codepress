---
layout: default
title: Quick Reference
---

{% include nav.html %}

# Quick reference

`codepress --help` prints the same list. Everything runs from the project root.

## Set-up and upkeep

```bash
codepress init                      # bootstrap .codepress/ in this directory
codepress bootstrap                 # print the remaining manual set-up steps
codepress upgrade [--dry-run]       # update .codepress/system/; --dry-run lists local edits it would replace
codepress migrate                   # move a project from the old numbered structure
codepress migrate-status [--apply]  # plan (or apply) moving older statuses onto the lifecycle
codepress hook install|uninstall    # pre-commit (lint --changed + verify gates) and pre-push (leak check)
codepress leak-check [RANGE]        # secrets, unapproved emails, private terms; refused if the remote is public
codepress version                   # CLI version and this project's marker
```

## Day to day

```bash
codepress status                    # galleys, knowledge counts, pending actions; regenerates boards
codepress status --json             # pending actions as pipe-delimited text (action|target|description);
                                    #   `cli: pending-actions: all` adds type|priority|needs_human
codepress status --json --galleys [--stalled-after N]   # per-galley JSON state (default N = 14 days)
codepress run [--all]               # dispatch the next (or every) pending action, with a confirm each
codepress watch [seconds]           # watch .codepress/product/ and re-run (default 2s; needs fswatch)
codepress statusline                # one line of galley/slug context for a status bar
codepress inbox [--json|--count]    # what needs a human now, as cards with the command to run
```

## Galleys

```bash
codepress galley new <name>                         # scaffold galley.md + review.md (status: proposed)
codepress galley list                               # every galley with its status
codepress galley approve <name> [--by <who>]        # record human approval (approved_by, approved_on)
codepress galley move <name> <status>               # move along the lifecycle; runs that transition's gates
    [--force --reason "<why>"]                      #   override gates, recording a waiver in review.md
    [--superseded-by <galley>]                      #   for → superseded
codepress check <galley>                            # run verify gates fresh + every bound acceptance criterion
```

## Signals

```bash
codepress signal "<what happened>" [--class C]      # capture a record; warns if this class recurred after a fix
    [--category C] [--caught-by X] [--should-have-been-caught-by Y] [--action A] [--galley G] [--slug S]
codepress signal [--galley G]                       # what was learned, which fixes held, what needs a decision
```

A new record is `action: undecided`; `verifying → done` needs each one decided (`new-gate`, `pattern`,
`accepted-risk`). See [Learning loop](learning.html).

## Verdict outcomes

One line per criterion in `review.md` `## Verdict`, plus `<slug-id>/ACn:` for every manual or unticked slug
criterion:

| Outcome | Means | Lets the galley close? |
|---|---|---|
| `pass-test` | a test or check ran and passed (`test:`/`check:` only) | yes |
| `pass-agent` | an agent judged it (not a manual step on high/critical work) | yes |
| `pass-human` | a person did it or saw it | yes |
| `exception — <reason> — approved-by: <name>` | accepted unmet | yes |
| `not-verified`, `fail`, bare `pass` | — | no |

## Lint

```bash
codepress lint                      # compare against HEAD (what the pre-commit hook wants)
codepress lint --base origin/main   # compare against a base branch (what CI wants); --base none disables
codepress lint --changed            # only galleys this change touches (hook mode)
codepress lint --strict             # warnings fail too
codepress lint --json | --quiet | --verbose
```

Exit 0 when clean (warnings allowed), 1 on errors, 2 on usage errors. The lint codes are listed in
[Lifecycle & gates](lifecycle.html#codepress-lint).

## Engines, routing and verification

```bash
codepress route <galley> [<slug>] [--json]   # engine, risk and agents per slug
codepress route handoff <galley> <slug>      # the slug's contract as a YAML handoff block
codepress verify <galley> [--run]            # issue a verification ticket for engines.verifier
```

See [Verification](engines.html).

## Governed learning (beta)

```bash
codepress pattern findings [--json]
codepress pattern analyse [--min-galleys N] [--dry-run]
codepress pattern list
codepress pattern approve <id> --by <name>
codepress pattern reject <id> --by <name> --reason "<why>"
codepress pattern adopt <id>
codepress pattern evaluate <id>
```

See [Learning loop](learning.html).

## Optional integrations

```bash
codepress adapter install <name> [--dry-run]   # e.g. claude-code
codepress adapter upgrade <name> [--dry-run]   # keeps files you edited
codepress adapter status <name>                # edited, missing or out-of-date files

codepress telemetry list [--json] [--galley G] [--slug S] [--session S]
codepress telemetry context [--galley G --slug S | --clear]
codepress telemetry ingest [--session S]
codepress telemetry event <HookEvent> --engine <e>   # what hooks call; never fails, never prints
codepress telemetry prune
codepress telemetry purge [--galley G] [--before YYYY-MM-DD]
```

See [Claude Code adapter](claude-code.html) and [Telemetry](telemetry.html).

### Execution controls

```bash
codepress guard pre-tool-use|budget|checkpoint [--engine E]   # what hooks call
codepress guard override --by <name> --reason "<why>" (--path P | --command-sha S) [--minutes N]
codepress guard audit [--json]
```

See [Execution controls](controls.html).

### Costs

```bash
codepress costs <galley> [--json | --markdown]
codepress costs check <galley>           # the cost-check gate; exits 1 when over budget
codepress costs check --all --dry-run    # every galley, report only
codepress costs price [--galley G]       # price executions from the registry
```

See [Costs and budgets](costs.html).

### Read model and dashboard (beta)

```bash
codepress observe --json [--scope instance|repository|published] [--galley G] [--since DATE] [--section S]
codepress signals --json
codepress reviews --json
codepress dashboard [--render] [--from FILE] [--port N]   # serves on 127.0.0.1:8765
```

See [Observability](observability.html).

### Sharing and publishing (beta; the publishing sender is being removed)

```bash
codepress telemetry share                                 # aggregates into the repository
codepress telemetry publish <adapter> [--confirm]         # preview unless --confirm
codepress telemetry retry <adapter>
codepress telemetry grant|revoke <adapter> --by <name>
codepress telemetry retract <receipt> --by <name> --reason "<why>" [--confirm]
codepress telemetry receipts [<adapter>]
```

See [Publishing](publishing.html).

### Evaluation (beta)

```bash
codepress eval run --bench DIR --galley G --config LABEL [--no-gates] [--json]
codepress eval compare --bench ID --config A --config B [--json]
codepress eval list [--json]
```

See [Evaluation](evaluation.html).

## Lifecycle at a glance

| Galley status | Means | To leave it you need |
|---|---|---|
| `proposed` | Worth shaping | Problem, Success, Approach, Acceptance Criteria (`shape_complete`) |
| `shaped` | Contract written, slugs split | `codepress galley approve` (`approved`) |
| `building` | Slugs in progress | slugs settled, ACs ticked, signals captured, `codepress check` passes |
| `verifying` | Independent verifier judging | `## Evidence`, an independent `## Verdict` with outcomes, every signal triaged, `learned.md`, `codepress check` passes |
| `done` | Terminal | — |
| `killed` / `superseded` | Terminal | `closed_reason` / `superseded_by` |

Slugs: `open → building → closed`, or `dropped`.

## Frontmatter cheat sheet

**Galley** (`galley.md`). `id`, `status` and `created` are required:

```yaml
id: add-dark-mode
status: proposed
created: 2026-11-27
initiative:            # optional links
release:
domain:                # default domain for its slugs
verify: [test]         # gates from codepress.md that apply
holdout: false         # reviewer keeps criteria the builder cannot see
engines: {build: <engine>}   # per-galley engine overrides
independence:          # raise verification independence (never below the risk floor)
budget: {wall-clock: 2d, tokens: 25000, cost: 1.50}
approved_by:           # set by `codepress galley approve`
approved_on:
```

**Slug** (`slugs/<id>.md`). Every field is optional:

```yaml
id: theme-css
status: open                 # open | building | closed | dropped
autonomy: continuous         # continuous | confirm | stop
tier: build                  # plan | build | mechanical
risk: medium                 # low | medium | high | critical
security_sensitive: false    # true = verified as critical
needs_review: false
escalate_after: 2
depends_on: [other-slug]
paths: [src/**]              # write scope, enforced by `codepress guard`
budget: {tokens: 20000}      # the guard warns, then asks or blocks
engine: <engine>             # this slug's build engine
independence:                # raise verification independence
```

**Acceptance criteria**, one line each, bound to evidence:

```markdown
- [ ] AC1 · Given a logged-in user · When the session expires · Then re-auth is required · test: tests/test_auth.sh::test_session_expiry
- [ ] AC2 · check: bash tests/run_tests.sh
- [ ] AC3 · manual: confirm the DNS cutover in the registrar console
```

## Commit convention

```
slug:<id> done — <summary>
galley:<name> done
```

Lint reads these to detect drift. Commit after each status move, because lint compares statuses with `HEAD`.

## Skills

AI-executable procedures in `.codepress/system/skills/`, plain markdown any agent can follow:

| Skill | Use it to |
|---|---|
| `shape` | turn an initiative into a galley |
| `split` | break a galley into slugs and a run sheet |
| `build` | deliver a galley slug by slug |
| `verify` | judge a galley as the independent verifier |
| `review` | close a galley: signals, patterns, knowledge, entropy check |
| `release` | group completed galleys into a release |
| `signal` | capture an observation, failure or cost mid-session |
| `status` | report delivery state and the next action |
| `parallel-run` | run a parallel group of slugs in git worktrees |
| `bootstrap` / `bootstrap-project` | set up a new project's config, Definition of Done and current state |

## FinOps

| Item | Where | Purpose |
|---|---|---|
| `budget:` | galley and slug frontmatter | `tokens` (input + output) and `cost` (money, including cache) are judged; `wall-clock` is for planning |
| `type: cost` signal | slug `## Signals` | tokens-in, tokens-out, model, cost-estimate, source; optional cache-read, cache-creation, pricing-version |
| `cost-check` gate | `codepress.md` `verify:` | runs `codepress costs check` on the galley being checked |
| Pricing registry | `system/pricing/<provider>.yaml` | dated rates used to price telemetry |
| `## Cost` | `review.md` | output of `codepress costs <galley> --markdown` at close |

`codepress upgrade` never changes `codepress.md`. A project created before this gate was fixed keeps the old
`cost-check`, which cannot fail, until you replace it by hand:

```yaml
verify:
  cost-check: "${CODEPRESS_BIN:-codepress}" costs check "$CODEPRESS_GALLEY"
```

See [Costs and budgets](costs.html).
