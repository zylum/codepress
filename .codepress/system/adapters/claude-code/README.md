# Adapter: Claude Code

Makes Claude Code a first-class, **opt-in** CodePress execution environment using its native features.
Nothing here changes CodePress core, `engines:` defaults, or any project that does not install it.

```bash
codepress adapter install claude-code    # copy into .claude/, merge .claude/settings.json
codepress adapter upgrade claude-code    # after `codepress upgrade`; never overwrites local edits
codepress adapter status claude-code     # what is installed, edited, or out of date
```

## What gets installed

| Source (here) | Installed at | Native feature |
|---|---|---|
| `skills/<name>/SKILL.md` | `.claude/skills/` | Skills — `/shape /split /build /verify /learn /signal /status`, each routing to `.codepress/system/skills/` |
| `commands/*.md` | `.claude/commands/` | Compatibility wrappers for older Claude Code (a same-named skill wins) |
| `agents/` | `.claude/agents/` | Six specialist subagents (see `agents/README.md`); selected by `codepress route` |
| `rules/codepress-artefacts.md` | `.claude/rules/` | Rules scoped with `paths: [".codepress/**"]` |
| `hooks/*.sh` | `.claude/hooks/codepress/` | Hook scripts (telemetry, execution guard) and the status line |
| `settings.json` | merged into `.claude/settings.json` | Hooks, permissions, status line |
| `CLAUDE.md.template` | `CLAUDE.md` (only if absent) | Persistent instructions — imports `@.codepress/system/AGENTS.md` |
| `mcp.example.json` | not installed | Example `.mcp.json`; nothing is enabled by default |

The install record is `.claude/codepress-adapter.json`: one sha256 per file we wrote, plus the settings
fragment we merged. `upgrade` uses it to tell our files from yours:
- an unchanged file of ours is updated;
- a file you edited is kept;
- a file that existed before install is never overwritten;
- in `settings.json`, our previous entries are replaced and yours are never touched.

## Verified native contracts (code.claude.com docs, checked 2026-11-27)

- **Skills.**
  - Location: `.claude/skills/<name>/SKILL.md`. Every frontmatter field is optional; `description` drives
    discovery.
  - Bodies load only when invoked (progressive loading), and SKILL.md should stay under 500 lines.
  - `disable-model-invocation: true` keeps lifecycle-changing workflows user-triggered.
  - Commands have been merged into skills. `.claude/commands/*.md` still work, and a skill wins over a
    same-named command.
- **Subagents.**
  - Location: `.claude/agents/<name>.md`, with `name` and `description` required.
  - Optional fields: `tools`, `disallowedTools`, `model`, `permissionMode`, `isolation: worktree`, `skills`,
    `hooks`, `maxTurns`, among others.
  - A file without `name` is treated as documentation, which is why `agents/README.md` is safe.
- **Rules.**
  - Location: `.claude/rules/*.md`.
  - With `paths:` globs, a rule loads when Claude works on matching files. Without `paths:`, it loads at
    session start.
- **Hooks.**
  - Shape: `hooks.<Event>[] = {matcher?, hooks:[{type:"command", command, timeout}]}`.
  - Events used: SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, Stop, PreCompact, SessionEnd.
  - Matchers apply to PreToolUse/PostToolUse (tool name), SessionStart (startup|resume|clear|compact|fork),
    PreCompact (manual|auto) and SessionEnd (reason). UserPromptSubmit and Stop ignore matchers.
  - Every event gets these stdin fields: `session_id`, `transcript_path`, `cwd`, `permission_mode` and
    `hook_event_name`. Tool events also get `tool_name`, `tool_input` and `tool_use_id`.
  - Exit codes: **0** means success. **2** blocks, on events that can block (PreToolUse, UserPromptSubmit,
    Stop, PreCompact, …), with stderr given as the reason. **Any other non-zero exit is non-blocking**:
    the action proceeds. A fail-closed guard (CP03) must therefore exit 2, or return
    `hookSpecificOutput.permissionDecision: "deny"`, on its own errors.
  - `$CLAUDE_PROJECT_DIR` is exported to hook processes.
- **Permissions.**
  - Keys: `permissions.allow` / `ask` / `deny`.
  - Rules are evaluated deny first, then ask, then allow, and lists merge across scopes. Project `allow`
    rules wait for folder trust; `deny` and `ask` apply at once.
  - Precedence: managed, then CLI, then `settings.local.json`, then `settings.json`, then user settings.
- **Status line.**
  - Shape: `statusLine = {type:"command", command, padding}`.
  - Stdin includes `model.display_name`, `workspace.project_dir`, `context_window.used_percentage`, `cost.*`
    and `transcript_path`.
- **MCP.** `.mcp.json` has no `disabled` field. Servers are approved per project, or blocked by name with
  `disabledMcpjsonServers`. So CodePress installs no `.mcp.json`.
- **Transcripts.** The session JSONL format, including `message.usage`, is **undocumented and internal**.
  CP04 must parse it defensively and record `usage_source: missing` when the shape is unknown. Use the
  documented status-line `cost` and `context_window` fields as a cross-check.

## Telemetry (CP04)

- `hooks/lib.sh` → `codepress_telemetry <Event>` pipes the hook JSON to `codepress telemetry event <Event>
  --engine claude`. SessionStart, PostToolUse, Stop, PreCompact and SessionEnd call it. UserPromptSubmit
  and PreToolUse do not.
- `transcript.py` is the transcript reader declared in `adapter.json`. Claude Code's transcript JSONL is
  undocumented, so this models the shape observed on 2026-11-27. That shape is pinned by
  `tests/fixtures/telemetry/`:
  - one JSON object per line;
  - an assistant message can span several lines that share `message.id`, each repeating the same `usage`
    (hence the de-duplication by message id);
  - usage fields are `input_tokens`, `output_tokens`, `cache_read_input_tokens`,
    `cache_creation_input_tokens` and `output_tokens_details.thinking_tokens`;
  - compactions are `system` lines with `subtype: compact_boundary`;
  - subagents are in `<session>/subagents/agent-<id>.jsonl`, and the role is in the sibling `.meta.json`
    as `agentType`. Only that field is read, because the meta file also holds the task description.
- An unknown shape yields no facts, so the execution reports `usage_source: missing`. It never reports 0.

## Execution controls (CP03)

`adapter.json` `"guard"` tells the tool-neutral `lib/guard.py` which Claude Code tools write files (`Write`,
`Edit`, `MultiEdit`, `NotebookEdit`, with their path field), which run shell commands (`Bash.command`), which are
read-only, the adapter's own protected files, and the hook output to emit.

| Hook | Native input read | Calls | Effect |
|---|---|---|---|
| PreToolUse | `session_id`, `tool_name`, and in memory only `tool_input.file_path` / `notebook_path` / `command` | `codepress guard pre-tool-use` | `hookSpecificOutput.permissionDecision` `deny` or `ask`, with `permissionDecisionReason`. Never `allow`, so native permissions still apply. Budget warnings are a `systemMessage`. Without the CLI the hook exits 2 (block) |
| PreCompact | `session_id`, `trigger` | `codepress guard checkpoint`, then telemetry | Writes `checkpoint.json` (no content) |
| SessionStart | `session_id`, `source` | telemetry | After compaction, restores the checkpoint's galley and slug for the same session |
| UserPromptSubmit | `session_id` (the prompt is never read) | `codepress guard budget --hook` | A `systemMessage` at the warn or stop threshold |

Claude Code treats a hook killed by its own `timeout` (10 s here) as a non-blocking error. The guard's own
timeout (`controls.timeout`, default 5 s) denies first, so the call is blocked.

The live demonstration (CP03 AC6) needs the adapter re-installed into the project with
`codepress adapter upgrade claude-code`.

## Engines and agents (CP02)

- `adapter.json` declares `"dispatch": {"engine": "claude", "command": ["claude", "-p"]}`. When
  `engines.verifier` is `claude`, `codepress verify <galley> --run` starts `claude -p` with the
  verification prompt on stdin and `CODEPRESS_MODE=verify`, `CODEPRESS_VERIFY_TICKET`, `CODEPRESS_GALLEY` in
  its environment. The hooks record that session as verify-mode evidence. Without `--run` it only prints.
- Agents set no `model:`. `codepress route` prints the model from `models.claude.<agent>`, and the caller
  passes it when invoking the agent, so changing a model never edits these files.
- `implementation-engineer` uses `isolation: worktree`, so concurrent slugs never share a checkout.

## Rules for this adapter

- Hook scripts only call `codepress` subcommands, which are resolved via `$CODEPRESS_BIN`, then `PATH`,
  then `$CLAUDE_PROJECT_DIR/codepress`. They contain no workflow logic and print no content.
- Skills route to `.codepress/system/skills/` or the CLI. They never restate a procedure.
- Never the source of truth: state lives in CodePress artefacts, and `codepress lint` is the contract.
