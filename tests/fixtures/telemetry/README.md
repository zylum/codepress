# Telemetry transcript fixtures (CP04)

Synthetic transcripts in the shape Claude Code wrote on 2026-11-27 (format undocumented; only the
fields `lib/telemetry.py` reads are modelled). Every content position holds a `SENTINEL-` string;
`tests/test_telemetry.sh` fails if any of them reaches a file under the telemetry path or stdout.

| File | Shape |
|---|---|
| `full.jsonl` | 3 messages with full usage; one message split over 2 lines (same id, usage repeated); thinking, tool call, failed tool result, a typed human turn, a command turn, a compaction, an API error line |
| `full/subagents/agent-a1b2.jsonl` (+ `.meta.json`) | a subagent thread with its own usage; meta carries a sentinel description |
| `partial.jsonl` | one message with full usage, one without cache or thinking fields |
| `nousage.jsonl` | user and assistant lines with no usage at all |

Totals for `full.jsonl` (main thread): input 15, output 70, cache-read 300, cache-creation 120, reasoning 12. One typed human turn, one tool call, one tool failure, one compaction, one API error.
