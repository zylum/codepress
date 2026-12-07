---
layout: default
title: Telemetry
---

{% include nav.html %}

# Execution telemetry

> **Optional layer.** Local-only, and off unless an adapter records events. The core works without it.

<div class="optional-note">
<strong>Optional.</strong> Telemetry needs an engine whose hooks call it (for example the
<a href="claude-code.html">Claude Code adapter</a>), or usage reported by hand. Without either, nothing is
recorded. Set <code>telemetry: capture: off</code> to write nothing at all.
</div>

CodePress records what each execution cost and did: sessions, tokens, tool calls, compactions. It attributes
each execution to the galley and slug it served. Telemetry is **local-first**: records stay on this machine,
under `.codepress/telemetry/`, which is kept out of git. Nothing is shared or sent anywhere unless a later,
separate setting says so.

## What is recorded, and what never is

| Recorded (metadata) | Never recorded |
|---|---|
| Session id, event name, timestamps | Prompts, messages, replies, thinking |
| Galley and slug, and how they were resolved | Tool arguments, tool output, file contents, diffs |
| Engine, provider, model, agent role | Environment variables, secrets, working directory |
| Token counts per category (input, output, cache read, cache creation, reasoning) | Anything not listed in `schema/execution.schema.yaml` |
| Counts: messages, tool calls, tool failures, typed human turns, compactions, API errors | |

Every write goes through one function. It refuses any key that the schema doesn't list, and any key on the
**never-persist floor**, at any depth. Config can add names to the floor (`telemetry.never-persist`) but can
never remove them.

A value that could not be observed is `null`, never `0`. Each execution says where its numbers came from:
`usage_source: native` (read from the engine's own record), `estimated` (reported by the engine), or
`missing`. A `data_quality` list says what is incomplete.

## How it is captured

1. Engine hooks call `codepress telemetry event <HookEvent> --engine <engine>` with the hook's JSON on stdin.
   Only allow-listed fields are read from that JSON. The command never fails and never prints.
2. On turn end, compaction and session end, `ingest` reads the engine's transcript **in memory**, using the
   transcript reader that the engine's adapter declares (see `system/adapters/README.md`). It keeps only the
   metadata above. Facts are de-duplicated by `(session, fact, key)`, so for usage the key is the message id.
3. Executions are rebuilt from that ledger: one per session, thread, galley and slug. `execution_id` is a stable
   hash, so re-ingesting gives the same ids.

An engine with no transcript reader can still report usage:
`codepress telemetry event Estimate --engine <e> --session <id> --input-tokens N --output-tokens N`.

## Work context

An execution is attributed to the first of these that gives an answer:

1. `CODEPRESS_GALLEY` / `CODEPRESS_SLUG` in the environment.
2. The explicit context set by `codepress telemetry context --galley G --slug S`.
3. At session start, the checkpoint the same session saved before compaction, otherwise the building galley's
   active slug.
4. The git branch name.
5. Otherwise, `unattributed`.

## Commands

```bash
codepress telemetry event <HookEvent> --engine <e> [--session S]   # called by hooks; never fails or prints
codepress telemetry list [--json] [--galley G] [--slug S] [--session S]
codepress telemetry context [--galley G --slug S | --clear]
codepress telemetry ingest [--session S]
codepress telemetry prune
codepress telemetry purge [--galley G] [--before YYYY-MM-DD]
```

Two opt-in extensions send aggregates further: `codepress telemetry share` commits them to the repository (see
[Observability](observability.html)), and `codepress telemetry publish` and its companions send them outside it
(see [Publishing](publishing.html)).

## Configuration

Every key is optional. An absent block means local capture with the defaults below.

```yaml
telemetry:
  capture: local            # off | local — off writes nothing at all
  path: .codepress/telemetry
  retention:                # days
    events: 30
    executions: 180
    costs: 365
    audit: 365
    receipts: forever
  never-persist: []         # extra names to refuse; the floor always applies
```

## Retention and deletion

`prune` removes records older than their retention period. `purge` removes a galley's records or everything
before a date. Both of them:

- **Hold** records of a galley that is not done, records referenced by an open override or waiver, and records
  inside the window of a receipt that is not yet confirmed. Held records are reported as held.
- Never touch receipts.
- Write a content-free entry to `audit.jsonl`: the action, the counts, the galley or date, and nothing else.

## Where telemetry is used

- `codepress verify` records each ticket, and the `done` gate uses the sessions recorded under it as evidence
  of a fresh, independent verification. See [Verification](engines.html).
- `codepress costs` prices executions and judges budgets. See [Costs and budgets](costs.html).
- `codepress guard` compares token use with the slug's budget, and keeps its audit trail here. See
  [Execution controls](controls.html).
- `codepress observe`, the dashboard and `codepress eval` report on these records. See
  [Observability](observability.html) and [Evaluation](evaluation.html).
- `codepress pattern adopt` and `evaluate` read token counts per slug from these records for their before-and-after
  metrics. Without telemetry those metrics are null and flagged as incomplete. See
  [Learning loop](learning.html).
