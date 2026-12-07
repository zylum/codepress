#!/usr/bin/env bash
# CodePress hook: UserPromptSubmit — reports the active slug's token budget once it reaches
# controls.budget.warn or .stop (a status message only; enforcement is in PreToolUse). Never
# reads or prints the prompt. Always exits 0.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
codepress_guard budget --hook
exit 0
