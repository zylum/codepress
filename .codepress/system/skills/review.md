# Skill: Review

Galley-close — capture learning before marking done.

```
Signals → Patterns → Knowledge
```

Every Galley must leave the system smarter. Shipping without review is debt.

---

## When to use
When all Slugs in a Galley are settled (`closed` or `dropped`), the Galley is `verifying`, and
verification gates pass.

---

## Steps

### 1. Gather Signals

Read every Slug file in `product/galleys/{id}/slugs/` and collect all bullets from each `## Signals` block.

Then scan the git log for rework since the galley started:
```
git log --oneline --since="{galley-created-date}" | grep "^rework:"
```
Add any rework entries as additional signals.

Write everything into `product/galleys/{id}/review.md` under **Signals** and **Surprises** — no recall from memory, the Slug files are the source of truth.

### 1b. Aggregate cost

Run `codepress costs {id} --markdown` and paste its output as the `## Cost` section of `review.md`. It prices
execution telemetry with the versioned registry (`system/pricing/`), reads `type: cost` signals, keeps each
basis (actual, estimated, self-reported, missing) separate, and flags `zero_cost_with_tokens`.

Without the CLI, fall back to the manual route: read every Slug file in `product/galleys/{id}/slugs/` for
`type: cost` YAML blocks and sum `tokens-in`, `tokens-out`, and `cost-estimate` across all slugs.

Read the Galley frontmatter `budget.tokens` and `budget.cost`. Compute variance:

```
tokens: {actual} / {budget} ({variance}%)
cost:   {actual} / {budget} ({variance}%)
```

If actual > budget, flag the overrun in `review.md` under a **Cost** section:

```markdown
## Cost
| Metric | Budget | Actual | Variance |
|---|---|---|---|
| Tokens | {budget} | {actual} | {variance}% |
| Cost | {budget} | {actual} | {variance}% |
| Most expensive slug | {slug-id} | {cost} | |

### Per-slug breakdown
| Slug | Model | Tokens-in | Tokens-out | Cost |
|---|---|---|---|---|
```

If no cost signals exist, write: "No cost signals captured — FinOps not active for this galley." and proceed.

Propose cost Patterns when a slug-type consistently costs more or less than others (e.g. "documentation slugs average 1/5 the tokens of backend slugs").

### 2. Draft Pattern candidates — human approves

A Signal is a Pattern candidate when:
- It appears in 2+ Galleys independently, **or**
- It is immediately generalizable and saves significant future effort

Check `knowledge/patterns/` — update an existing Pattern rather than duplicate.

Write your draft candidates into `review.md` under **Pattern candidates**. Mark each:
- `[ ] proposed` — needs human approval before graduating to `knowledge/patterns/`

Do not force it. A Signal that doesn't graduate stays in `knowledge/signals/` and is still valuable.

**Structured route (governed).** Record review findings in `review.md` under `## Findings`
(`schema/finding.schema.yaml`), and give structured signals a `category:`. Then run
`codepress pattern analyse`: anything recurring in 2+ galleys becomes a candidate in
`knowledge/patterns/cand-*.md` with `status: proposed` and provenance links. Learning-loop categories
become `kind: pattern`; cost, productivity, autonomy, agent-behaviour and human-intervention become
`kind: optimisation` recommendations. The lifecycle is:

- `codepress pattern approve <id> --by <name>` — human approval. It signs any `## Change` block.
- `codepress pattern adopt <id>` — applies the signed change as a new version, keeps the previous one,
  and records baseline metrics.
- `codepress pattern evaluate <id>` — compares before and after on the same metric definitions once
  later galleys finish.

Nothing changes agent instructions, skills, models, routing, policy, rules or knowledge without this
sequence.

### 3. Write or update Patterns

For each Pattern candidate the human approves, create `knowledge/patterns/{name}.md` or update an existing one.

A good Pattern answers: What problem? What approach? When to use? When not?

### 4. Promote Signals

Every signal worth counting becomes a record: `codepress signal "<what happened>" --class <kind> --galley {id}`
(see `skills/signal.md`). Then run `codepress signal --galley {id}` and give each undecided record an action:
`new-gate`, `pattern` or `accepted-risk`. The `signals_triaged` gate refuses `done` while any is undecided.

If the summary shows a class that **recurred after a fix**, say so in `learned.md`: the earlier fix did not hold,
and repeating it will not either.

### 5. Update Knowledge

| What happened | Where |
|---|---|
| New concept | `knowledge/concepts.md` |
| New term | `knowledge/glossary.md` |
| Architectural decision | `knowledge/decisions/{date}-{name}.md` |
| Capabilities changed | `knowledge/current-state.md` |

A 5-line stub beats an empty file. Update incrementally.

Record each change in `review.md` under **Knowledge updates**.

### 6. Entropy check

Before closing, answer these four questions in `review.md` under **Entropy**:

1. **Did we improve the system, or just deliver a feature?**
   What does the system know now that it didn't before?

2. **What rule did this Galley discover?**
   If you can't name one, you overfitted to the visible spec.

3. **Did we plateau?**
   Same problems, same approaches, no surprises — that is a plateau. Name it if true.

4. **What would make the next galley 20% cheaper?**
   Reference the cost-per-slug data from the Cost section. Which slug type was most expensive? What knowledge, if seeded, would reduce that cost? Missing knowledge, unclear AC, wrong autonomy level — be specific.

If the Galley had `holdout: true`, review the holdout criteria now with the reviewer. Did the builder satisfy the underlying intent, or only the visible spec?

### 7. Emit signal events (only with loop interop)

Skip this step unless the project has `.loop/manifest.yaml`. For each unique signal type captured during this galley (observation, failure, cost), emit a `signal_published` event envelope to `.codepress/loop-events/`.

Read the galley frontmatter for `id`. For each signal found in the slugs' `## Signals` blocks and in the `review.md` **Signals** section:

Append to `.codepress/loop-events/{YYYY-MM-DD}.jsonl`:
```
{"id":"<uuid>","type":"signal_published","source_system":"codepress","source_loop":"<galley-id>","ts":"<ISO-8601>","payload":{"id":"<uuid>","source_system":"codepress","source_loop":"<galley-id>","name":"<signal-name>","term":"<canonical-term from manifest>","value":"<aggregated-value>","unit":"<unit from manifest>","ts":"<ISO-8601>","pointer":"<galley-path>","consumers":null},"pointer":null}
```

For failure signals found, also emit `failure_logged` envelopes.

### 8. Evidence and `learned.md`

- Fill `## Evidence` in `review.md` with the proof: commits, test runs, documents, datasets, links or decisions —
  what you observed, not what you intended. (`done` requires it.)
- Write `learned.md` from `templates/learned.md`: what worked, what surprised us, what we would change, and the
  signals with what became of each. (`done` requires it.)
- Each failure record names what caught it, what **should** have caught it, and its `action`. A pattern that is
  not a gate does not stop the failure.

### 9. Close

- The verifier engine writes `## Verdict` (see `skills/verify.md`) — never the builder.
- `codepress galley move {name} done` — gates: `evidence`, `independent_review`, `signals_triaged`, `learned_md`,
  `ac_check`.
  Do not edit the status by hand; the move is where the gates run.
- `codepress lint` passes
- Commit: `galley:{name} done`

---

## review.md structure

```markdown
## Signals
- [raw observations aggregated from Slug Signals blocks]

## Evidence
- [commits, test runs, links — the proof]

## Surprises
- [what didn't match expectations]

## Pattern candidates
- [ ] proposed: [signals seen in 2+ galleys or immediately generalizable — agent drafts, human approves]

## Knowledge updates
- [what changed in current-state / concepts / decisions]

## Entropy
- Did we improve the system or just deliver a feature?
- Rule discovered:
- Plateau detected: yes / no
- What would make the next galley 20% cheaper:
- Holdout verdict (if holdout: true): did builder satisfy underlying intent?
```
