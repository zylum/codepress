#!/usr/bin/env bash
# CodePress hook: Stop — records the turn end and ingests the transcript's usage metadata.
# Local-first telemetry (CP04): metadata only, never prompt or tool content. Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_telemetry Stop
exit 0
