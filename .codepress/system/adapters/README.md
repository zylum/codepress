# Adapters

CodePress core is tool- and model-agnostic. Anything specific to one agent runtime,
model or automation tool lives here, one file per adapter, and nothing outside this
directory may depend on it.

An adapter is either a markdown file (a description another tool follows) or a directory with an
`adapter.json` that `codepress adapter install|upgrade|status <name>` acts on. `adapter.json` says what to copy
and which JSON to merge; `system/lib/adapter.py` does the work and knows nothing about any tool.

| Adapter | What it covers |
|---|---|
| `hermes.md` | An optional automation agent that replaces `codepress watch` with context-aware execution |
| `claude-code/` | Claude Code native integration — skills, rules, hooks, permissions, status line, transcript reader for telemetry (opt-in; see its README) |

An adapter directory may also give its engine a **transcript reader** for `codepress telemetry`
(see `docs/telemetry.md`):

```json
"telemetry": {"engine": "<engine>", "provider": "<provider>", "transcript_reader": "<file>.py"}
```

The reader module provides `threads(transcript_path) -> [(path, thread, agent_id)]` and
`facts(line) -> [(fact, key, at, model, usage)]`. It returns metadata only, and core re-sanitises
whatever it returns, so a reader cannot widen what is stored.

An adapter directory may also be a **publisher** (contract 10, `"publish": {"module": "publisher.py"}`) for
`codepress telemetry publish` — see `docs/publishing.md`. Core loads it only when that command runs.

A new adapter is a markdown file describing how that tool reads CodePress artefacts,
which skills it follows, and what it must never do (become the source of truth).
`codepress lint` and the lifecycle in `schema/lifecycle.yaml` are the contract every
adapter works against.
