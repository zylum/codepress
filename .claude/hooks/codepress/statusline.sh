#!/usr/bin/env bash
# CodePress status line: `codepress statusline` plus model and context % from Claude Code's stdin JSON.
input=$(cat 2>/dev/null || true)
. "$(dirname "$0")/lib.sh"
root=$(printf '%s' "$input" | python3 -c 'import json,sys
try: print((json.load(sys.stdin).get("workspace") or {}).get("project_dir") or "")
except Exception: print("")' 2>/dev/null)
[[ -n "$root" ]] && export CLAUDE_PROJECT_DIR="$root"
line="CodePress"
if bin=$(codepress_bin); then line=$(cd "$(codepress_root)" && "$bin" statusline 2>/dev/null) || line="CodePress"; fi
extra=$(printf '%s' "$input" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: sys.exit(0)
parts=[]
m=(d.get("model") or {}).get("display_name")
c=(d.get("context_window") or {}).get("used_percentage")
if m: parts.append(str(m))
if c is not None: parts.append("ctx %d%%" % round(float(c)))
print(" · ".join(parts))' 2>/dev/null)
if [[ -n "$extra" ]]; then printf '%s · %s\n' "$line" "$extra"; else printf '%s\n' "$line"; fi
