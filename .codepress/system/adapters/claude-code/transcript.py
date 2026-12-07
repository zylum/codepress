"""Claude Code transcript reader for `codepress telemetry` (declared in adapter.json).

Claude Code's transcript JSONL is undocumented; this models the shape observed on 2026-11-27
(pinned by tests/fixtures/telemetry/). It extracts metadata only — ids, model, timestamp, token
counts — and never returns text. Core (lib/telemetry.py) re-sanitises everything returned.
"""

import json
import os
import re

SAFE = re.compile(r"^[A-Za-z0-9._:@+/\-]{1,200}$")


def safe(v):
    return v if isinstance(v, str) and SAFE.match(v) else None


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def read_json(p):
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def usage_of(message):
    u = message.get("usage")
    if not isinstance(u, dict):
        return None
    details = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) else {}
    return {"input_tokens": _int(u.get("input_tokens")),
            "output_tokens": _int(u.get("output_tokens")),
            "cache_read_tokens": _int(u.get("cache_read_input_tokens")),
            "cache_creation_tokens": _int(u.get("cache_creation_input_tokens")),
            "reasoning_tokens": _int(details.get("thinking_tokens"))}


def facts(d):
    """(fact, key, at, model, usage) tuples from one transcript line — metadata only."""
    t = d.get("type")
    at = d.get("timestamp")
    out = []
    if t == "assistant" and isinstance(d.get("message"), dict):
        m = d["message"]
        mid = safe(m.get("id"))
        model = safe(m.get("model"))
        if model == "<synthetic>":
            model = None
        if d.get("isApiErrorMessage"):
            out.append(("error", safe(d.get("uuid")), at, None, None))
        elif mid and usage_of(m) is not None:
            out.append(("usage", mid, at, model, usage_of(m)))
        for b in m.get("content") if isinstance(m.get("content"), list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and safe(b.get("id")):
                out.append(("tool_call", b["id"], at, None, None))
    elif t == "user" and isinstance(d.get("message"), dict):
        c = d["message"].get("content")
        blocks = c if isinstance(c, list) else []
        for b in blocks:
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error") is True \
                    and safe(b.get("tool_use_id")):
                out.append(("tool_failure", b["tool_use_id"], at, None, None))
        typed = isinstance(c, str) or any(isinstance(b, dict) and b.get("type") == "text" for b in blocks)
        first = c if isinstance(c, str) else next((b.get("text") for b in blocks
                                                   if isinstance(b, dict) and b.get("type") == "text"), "")
        is_tool = any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks)
        if typed and not is_tool and not d.get("isMeta") and not d.get("isCompactSummary") \
                and not d.get("isSidechain") and not str(first or "").lstrip().startswith("<") \
                and safe(d.get("uuid")):
            out.append(("human", d["uuid"], at, None, None))
    elif t == "system" and d.get("subtype") == "compact_boundary" and safe(d.get("uuid")):
        out.append(("compaction", d["uuid"], at, None, None))
    return [f for f in out if f[1]]


def threads(main_path):
    """[(path, thread, agent_id)] — the main transcript plus any subagent transcripts beside it."""
    out = [(main_path, "main", None)]
    sub = os.path.join(main_path[:-len(".jsonl")], "subagents")
    if os.path.isdir(sub):
        for fn in sorted(os.listdir(sub)):
            m = re.match(r"^agent-([A-Za-z0-9_-]+)\.jsonl$", fn)
            if not m:
                continue
            meta = read_json(os.path.join(sub, fn[:-len(".jsonl")] + ".meta.json")) or {}
            out.append((os.path.join(sub, fn), "agent-" + m.group(1), safe(meta.get("agentType")) or "subagent"))
    return out
