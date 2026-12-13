---
layout: default
title: Publishing and the reference dashboard
---

{% include nav.html %}

# Publishing and the reference dashboard

> **Beta, being removed.** The publishing sender (grant, publish, retry, retract, receipts) will be cut: no destination exists and it carries the most data-exposure risk. Repository sharing and the read model stay.

<div class="optional-note">
<strong>Optional.</strong> Nothing is published unless you enable an adapter, grant it and confirm the send.
</div>

CodePress telemetry is local. Repository sharing (`codepress telemetry share`, see
[observability](observability.html)) writes sanitised aggregates into the repo. **Publishing** sends the same kind of
aggregate to somewhere outside the repo, through an optional **publisher adapter** in
`.codepress/system/adapters/<name>/`. CodePress core names no destination, and nothing in the lifecycle,
telemetry, costs or `status` calls a publisher.

## Commands

| Command | What it does |
|---|---|
| `codepress telemetry publish <adapter>` | **Preview.** Prints the exact body, its `payload_sha256`, the idempotency key and the window, plus any reason it would be denied. Sends nothing. Writes a `previewed` receipt |
| `codepress telemetry publish <adapter> --confirm` | Sends, if every gate passes. Without them: zero requests, each unmet reason listed, exit 1 |
| `codepress telemetry retry <adapter>` | Sends spooled payloads, each exactly once |
| `codepress telemetry grant <adapter> --by NAME` | Records `granted_by`/`granted_on` in `codepress.md` and the audit log |
| `codepress telemetry revoke <adapter> --by NAME` | Clears the grant, sets `enabled: false`, discards the spool (receipts become `revoked`) |
| `codepress telemetry retract <receipt> --by NAME --reason TEXT [--confirm]` | Publishes a retraction record. Published records cannot be deleted from here; see the adapter README |
| `codepress telemetry receipts [<adapter>]` | Lists receipts (latest state per receipt) |

## Gates

A send needs every one of these:

1. `telemetry.publish.<adapter>.enabled: true`.
2. A recorded grant (`granted_by`, `granted_on`).
3. `level: galley` or `level: slug`. `session` is refused; raw sessions and executions are never published.
4. The adapter's own requirements. Each adapter reports what is unmet: credentials, destination, data
   classification, endpoint.

## What is sent

- **Only completed UTC days.** The window runs cumulatively from the first dated execution to yesterday.
- **The same allow-listed aggregate as repository sharing.** Counts and sums per galley (or galley and slug).
- **Fields.** `fields` is intersected with the shareable set, and `redact` removes keys at every depth.
- **No free text.** Titles, descriptions and findings text are left out unless `include-free-text: true`.
  Anything else that is not id-like is refused.
- **The hash.** The body embeds `payload_sha256`, the sha256 of the canonical JSON payload, so a
  destination can be read back and compared.

## Receipts, idempotency and spooling

Receipts are kept in `.codepress/telemetry/receipts/<adapter>.jsonl` and are never pruned. They hold metadata only:

- adapter and destination
- record id
- time and status
- payload hash and idempotency key
- window

They never hold payload content.

The receipt statuses:

| Status | Meaning |
|---|---|
| `previewed` | Preview only; nothing was sent |
| `spooled` | Destination unavailable (refused, timeout, 5xx). The body waits in `outbox/<adapter>/`, one file per window |
| `sent` | Delivered |
| `confirmed` | Read back and matched. A re-run of an already-sent window, or a duplicate answer with the same hash |
| `conflict` | The destination already holds a different payload for that window. Nothing is overwritten; exit 1 |
| `failed` | Rejected (4xx). Nothing is spooled; exit 1 |
| `revoked` | Spool discarded by a revoke |
| `retracted` | A retraction was published |

A non-terminal receipt (`spooled`, `sent`, `conflict`, `failed`) holds its window's telemetry from retention
pruning until it is confirmed.

## Publisher adapter contract (10)

`adapter.json` names the module:

```json
"publish": {"module": "publisher.py", "contract": 10}
```

The module provides:

```
requirements(cfg, env) -> [reason, ...]
render(payload, ctx, cfg) -> str                  # the exact body; must embed ctx["payload_sha256"]
destination(cfg) -> str                           # content-free, for receipts
available(cfg, env) -> bool                       # pre-flight
send(body, ctx, cfg, env) -> {"status": "sent|confirmed|conflict|unavailable|failed", "record_id", "reason"}
```

`ctx["readback_only"]` asks `send` only to confirm an already-sent window. Credentials are read from the
environment variable the config names, at send time only, and are never written anywhere.

## Reference dashboard

`codepress dashboard` serves one read-only page on `127.0.0.1:8765` (`--port`). `--render` prints the HTML
and `--from FILE` renders a saved `observe --json` envelope.

The page reads only the read model and has five views:

- delivery
- agent execution
- economics
- quality
- intelligence

It drills down Portfolio → Galley → Slug → Execution → Evidence by anchor.

Missing values show as "—", never 0. Partial sections, incomplete coverage, data-quality notes, filters, an
old `generated` time and stalled galleys are each stated in a banner.

The page opens with a "Needs you" panel (the `codepress inbox` cards, with the command to run; click it to select). It is not shown for `--from FILE`. The panel never approves anything.

It is optional. Deleting `lib/dashboard.py` changes no other command, and `codepress dashboard` then says it
is not installed.
