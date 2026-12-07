# Skill: Signal

Quick-capture an observation mid-session without running a full review.

---

## Capture (default)

One command, one record:

```bash
codepress signal "<what happened, in one sentence>" --class <kind-of-failure>
```

It writes a structured record to `knowledge/signals/` (schema: `schema/signal.schema.yaml`) and fills in the date,
an id, and the galley and slug being worked on. Name a `--class` (kebab-case, e.g. `silent-failure`,
`stale-state`, `format-drift`, `timezone`) so recurrences are counted. Optional: `--category`, `--caught-by`,
`--should-have-been-caught-by`, `--action`.

If the class was seen before and marked fixed, the command says the fix did not hold. Read the earlier record
before repeating its fix.

Capture works for any kind of delivery: a broken test, a source that turned out unreliable, an assumption a
client corrected, a step that took far longer than planned.

## Decide what it turns into

A new record has `action: undecided`. Before the galley closes, give each one an action (the `signals_triaged`
gate refuses `verifying → done` otherwise):

| Action | Means | Then |
|---|---|---|
| `new-gate` | a mechanical check would catch it next time | add the check; set `status: resolved`, `resolved_by: <check>` |
| `pattern` | a lesson for people and agents | write or update `knowledge/patterns/`; `resolved_by: <pattern file>` |
| `accepted-risk` | knowingly not acted on | add `risk_note:` saying why |

`codepress signal` with no text shows what was learned, which fixes held, which recurred and what still needs a
decision. A new galley prints the same lessons when it is created, so shaping starts from them.

Keep the slug's `## Signals` bullets too: they are the narrative; the records are what gets counted.

---

## Cost signal

When capturing token usage and cost for a slug during delivery, use the structured cost format. Append to the slug's `## Signals` block or create a file in `knowledge/signals/`:

```yaml
---
type: cost
slug: <slug-id>
tokens-in: <integer>
tokens-out: <integer>
model: <model-name>
cost-estimate: <float>
source: <self-reported | wrapper | estimated | native>
# optional (CP05):
cache-read: <integer>
cache-creation: <integer>
pricing-version: <e.g. anthropic-2026-11-03>
---
```

Fields:

| Field | Required | Description |
|---|---|---|
| `slug` | yes | The slug ID this cost entry covers |
| `tokens-in` | yes | Input/prompt token count |
| `tokens-out` | yes | Output/completion token count |
| `model` | yes | Model used (e.g. `claude-sonnet-4-20250514`) |
| `cost-estimate` | yes | Estimated USD cost |
| `source` | yes | How the data was captured: `self-reported` (builder estimate), `wrapper` (provider API wrapper), `estimated` (best guess without exact counts) |

| `cache-read` | no | Cache-read input tokens. Billed in money, not in the token quota |
| `cache-creation` | no | Cache-creation input tokens. Billed in money, not in the token quota |
| `pricing-version` | no | The `pricing_version` from `system/pricing/<provider>.yaml` the cost was priced with |

`source: native` means the figures were taken from execution telemetry (`codepress costs <galley>`).

Self-reported is the default. If exact counts are unavailable, estimate and set `source: estimated`.

Cost signals feed the `cost-check` verify gate (`codepress costs check <galley>`). When the galley has
execution telemetry, the gate judges the telemetry and lists signals for comparison only — the two describe
the same work and are never summed. Without telemetry, signals are the budget's only input. Signals are never
rewritten; one with `cost-estimate: 0` and tokens above zero is flagged `zero_cost_with_tokens`.
`budget.tokens` counts input + output only; `budget.cost` includes cache reads and creation at their rates.

If the project uses loop interop (`.loop/manifest.yaml`), also emit a `signal_published` event envelope to the
loop-events outbox:

Read `product/galleys/{active-galley}/galley.md` frontmatter for `id` if available.

Append to `.codepress/loop-events/{YYYY-MM-DD}.jsonl`:
```
{"id":"<uuid>","type":"signal_published","source_system":"codepress","source_loop":"<galley-id or null>","ts":"<ISO-8601>","payload":{"id":"<uuid>","source_system":"codepress","source_loop":"<galley-id or null>","name":"tokens_per_galley","term":"cost","value":<cost-estimate>,"unit":"currency","ts":"<ISO-8601>","pointer":"<slug-path>","consumers":null},"pointer":null}
```

---

**Invoke:** `/signal <observation>` — or pass the text directly when calling this skill.
