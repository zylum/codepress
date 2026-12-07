---
layout: default
title: Costs and budgets
---

{% include nav.html %}

# Costs and budgets

> **Optional layer.** Needs telemetry or cost signals to have anything to judge.

<div class="optional-note">
<strong>Optional.</strong> Budgets and the <code>cost-check</code> gate are opt-in per galley. Costs come from
<a href="telemetry.html">telemetry</a> when you have it, or from cost signals.
</div>

`codepress costs` turns local execution telemetry into cost records and judges galley budgets.

```bash
codepress costs <galley>              # by slug, agent, engine, session and model, each figure with its basis
codepress costs <galley> --markdown   # the ## Cost section for review.md
codepress costs <galley> --json
codepress costs check <galley>        # the cost-check gate; exits 1 on an overrun
codepress costs check --all --dry-run # every galley's budget, report only, writes nothing
```

## Bases are never summed

| Basis | Comes from |
|---|---|
| actual | execution records with native usage, priced from the registry |
| estimated | execution records whose usage was estimated |
| self-reported | `type: cost` signals in slug files (legacy and builder-written), never rewritten |
| missing | no usage, or a model with no price. Amounts are null, never 0 |

Telemetry and signals describe the same work. A galley with priced telemetry is judged on telemetry, and its
signals are listed for comparison. A galley without telemetry is judged on its signals. Within a source, each
slug uses its best basis: actual, then self-reported, then estimated.

A signal with `cost-estimate: 0` and tokens above zero carries the `zero_cost_with_tokens` flag.

## Budgets

- `budget.tokens` counts **input + output** tokens.
- `budget.cost` is money, and **includes** cache reads and cache creation at their own rates.

Each budget is judged on its own measure. A budget that is not set is not checked. Add `cost-check` to a
galley's `verify:` list to enforce it on moves. `codepress check` passes the galley to every gate as
`CODEPRESS_GALLEY`.

## Pricing registry

`.codepress/system/pricing/<provider>.yaml` holds effective-dated, versioned rates per model, in USD per million
tokens: input, output, cache_read, cache_write_5m and cache_write_1h.

- An execution is priced with the version in force on its start date.
- Versions are append-only. To correct a price, add a version.
- Repricing appends a cost record that `supersedes` the old one. The old record and its `pricing_version` stay.
- Telemetry does not record the cache-write TTL, so cache creation is priced at the 5-minute rate. Each cost
  record says so in `data_quality`.

Cost records live in `.codepress/telemetry/costs.jsonl`. They are local, and are pruned after
`retention.costs` days (default 365).
