---
layout: default
title: Evaluation
---

{% include nav.html %}

# Evaluation

> **Beta.** Works and is tested, but gets no new work until the core is proven.

<div class="optional-note">
<strong>Optional.</strong> Nothing in the lifecycle requires benchmarks or <code>codepress eval</code>.
</div>

`codepress eval` checks that a change to how you deliver (engine, agents, models, rules) helps rather than
just adds tooling. It scores attempts at fixed **benchmarks** and compares configurations only like for like.

```bash
codepress eval run --bench tests/fixtures/bench/bug-fix --galley my-attempt --config opus-solo
codepress eval compare --bench bug-fix --config opus-solo --config sonnet-routed
codepress eval list
```

## Benchmarks

A benchmark is a small shaped galley spec in `tests/fixtures/bench/<kind>/galley.md`. There is one for each of:

- simple feature
- multi-file feature
- architecture
- API
- security-sensitive change
- bug fix
- documentation
- refactor

Its identity is the sha256 of the spec, so editing a spec starts a new benchmark.

## The eval record

`eval run` reads the attempt galley through the read model (`observe`) and its verify gates
(`codepress check`). It appends one `eval` record to `.codepress/telemetry/evals.jsonl`
(`schema/execution.schema.yaml`):

| Dimension | From |
|---|---|
| correctness | `codepress check <galley>` exit status (`--no-gates` leaves it null) |
| acceptance | ticked / total ACs, galley and slugs |
| verification | the review Verdict and verification tickets |
| findings | structured findings by severity |
| cost | tokens (input+output), amount, and its basis (actual, self-reported or estimated; missing → null) |
| cycle time | created → last activity, in days |
| rework | findings with category `rework` or a rework cost |
| interventions | human interventions counted in telemetry |

An unknown value is null, never 0, and the record's `data_quality` says why.

## Comparing

`eval compare` puts the latest record for each configuration side by side, with each one's data-quality notes.

It refuses to compare:

- records made against different benchmark specs;
- fewer than two distinct configurations;
- a configuration that has no record.

## The optimisation loop

`.loop/manifest.yaml` declares the `optimisation` loop, Evaluate → Change → Measure → Adopt, and its signals
`quality_adjusted_cost` and `eval_acceptance_ratio`.

Adoption stays governed, through the same commands as the learning loop:

```bash
codepress pattern approve <id> --by NAME
codepress pattern adopt <id>
codepress pattern evaluate <id>
```
