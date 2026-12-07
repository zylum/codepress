#!/usr/bin/env bash
# CodePress hook: SessionEnd — records the session end and ingests its final usage.
# Local-first telemetry (CP04): metadata only, never prompt or tool content. Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_telemetry SessionEnd
exit 0
