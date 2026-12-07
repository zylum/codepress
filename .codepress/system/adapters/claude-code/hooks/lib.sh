# Shared by the CodePress hook scripts. Resolve the codepress CLI without assuming its location.
codepress_root() { printf '%s' "${CLAUDE_PROJECT_DIR:-$PWD}"; }
codepress_bin() {
  if [[ -n "${CODEPRESS_BIN:-}" ]]; then printf '%s' "$CODEPRESS_BIN"
  elif command -v codepress >/dev/null 2>&1; then command -v codepress
  elif [[ -x "$(codepress_root)/codepress" ]]; then printf '%s' "$(codepress_root)/codepress"
  else return 1; fi
}

# codepress_telemetry <HookEvent> — pass the hook JSON (stdin) to `codepress telemetry event`.
# Metadata only, local only, and it never fails or prints: a hook must not disturb the session.
codepress_telemetry() {
  local bin
  if ! bin=$(codepress_bin); then cat >/dev/null 2>&1 || true; return 0; fi
  (cd "$(codepress_root)" && "$bin" telemetry event "$1" --engine claude) >/dev/null 2>&1 || true
  return 0
}

# codepress_guard <subcommand> — pipe the hook JSON (stdin) to `codepress guard <subcommand>` and pass
# its output and exit status through. pre-tool-use fails closed: no CLI, or any failure, exits 2 (block).
codepress_guard() {
  local bin rc=0
  if ! bin=$(codepress_bin); then
    cat >/dev/null 2>&1 || true
    if [[ "$1" == "pre-tool-use" ]]; then
      echo "CodePress guard: codepress CLI not found — denied (fail closed). Set CODEPRESS_BIN." >&2
      return 2
    fi
    return 0
  fi
  (cd "$(codepress_root)" && "$bin" guard "$@" --engine claude) || rc=$?
  if [[ "$1" == "pre-tool-use" && "$rc" -ne 0 ]]; then return 2; fi
  return 0
}
