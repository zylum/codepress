#!/usr/bin/env bash
# CodePress hook: SessionStart — records the session and resolves the work context (galley, slug).
# Local-first telemetry (CP04): metadata only, never prompt or tool content. Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_telemetry SessionStart
exit 0
