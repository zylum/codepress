#!/usr/bin/env bash
# CodePress hook: PostToolUse — records activity for the session (no tool name, input or output).
# Local-first telemetry (CP04): metadata only, never prompt or tool content. Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_telemetry PostToolUse
exit 0
