# CodePress

A delivery operating system for teams that work with AI agents.

```
Idea → Shape → Deliver → Verify → Learn
```

CodePress is a small Bash CLI (`codepress`) and a `.codepress/` folder of markdown files that you add to any
repository. You shape each piece of work into a **galley**: a short contract with a problem, an approach and
acceptance criteria, approved by a human. You split it into **slugs**, small deliverables that an agent or a
person completes one at a time, each with its evidence. A verifier that did not do the work checks the result and
records *how* each criterion passed. Then you record what you learned, so the next galley starts from it. All
state lives in YAML frontmatter. There is no database and no server. `codepress lint` enforces the rules.

It is not only for software. The same method fits product development, data engineering, research and analysis,
due diligence, consulting delivery, operational improvement and agentic business processes: a criterion can be a
test, a command, or a step a person checks, and evidence can be a commit, a document, a dataset or a decision.

**→ New here? Read [Getting started](docs/quick-start.md),** then [How it works](docs/concepts.md).

## Install

You need `git`, `bash` and `python3` (standard library only, no packages).

```bash
# Install the CLI on your PATH (once)
curl -fsSL https://raw.githubusercontent.com/zylum/codepress/main/codepress -o /usr/local/bin/codepress
chmod +x /usr/local/bin/codepress

# Add CodePress to a project
cd your-project
codepress init

# Later: update .codepress/system/ to the latest version
codepress upgrade --dry-run    # see which local edits would be replaced
codepress upgrade
```

Or bootstrap a project in one line, with no install:

```bash
curl -fsSL https://raw.githubusercontent.com/zylum/codepress/main/codepress | bash -s init
```

## Your first galley, in brief

```bash
codepress galley new add-dark-mode              # 1. scaffold (status: proposed)
#   write Problem, Success, Approach and bound Acceptance Criteria in galley.md
codepress galley move add-dark-mode shaped      # 2. the shape is complete
#   split it: add slugs/<id>.md files and run-sheet.md
codepress galley approve add-dark-mode --by "Your Name"   # 3. a human approves
codepress galley move add-dark-mode building    # 4. build slug by slug
#   commit each slug as "slug:<id> done — <summary>"
codepress check add-dark-mode                   # 5. gates + every acceptance criterion
codepress galley move add-dark-mode verifying
codepress verify add-dark-mode                  # 6. hand off to an independent verifier
codepress galley move add-dark-mode done        # 7. needs evidence, verdict, triaged signals, learned.md
```

Each move runs the gates for that transition and says exactly what is missing. The
[Getting started](docs/quick-start.md) guide walks through every step with real output.

## The three pillars

| Pillar | Directory | What |
|---|---|---|
| **System** | `.codepress/system/` | How we work: config, skills, templates, schema, lint |
| **Product** | `.codepress/product/` | What we build: initiatives, galleys, slugs, releases |
| **Knowledge** | `.codepress/knowledge/` | What we know: current state, decisions, signals, patterns |

A **learning loop** runs across all three. `codepress signal "<what happened>"` records an observation as it
happens. Before a galley closes, each signal becomes a new check, a pattern, or an accepted risk, and CodePress
tells you when a failure comes back after it was marked fixed.

In your project, commit `product/` and `knowledge/`: they are your delivery record. This repository keeps its own
(the records of building CodePress) local and out of git, so it ships only the system.

## Lifecycle

```
proposed → shaped → building → verifying → done      (or killed / superseded)
```

Approval is a gate on `shaped → building`, not a status. The statuses, transitions and gates are data in
`.codepress/system/schema/lifecycle.yaml`, and `codepress lint` enforces them. A deliberate exception is a
recorded **waiver** (`--force --reason`), never `git commit --no-verify`. See [Lifecycle & gates](docs/lifecycle.md).

The verdict must come from someone other than the builder, and each line says how the criterion was verified:
`pass-test`, `pass-agent`, `pass-human`, or an `exception` with a named approver. A bare "pass" is refused. How
independent the verifier must be depends on risk: from a fresh session for `low` up to a different engine plus a
named human for `critical`. See [Verification](docs/engines.md).

## CLI

Core:

```bash
codepress init                       # bootstrap CodePress in this directory
codepress upgrade [--dry-run]        # update .codepress/system/ (never touches codepress.md)
codepress status [--json [--galleys]] # board, pending actions; per-galley JSON state
codepress galley new|list|move|approve   # scaffold, list, move along the lifecycle, approve
codepress check <galley>             # run verify gates + every bound acceptance criterion
codepress verify <galley> [--run]    # issue a verification ticket for engines.verifier
codepress signal "<what happened>" [--class C]   # capture an observation; warns if a fix did not hold
codepress signal [--galley G]        # what was learned, which fixes held, what needs a decision
codepress lint [--base REF] [--strict] # statuses, transitions, gates, drift, schema, version
codepress migrate-status [--apply]   # move older status values onto the lifecycle
codepress version                    # CLI version + this project's marker
```

Optional (switch on per project):

```bash
codepress hook install               # pre-commit: lint + verify gates; pre-push: leak check
codepress leak-check [RANGE]         # what a push would publish, and who could read it
codepress run [--all] | watch        # dispatch pending actions to engines
codepress adapter install|upgrade|status <name>   # tool adapters, e.g. claude-code
codepress guard override|audit       # execution controls (hooks call the rest)
codepress telemetry event|ingest|list|context|prune|purge   # local-only execution metadata
codepress costs <galley> | costs check <galley>             # cost records and budgets
codepress statusline                 # one line of galley/slug context for a status bar
```

Beta (works and is tested; no new work until the core is proven):

```bash
codepress route <galley> [slug]      # which engine, agents and models each slug resolves to
codepress pattern findings|analyse|list|approve|reject|adopt|evaluate   # governed learning
codepress observe|signals|reviews --json   # read model
codepress eval run|compare|list      # benchmarks
codepress dashboard                  # local reference dashboard
codepress telemetry share|publish|…  # sharing and publishing (publishing is being removed)
```

Full list with flags: [Quick reference](docs/quick-reference.md). CodePress core is tool-neutral: skills are plain
markdown any agent or person can follow, and `codepress.md` names which engine handles each stage.

## Documentation

| Page | Read it when |
|---|---|
| [Home](docs/index.md) | What CodePress is, who it is for, and what is core, optional and beta |
| [Getting started](docs/quick-start.md) | You want to try it: install → first galley → done |
| [How it works](docs/concepts.md) | The mental model: pillars, artefacts, lifecycle, verification, the learning loop, layout |
| [Lifecycle & gates](docs/lifecycle.md) | You need the exact rules, fields and lint codes |
| [Verification](docs/engines.md) | What makes a verdict count; routing work to agents |
| [Learning loop](docs/learning.md) | Capturing signals and checking that fixes held |
| [Quick reference](docs/quick-reference.md) | You need a command or field fast |

Optional layers: [Claude Code](docs/claude-code.md), [execution controls](docs/controls.md),
[safe push](docs/safe-push.md), [telemetry](docs/telemetry.md), [costs](docs/costs.md). Beta:
[read model](docs/observability.md), [evaluation](docs/evaluation.md), [interop](docs/interop.md),
[publishing](docs/publishing.md) (being removed).

The docs site: <https://zylum.github.io/codepress/>

## License

MIT
