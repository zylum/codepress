---
layout: default
title: Observability
---

{% include nav.html %}

# Observability: the read model

> **Beta.** Works and is tested, but gets no new work until the core is proven. The format may change.

<div class="optional-note">
<strong>Optional.</strong> The read model is for dashboards and other tools. You do not need it to deliver galleys.
</div>

`codepress observe --json` is CodePress's one machine interface for delivery, cost, quality and learning
data. Dashboards, feeds and other tools should read it, not CodePress's files. The format is **v1**, defined
by [`schema/observe.schema.json`](https://github.com/zylum/codepress/blob/main/.codepress/system/schema/observe.schema.json).
A sample envelope lives at
[`tests/fixtures/observe-v1.json`](https://github.com/zylum/codepress/blob/main/tests/fixtures/observe-v1.json), and a
reference consumer at
[`docs/examples/observe_consumer.py`](https://github.com/zylum/codepress/blob/main/docs/examples/observe_consumer.py).

```bash
codepress observe --json                       # instance scope: this checkout, artefacts + local telemetry
codepress observe --json --scope repository    # what every instance shared to the repository
codepress observe --json --scope published     # preview of exactly what publishing would send
codepress observe --json --galley <g> --since 2026-11-01 --section costs
codepress signals --json                       # = --section signals
codepress reviews --json                       # = --section findings --section verification
codepress costs <galley> --json                # the cost engine's full per-galley report
```

All of these are read-only. They never change the working tree.

## Envelope

| Field | Meaning |
|---|---|
| `schema_version` | `1`. Adding a field keeps the version. Removing or renaming one bumps it |
| `scope` | `instance`, `repository` or `published` |
| `coverage` | `complete`, `instances_expected`, `instances_present` and `missing` (instance ids) |
| `data_quality` | Plain-language notes on what is missing or approximate |
| `data` | The sections below. With `--section`, only those |

**Unknown values are `null`, never `0`.** `0` means observed and none. Every aggregate carries `sources[]`.
Each entry is either a project-relative path, optionally with `#<id>` (for example
`.codepress/product/galleys/g/review.md#F1`), or a telemetry record as `executions.jsonl#<execution_id>` or
`verifications.jsonl#<ticket>`.

## Sections (instance scope)

`galleys` (the fields of `status --json --galleys`), `slugs`, `dependencies`, `pending`, `executions`
(counts by `usage_source`, token quota), `costs` (bases kept apart, as in `codepress costs`), `verification`,
`findings`, `signals`, `patterns`, `knowledge`, `loops` (`delivery`, `learning`, `optimisation`) and `metrics`.

### Metrics

Each metric is `{id, formula, value, basis, sources}`. `value` is null when there is no data, and `basis`
says why.

| id | Formula |
|---|---|
| `cost_per_verified_galley` | sum(actual cost of done galleys) / count(done galleys with actual cost) |
| `first_pass_verification_rate` | done galleys verified on their first ticket / done galleys with tickets |
| `rework_rate` | findings with category `rework` or a rework cost / closed slugs |
| `average_cycle_time_days` | mean(last activity − created) over done galleys |
| `human_intervention_rate` | human interventions / executions (typed user turns; approximate) |
| `quality_adjusted_cost_trend` | per done galley: actual cost × (1 + findings). Null until there are 2+ galleys |

Token totals are detail, not headline metrics.

## Scopes and sharing

- **instance.** Local detail. Nothing leaves the machine.
- **repository.**
  - `codepress telemetry share` writes `<telemetry>/shared/<instance-id>.json`. The share holds only
    allow-listed, aggregated, redacted fields: counts, sums and ids, never free text or session detail.
  - `shared/` is the one telemetry folder that is committed. Each share overwrites the instance's file. Git
    history keeps earlier versions, so an aggregate once committed stays in history.
  - Coverage is judged against `telemetry.repository.instances`. A missing instance is named, its galleys are
    marked `partial`, and coverage is never complete while the expected set is unknown.
- **published.** A preview of the payload the enabled publish adapter's policy would send (see [publishing](publishing.html)). Nothing is
  transmitted by `observe`.

```yaml
telemetry:
  repository:
    share: aggregates        # off (default) | aggregates
    path: shared
    level: galley            # galley | slug
    instances: [a1b2c3d4e5f60718, 0f1e2d3c4b5a6978]   # expected instance ids
    fields: [galley_id, slug_id, tokens, cost, executions, verification, findings]
    redact: [session_id, execution_id]
```

## Pending actions

`status`, `status --json`, `run` and `watch` are unchanged by default (`cli.pending-actions: legacy`). Opt in
to see every action with its type, priority and whether a human is needed:

```yaml
cli:
  pending-actions: all       # legacy (default) | all
```

With `all`, `status --json` prints one `action|target|description|type|priority|needs_human` line per action.
`run` reads the extra fields and stays compatible with three-field lines.
