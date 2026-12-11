---
layout: default
title: Verification
---

{% include nav.html %}

# Engines, routing and verification

CodePress decides **which engine** handles each stage, **which specialist agents** a slug needs, and **how
independent** the verdict must be. It never assumes a particular tool. Engine and agent names are data in
`codepress.md`, in galley and slug frontmatter, and in adapters.

## Engines

An engine is the agent runtime that handles a stage. The project defaults live in `.codepress/system/codepress.md`:

```yaml
engines:
  shaping: <engine>
  split: <engine>
  build: <engine>
  verifier: <engine>   # must not be the engine that built the work
  review: <engine>
  release: <engine>
  capture: <engine>
  compound: <engine>
```

`codepress init` writes a working default for each stage. Change any of them, and keep `build` and `verifier`
different.

A galley or slug can override the default for itself:

```yaml
# galley.md frontmatter: this galley only
engines:
  build: <engine>

# slug frontmatter: this slug's build stage only
engine: <engine>
```

**Precedence for the build stage:** slug `engine:` → galley `engines.build` → `codepress.md` `engines.build` →
the CLI default. Other stages use galley `engines.<stage>` → `codepress.md` → default.

## Routing to specialist agents

`codepress route` resolves each slug to an engine and the smallest set of specialist agents it needs. It uses only
the slug's own metadata (`tier`, `domain`, `risk`, `needs_review`, `security_sensitive`):

| Agent | Routed when |
|---|---|
| `solution-architect` | `tier: plan` |
| `implementation-engineer` | `tier: build` or `mechanical` (the default) |
| `product-analyst` | `domain: product` |
| `knowledge-engineer` | `domain: knowledge` |
| `security-reviewer` | added as a reviewer at risk `high` or `critical` |
| `test-engineer` | added as a reviewer when `needs_review: true` |

At most two agents are routed per slug by default. Override any of this in a `routing:` block in `codepress.md`
(`tier`, `domain`, `add-reviewer`, `max-agents`), and pin models per engine and agent in a `models:` block
(`models.<engine>.<agent>: <model>`).

```bash
codepress route <galley>              # one line per slug: id, engine, risk, agents
codepress route <galley> <slug> --json
codepress route handoff <galley> <slug>
```

`route handoff` prints the slug's contract as a YAML block. It contains the spec, the slug file, the acceptance
IDs, dependencies and their evidence. That is everything an agent needs, and nothing it should not see:

```yaml
handoff:
  galley: add-dark-mode
  slug: theme-css
  engine: <engine>
  risk: low
  agents:
    - {agent: implementation-engineer, role: primary, model: default}
  contract:
    spec: .codepress/product/galleys/add-dark-mode/galley.md
    slug: .codepress/product/galleys/add-dark-mode/slugs/theme-css.md
    acceptance:
      - AC1
  dependencies: []
  prior_outputs: []
```

## Verification

The builder never verifies its own work. Run:

```bash
codepress verify <galley>          # issue a ticket, print the verifier's inputs and how to dispatch
codepress verify <galley> --run    # dispatch, if an adapter declares a dispatch command for the engine
```

`verify` reads `engines.verifier`, issues a **ticket**, and gives the verifier only the spec and artefacts
(`galley.md`, `run-sheet.md`, `review.md`), never the build history. The session runs with `CODEPRESS_MODE=verify`
and `CODEPRESS_VERIFY_TICKET=<ticket>` in its environment. The verifier follows `.codepress/system/skills/verify.md`.
It runs `codepress check`, works through a judgment checklist (mock audit, wiring grep, conventions, manual
steps), and writes the verdict in `review.md`:

```text
## Verdict
AC1: pass-test — <what ran, and its result>
AC2: pass-human — <who saw what>
verified-by: <verifier engine>
verified-on: <YYYY-MM-DD>
verified-agent: <agent role>
verified-model: <model>
verified-session: <the ticket printed by codepress verify>
verification-approved-by: <human, required at critical risk>
```

Each line says how the criterion was verified: `pass-test`, `pass-agent`, `pass-human`, an `exception` with a
reason and `approved-by:`, `not-verified` or `fail`. Only the passes and approved exceptions let a galley close, and
a bare `pass` is refused. Every manual or unticked slug criterion needs its own `<slug-id>/ACn:` line, so a galley
cannot close over an unmet slug. The full table is in [the verify skill](https://github.com/zylum/codepress/blob/main/.codepress/system/skills/verify.md).

### How independent is independent enough?

The `done` gate (`independent_review`) refuses an incomplete verdict, any `fail` line, or a verdict whose
independence falls below what the galley's risk requires. A galley's risk is its **highest slug risk**, and
`security_sensitive: true` on a slug counts as `critical`.

| Risk | Required level | Satisfied by |
|---|---|---|
| `low` | `agent-session` | a different agent in a fresh verify-mode session (the same engine is fine) |
| `medium` (default) | `context-session` | a session started by `codepress verify` (the ticket) |
| `high` | `engine` (floor) | an engine that built no slug of the galley |
| `critical` | `engine+human` (floor) | that, plus a human named in `verification-approved-by:` |

- A different agent name alone never counts as independence.
- An older verdict with only `verified-by:` is judged by the engine rule.
- You can **raise** the level with `independence:` in galley or slug frontmatter, or per risk in `codepress.md`:

  ```yaml
  verification:
    independence:
      medium: engine
  ```

- The `high` and `critical` floors are fixed in code, so config can't lower them. If config tries, lint reports
  `I001`, and the `done` gate enforces the floor anyway.

Session-level evidence (which sessions built the galley, and which ran under the ticket) comes from
[local telemetry](telemetry.html) when it is on. Telemetry is not committed, so a clone has no record of which
engines built a galley. At `low` and `medium` the gate then trusts the configured build engine. At `high` and
`critical` it refuses, unless a human who knows adds `builders-attested-by: <name>` to the Verdict. An attestation
never overrides a recorded or configured builder.

## Holdout criteria

Set `holdout: true` on a galley when the reviewer keeps extra acceptance criteria the builder cannot see. The
verifier asks for them before starting and judges them at review time.
