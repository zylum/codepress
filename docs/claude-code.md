---
layout: default
title: Claude Code
---

{% include nav.html %}

# Using CodePress with Claude Code

> **Optional layer.** Switch it on per project with `codepress adapter install claude-code`. The core works without it.

<div class="optional-note">
<strong>Optional.</strong> CodePress works with any agent, and nothing in core depends on this adapter. Skip this
page unless you use Claude Code.
</div>

The Claude Code adapter adds Claude Code's native features on top of the same CLI and artefacts. It does not
change `engines:` in `codepress.md`, so OpenCode stays the default build engine unless you choose otherwise.

## Install

On a project created by `codepress init` (or upgraded to v0.5.0+):

```bash
codepress adapter install claude-code
```

This writes:

- `.claude/skills/`: `/shape /split /build /verify /learn /signal /status`, each routing to the procedure in
  `.codepress/system/skills/`.
- `.claude/agents/`: the six specialist agents that `codepress route` assigns (product-analyst,
  solution-architect, implementation-engineer, test-engineer, security-reviewer, knowledge-engineer).
- `.claude/commands/`: compatibility wrappers for older Claude Code versions.
- `.claude/rules/codepress-artefacts.md`: loaded when Claude edits `.codepress/**`.
- `.claude/hooks/codepress/`: hook scripts for SessionStart, UserPromptSubmit, PreToolUse, PostToolUse,
  Stop, PreCompact and SessionEnd, plus the status line.
- `.claude/settings.json`, merged into any existing file. It adds the hooks, conservative permissions
  (`.env` reads denied, force-push denied, `git push` and `galley approve` ask first) and the status line.
  Your own entries are kept.
- `CLAUDE.md`, only if you have none. It imports `.codepress/system/AGENTS.md`.

Commit `.claude/` and `CLAUDE.md` so every clone gets the same setup. Nothing is machine-specific. Hook and
status-line commands are relative to `$CLAUDE_PROJECT_DIR`, and the scripts find the CLI through
`$CODEPRESS_BIN`, then `codepress` on `PATH`, then `./codepress`.

Claude Code asks you to trust the folder before it applies a committed `permissions.allow`. Deny and ask rules
apply immediately.

## Upgrade

```bash
codepress upgrade                       # updates .codepress/system/, including the adapter sources
codepress adapter upgrade claude-code   # applies them to .claude/
codepress adapter status claude-code    # shows edited, missing or out-of-date files
```

The install record `.claude/codepress-adapter.json` holds a hash of every file the adapter wrote.

- Files you have not touched are updated.
- Files you edited are kept and reported.
- Files that existed before install are never overwritten.
- In `settings.json`, only the adapter's own previous entries are replaced.
- `--dry-run` shows what would change.

## The status line

`codepress statusline` prints the active galley and slug. The adapter adds the model and context use from
Claude Code:

```
CodePress · ai-dlc-engineering-os [building] · cp01-claude-code-integration [building] · Opus · ctx 34%
```

## MCP

No MCP server is installed or enabled. `mcp.example.json` in the adapter directory shows the `.mcp.json`
format if you want to add one.

## Telemetry

Five of the hooks record local-first telemetry (see [Telemetry](telemetry.html)), and the adapter supplies the
transcript reader for Claude Code sessions. They store metadata only, keep it in `.codepress/telemetry/` (out of
git), and recording never blocks or prints. To turn this off, set `telemetry: capture: off` in `codepress.md`.

## Choosing Claude Code as the engine

The project default (`engines.build` in `codepress.md`) does not change. To build with Claude Code, opt in
for one galley with `engines: {build: claude}` in its frontmatter, or for one slug with `engine: claude`.
`codepress route <galley>` shows the engine, agents and models each slug resolves to. `codepress verify
<galley>` hands verification to `engines.verifier` in a fresh session. With this adapter installed,
`codepress verify <galley> --run` dispatches the verifier through `claude -p` when the verifier engine is `claude`.
See [Verification](engines.html) for the independence each risk level needs.

## Execution controls

The adapter connects Claude Code to [`codepress guard`](controls.html):

| Hook | Effect |
|---|---|
| PreToolUse | Denies or asks, by policy. It never allows, so native permissions still apply. It blocks the call when the CLI is missing |
| UserPromptSubmit | Shows a message when the slug's token budget reaches the warn or stop threshold. The prompt is never read |
| PreCompact | Writes a content-free checkpoint |
| SessionStart | After compaction, restores the checkpoint's galley and slug |

To turn the guard off, set `controls: guard: off` in `codepress.md`. After upgrading from an older version, run
`codepress adapter upgrade claude-code` to get these hooks.

## Task context: `codepress context`

```bash
codepress context <galley> <slug>          # Markdown manifest
codepress context <galley> <slug> --json   # same, for tools
codepress context <galley> <slug> --max-optional 3
```

A slug is a self-contained task for a fresh agent. `context` prints what that agent should load, as **references,
not contents**: path, kind, estimated tokens and why. It loads nothing itself.

- **Mandatory:** the slug, its galley, the `## Evidence` of slugs it depends on, and knowledge it names
  explicitly (a `knowledge/...` path or a `[[wikilink]]`).
- **Optional:** decisions, patterns and concepts matched by keyword (slug id, galley, domain, purpose against
  file names, titles and `tags`/`domain` frontmatter), signals of the same galley, `current-state.md`, the build
  procedure and the DoD. Matches are capped by `--max-optional` (default 5), best score first.
- Also carried: constraints, acceptance lines, test files and the write scope (`paths:`).
- Deterministic: the same files give byte-identical output. Token figures are `bytes / 4` **estimates**, and the
  manifest includes the size of the generic reading order it replaces, for comparison.

To make knowledge discoverable, name it from the slug's `## Context`, or give it `tags:` in its frontmatter.

## Inbox: what needs you

```bash
codepress inbox            # cards: what is asked, the acceptance criteria, the exact command
codepress inbox --json     # same, for tools
codepress inbox --count    # just the number
```

It lists the galleys waiting on a human (an unapproved shape, a `confirm` or `stop` slug, verification) using the
lifecycle's own "who acts next" rule. It is read-only: approving is still `codepress galley approve`, which Claude
Code asks you to allow first.

Three ways it reaches you, so it works where the status line does not render (such as Claude Desktop):

- `/inbox` shows the cards in the chat and runs the action you pick.
- The SessionStart hook tells Claude when something needs you, so it raises it at the start of a session.
- The status line adds `⚑ N need you`.
