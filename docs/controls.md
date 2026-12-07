---
layout: default
title: Execution controls
---

{% include nav.html %}

# Execution controls

> **Optional layer.** Workflow enforcement and guardrails for agents, not security isolation: it guides and checks an agent, it does not contain one. Commands that write outside the project are not yet guarded.

<div class="optional-note">
<strong>Optional.</strong> The guard runs only when an engine adapter's hooks call it (for example the
<a href="claude-code.html">Claude Code adapter</a>). Without one, gates and lint still apply.
</div>

`codepress guard` turns CodePress policy into deterministic checks on agent tool calls. An engine adapter's
hooks call it before each tool call. It never uses model judgement, and it **fails closed**.

Native engine permissions are still the first line of control: allow, ask and deny rules in the engine's
settings. The guard adds what static rules can't express, namely the active slug's scope, risk, autonomy and
token budget.

## Policy

The first rule that matches decides.

| # | Rule | Decision |
|---|---|---|
| 1 | A write outside the project, or to a `controls.protected` path | deny |
| 2 | A shell command that writes to a protected path | deny |
| 3 | A write outside the active slug's `paths:` | deny |
| 4 | Slug `autonomy: stop`: any write or shell call | ask |
| 5 | A shell command in `controls.approve-commands`. For risk `high`/`critical` or `security_sensitive` slugs, `approve-commands-high` also applies | ask |
| 6 | The active slug is at or over `controls.budget.stop` % of `budget.tokens` | `at-stop`: ask or block (deny) |

At `controls.budget.warn` % the guard warns once per session.

At a budget stop with `at-stop: ask`, approving one prompt covers that slug for the rest of the session. The guard
asks again at each further `ask-step` %, if the slug's budget changes, or in another session. A prompt counts as
approved only when the call that raised it then ran successfully, so a denied prompt never unlocks the next one.
If telemetry capture is off, or the engine sends no call id, it asks every time. The limit is the **slug's**
`budget.tokens`; raising the galley's budget does not change it.

- **Shell commands** are parsed with their quotes: a `;`, `|` or `>` inside quotes is text, not a separator. Writes
  are found in redirects and in the operands of commands that change files, including inside `bash -c`, `eval`,
  `$(…)`, backticks, `find -exec`/`-delete`, and through simple variables (`f=.env; rm $f`). Inline interpreter code
  (`python -c`) that looks like it writes is denied if it mentions a protected path. A command that cannot be
  parsed at all is still denied if it mentions a protected path. It is a guardrail, not a sandbox: `cd` and
  variables set elsewhere are not followed.
- **Pushes** are checked separately, by the [pre-push leak check](safe-push.html).
- **Reads** are not checked.
- **Scope:** a slug without `paths:` has no scope limit. The slug's own galley folder and `knowledge/` are
  always writable.
- **Protected paths** are the defaults below, plus anything in `controls.protected`, plus the engine adapter's
  own control files (its settings and hook scripts, so an agent can't switch the guard off). Configuration can
  add protected paths, never remove them.

## Configuration

This is the `controls:` block in `codepress.md`. With no block, these defaults apply.

```yaml
controls:
  guard: on                  # off disables the guard
  timeout: 5                 # seconds; on timeout the call is denied
  protected: [.git/**, .env, .env.*, .codepress/telemetry/**]
  approve-commands: [git push, git reset --hard, git clean, rm -rf, codepress galley approve, codepress galley move]
  approve-commands-high: [git commit, git merge, git rebase, git tag]
  budget:
    warn: 80                 # % of the slug's budget.tokens (input + output)
    stop: 100
    at-stop: ask             # ask | block
    ask-step: 20             # with ask: ask again each further 20% over the stop
```

## Fail closed

The guard denies every tool call the adapter doesn't declare read-only when any of these happens:

- `codepress.md` is missing;
- the `controls:` block can't be read;
- the guard crashes or times out;
- the CLI can't be found, in which case the hook exits 2.

To recover, fix the cause, or set `controls: guard: off`.

## Overrides

A human can lift one deny or ask for one operation:

```bash
codepress guard override --path docs/readme.md --by "<you>" --reason "<why>"
codepress guard override --command-sha <sha from the deny message> --by "<you>" --reason "<why>"
```

- `--by` and `--reason` are required.
- An override expires after `--minutes` (default 30).
- It is used up by the first matching operation.
- A budget stop can't be overridden this way. Approve the prompt, or raise the slug's budget.

## Audit trail

Every deny, ask, budget warning, override and override use is appended to `<telemetry>/audit.jsonl`. This is
local and metadata only. An entry holds the rule, the tool, a project-relative path or the sha256 of a
command, and the galley, slug, session and engine. It never holds the command text or any tool input. Read it
with `codepress guard audit`.

## Compaction checkpoints

- Before the context is compacted, `codepress guard checkpoint` writes `<telemetry>/checkpoint.json`. It holds
  the galley, slug, engine, agent and last activity, with no content.
- When the same session starts again after compaction, telemetry restores that attribution, even if the
  active slug has changed meanwhile.
