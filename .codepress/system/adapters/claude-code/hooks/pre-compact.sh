#!/usr/bin/env bash
# CodePress hook: PreCompact — saves a content-free checkpoint (galley, slug, engine, agent, last
# activity) for SessionStart to restore, then records the compaction and ingests usage (CP04).
# Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
input=$(cat 2>/dev/null || true)
printf '%s' "$input" | codepress_guard checkpoint
printf '%s' "$input" | codepress_telemetry PreCompact
exit 0
