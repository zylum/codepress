#!/usr/bin/env bash
# CodePress hook: SessionStart — records the session and resolves the work context (galley, slug).
# Local-first telemetry (CP04): metadata only, never prompt or tool content. Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_telemetry SessionStart
# Surface the inbox: SessionStart stdout reaches Claude as context, in every Claude Code surface (terminal,
# desktop, IDE), where the status line may not render. Silent when nothing needs the human.
if bin=$(codepress_bin); then
  n=$(cd "$(codepress_root)" && "$bin" inbox --count 2>/dev/null) || n=0
  [[ "${n:-0}" =~ ^[0-9]+$ && "${n:-0}" -gt 0 ]] && echo "CodePress: $n item(s) need the human. Mention this to the user and offer /inbox."
fi
exit 0
