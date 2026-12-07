---
layout: default
title: Learning loop
---

{% include nav.html %}

# The learning loop

```
Signal ──► decision ──► gate or pattern ──► knowledge
```

Every galley leaves observations behind. Each one is decided: it becomes a check that will catch it next time, a
pattern that changes how people and agents work, or a risk you knowingly accept. When a failure comes back after
it was marked fixed, CodePress tells you. The core needs only the `codepress signal` command and markdown. The
**governed route** (`codepress pattern`, beta) adds counting across galleys and approval steps.

## 1. Capture signals while you work

When something surprises you, capture it straight away, in one command:

```bash
codepress signal "Dates in the export were parsed in local time" --class timezone
```

```text
✓ Signal sig-2026-12-06-b captured: .codepress/knowledge/signals/2026-12-06-dates-in-the-export-were-parsed.md
  from: galley export-csv, slug s2-format
  ⚠ Seen before and marked fixed, so that fix did not hold:
    sig-2026-11-02-a — Report dates shifted by an hour (resolved by tests/dates.sh::utc_only)
  Decide its action before the galley closes: new-gate, pattern or accepted-risk.
```

The record lands in `.codepress/knowledge/signals/` with the date, an id, and the galley and slug being worked on
(from `CODEPRESS_GALLEY`/`CODEPRESS_SLUG` or the telemetry context; pass `--galley`/`--slug` otherwise). Name a
`--class` (kebab-case: `silent-failure`, `stale-state`, `format-drift`, `unreliable-source`) so recurrences are
counted. Optional flags: `--category`, `--caught-by`, `--should-have-been-caught-by`, `--action`. The fields are
in `schema/signal.schema.yaml`; `codepress lint` checks them.

This works for any kind of delivery: a broken test, a data source that turned out unreliable, an assumption a
client corrected, a step that took three times longer than planned.

Also keep two or three bullets in each slug's `## Signals` block, and copy them into `review.md` at close. They
are the narrative; the records are what gets counted. The `signals_present` gate will not let a galley reach
`verifying` without them.

## 2. Decide what each signal becomes

A new record has `action: undecided`. Before the galley closes, give each one an action:

| Action | Means | Then set |
|---|---|---|
| `new-gate` | a mechanical check would catch it next time | `status: resolved`, `resolved_by: <the check>` |
| `pattern` | a lesson for people and agents | `status: resolved`, `resolved_by: <knowledge/patterns/… file>` |
| `accepted-risk` | knowingly not acted on | `risk_note: <why>` |

The `signals_triaged` gate refuses `verifying → done` while any of the galley's records is `undecided`. A pattern
that isn't also a gate doesn't stop the failure from happening again, so prefer `new-gate` where a check can
catch it.

## 3. See whether the lessons held

```bash
codepress signal                  # everything
codepress signal --galley export-csv
```

```text
Signals: 12 recorded — 3 open, 8 resolved, 1 dropped
Fixes: 7 of 8 resolved signals have not recurred

Needs a decision (new-gate, pattern or accepted-risk):
  sig-2026-12-06-b  Dates in the export were parsed in local time

Recurred after a fix:
  sig-2026-12-06-b  Dates in the export were parsed in local time  (class timezone; earlier: sig-2026-11-02-a)

Most common classes: timezone ×3, stale-state ×2, format-drift ×2
```

"Fixes that have not recurred" is the loop's own measure: a lesson that changes nothing is only documentation.
`codepress lint` reports each recurrence as `N005`. And `codepress galley new` prints the open lessons when a
galley is created, so shaping starts from them.

Cost records (`type: cost`, token counts and model) belong to the optional [costs](costs.html) layer.

## 4. Record findings at review

When a reviewer finds something (a person, an agent or a test), record it in `review.md` under `## Findings` as a
YAML list. This block is optional:

```yaml
- id: F1
  source: agent              # human | agent | test
  reviewer: test-engineer
  severity: medium           # low | medium | high | critical
  category: rework           # cost | quality | security | architecture | rework | productivity |
                             # autonomy | reliability | human-intervention | agent-behaviour
  class: dedupe-missing      # kebab-case, so recurrences can be counted
  slug: s1
  description: Usage was summed per line, not per message.
  evidence: tests/test_telemetry.sh::test_dedupe
  corrected: true
```

Leave `rework_cost` empty if you don't know it. It must never be `0`. Lint checks every entry against
`schema/finding.schema.yaml`: `Q001` for a broken entry, `Q002` for a duplicate id.

## 5. Close the galley: the review skill

At galley close, follow `.codepress/system/skills/review.md`:

- aggregate cost signals against the galley's `budget:`;
- draft **pattern candidates** in `review.md`: signals seen in two or more galleys, or obviously general;
- record knowledge updates: `current-state.md`, `decisions/`, concepts and glossary;
- answer the **entropy check**: *did we improve the system, or just ship a feature? What rule did this galley
  discover? What would make the next one 20% cheaper?*
- write `learned.md`, which `done` requires.

Plain route: a human ticks the candidates they approve, and the agent writes or updates
`knowledge/patterns/<name>.md`. A good pattern answers: what problem, what approach, when to use it, when not to.

## Governed learning (beta)

*Beta: works and is tested, but gets no new work until the core loop above is proven.*

### `codepress pattern`

When findings and structured signals have accumulated over several galleys, let the CLI do the counting:

```bash
codepress pattern findings [--json]          # every finding across galleys
codepress pattern analyse [--min-galleys N] [--dry-run]
codepress pattern list                       # candidates and recommendations by status
codepress pattern approve <id> --by <name>   # human approval; signs the proposed ## Change
codepress pattern reject <id> --by <name> --reason "<why>"
codepress pattern adopt <id>                 # apply the signed change as a new version
codepress pattern evaluate <id>              # before vs after, on the same metric definitions
```

`analyse` turns anything that recurs in two or more galleys (`--min-galleys`, default 2) into a candidate file
in `knowledge/patterns/` with `status: proposed` and links back to its sources. Quality, security, architecture,
rework and reliability become `kind: pattern` lessons. Cost, productivity, autonomy, agent-behaviour and
human-intervention become `kind: optimisation` recommendations: changes to how agents are routed or run.

```
proposed ──approve──► approved ──adopt──► adopted ──evaluate──► evaluated
    └──reject──► rejected
```

- Nothing changes agent instructions, skills, models, routing or knowledge except `adopt`, applied to an
  `approved` file whose proposed change still matches what was approved (by hash).
- `adopt` keeps the previous version and records a baseline, so `evaluate` can compare like with like once later
  galleys finish.
- `evaluate` leaves out signals created before adoption, because they are the evidence and not a recurrence.
  Findings carry no date, so it names any galley whose findings may predate adoption.
- Statuses set by hand, without the approval or adoption record, are a lint error (`K001`).

## Where the loop shows up

| Stage | File | Gate or check |
|---|---|---|
| During build | slug `## Signals` | filled before each `slug:<id> done` commit |
| Close | `review.md` `## Signals` | `signals_present` (to reach `verifying`) |
| Close | `review.md` `## Findings` | lint `Q001` / `Q002` |
| Close | `learned.md` | `learned_md` (to reach `done`) |
| Across galleys | `knowledge/signals/*.md` | lint `N001`–`N004` |
| Across galleys | `knowledge/patterns/*.md` with `kind:` | lint `K001` |
