#!/usr/bin/env bash
# CodePress hook: PreToolUse — the fail-closed execution guard (CP03).
# `codepress guard pre-tool-use` decides deny | ask | (no opinion) from slug scope, protected paths,
# risk/autonomy and the token budget, and writes a metadata-only audit entry. Native permissions
# (settings.json) still apply after it. If the guard cannot run, the call is blocked (exit 2).
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_guard pre-tool-use
exit $?
