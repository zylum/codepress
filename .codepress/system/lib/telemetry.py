#!/usr/bin/env python3
"""`codepress telemetry` — local-first execution telemetry, standard library only (3.8+).

    telemetry.py event <HookEvent> [--engine E] [--session S --input-tokens N --output-tokens N]
    telemetry.py ingest [--session S]
    telemetry.py list [--json] [--galley G] [--slug S] [--session S]
    telemetry.py context [--galley G [--slug S] | --clear]
    telemetry.py prune
    telemetry.py purge [--galley G] [--before YYYY-MM-DD]

Privacy boundary (galley ai-dlc-engineering-os, CP04):
  - Hook input is read for an allow-list of metadata fields only.
  - A transcript is read in memory; only message ids, models, timestamps, token counts and
    counts of tool calls / failures / human turns / compactions / API errors are extracted.
  - Every byte written goes through `persist()`, which rejects unknown keys and any key on the
    never-persist floor (schema/execution.schema.yaml, extendable from config, never reducible).
  - This module makes no network calls and imports nothing that could.

Record formats: schema/execution.schema.yaml. Unknown values are null, never 0.
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402

SCHEMA_PATH = os.path.join(HERE, "..", "schema", "execution.schema.yaml")
SCHEMA = miniyaml.load(SCHEMA_PATH)
SCHEMA_VERSION = SCHEMA["schema_version"]
USAGE_KEYS = list(SCHEMA["usage"])
FLOOR = frozenset(SCHEMA["never-persist"])
FIELDS = {k: frozenset(v["fields"]) for k, v in SCHEMA["records"].items()}

DEFAULTS = {
    "capture": "local",
    "path": ".codepress/telemetry",
    "retention": {"events": 30, "executions": 180, "costs": 365, "audit": 365, "receipts": "forever"},
    "never-persist": [],
}
TERMINAL_RECEIPT = ("confirmed", "previewed", "revoked", "retracted")   # any other receipt status holds its window
INGEST_ON = ("Stop", "PreCompact", "SessionEnd", "SubagentStop")
TRANSCRIPT_FACTS = ("usage", "tool_call", "tool_failure", "human", "compaction", "error")
SAFE = re.compile(r"^[A-Za-z0-9._:@+/\-]{1,200}$")
GITIGNORE = "# CodePress telemetry is local. Only shared/ (opt-in) is ever committed.\n*\n!shared/\n!shared/**\n"


class PrivacyError(Exception):
    pass


# ─── time ────────────────────────────────────────────────────────────────────

def now():
    fixed = os.environ.get("CODEPRESS_NOW")
    if fixed:
        return parse_ts(fixed)
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(s):
    if not s or not isinstance(s, str):
        return None
    s = s.strip()
    if len(s) == 10:
        s += "T00:00:00"
    s = s.replace("Z", "+00:00")
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(.*)$", s)
        if not m:
            return None
        try:
            t = dt.datetime.fromisoformat(m.group(1) + (m.group(3) or ""))
        except ValueError:
            return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return t.astimezone(dt.timezone.utc)


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (t.microsecond // 1000)


# ─── config ──────────────────────────────────────────────────────────────────

def config_text(root):
    for fn in ("codepress.md", "config.md"):
        p = os.path.join(root, ".codepress", "system", fn)
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                return fh.read()
    return ""


def load_config(root):
    """The `telemetry:` block of codepress.md merged over the defaults. Absent block = defaults."""
    cfg = json.loads(json.dumps(DEFAULTS))
    lines, inside = [], False
    for line in config_text(root).splitlines():
        if re.match(r"^telemetry:\s*(#.*)?$", line):
            inside = True
            continue
        if inside:
            if line.startswith("```") or (line.strip() and not line[0].isspace()):
                break
            lines.append(line)
    if lines:
        try:
            block = miniyaml.loads("\n".join(lines)) or {}
        except miniyaml.YamlError as e:
            sys.stderr.write("! telemetry: config not readable (%s); using local-only defaults\n" % e)
            block = {}
        for k, v in block.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update({a: b for a, b in v.items() if b is not None})
            elif v is not None:
                cfg[k] = v
    if cfg.get("capture") not in ("off", "local"):
        cfg["capture"] = "local"
    cfg["floor"] = FLOOR | frozenset(cfg.get("never-persist") or [])
    return cfg


# ─── the single write path ───────────────────────────────────────────────────

def _check_keys(value, floor, where):
    if isinstance(value, dict):
        for k, v in value.items():
            if k in floor:
                raise PrivacyError("%s: '%s' is never persisted" % (where, k))
            _check_keys(v, floor, where)
    elif isinstance(value, list):
        for v in value:
            _check_keys(v, floor, where)
    elif isinstance(value, str) and len(value) > 300:
        raise PrivacyError("%s: value longer than 300 characters refused" % where)


def persist(kind, record, floor):
    """Validate one record and return its JSON line. Every telemetry write goes through here."""
    unknown = set(record) - FIELDS[kind]
    if unknown:
        raise PrivacyError("%s: fields not in schema: %s" % (kind, ", ".join(sorted(unknown))))
    _check_keys(record, floor, kind)
    return json.dumps(record, sort_keys=True, separators=(",", ":"))


def safe(v):
    return v if isinstance(v, str) and SAFE.match(v) else None


class Store(object):
    def __init__(self, root, cfg):
        self.root = os.path.abspath(root)
        self.cfg = cfg
        p = cfg.get("path") or DEFAULTS["path"]
        self.dir = p if os.path.isabs(p) else os.path.join(self.root, p)

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def ensure(self):
        if not os.path.isdir(self.dir):
            os.makedirs(self.dir)
        gi = self.path(".gitignore")
        if not os.path.exists(gi):
            with open(gi, "w") as fh:
                fh.write(GITIGNORE)

    def instance_id(self):
        p = self.path("instance.json")
        d = read_json(p)
        if d and safe(d.get("instance_id")):
            return d["instance_id"]
        iid = self.cfg.get("instance-id")
        iid = safe(iid) if iid else None
        iid = iid or uuid.uuid4().hex[:16]
        self.ensure()
        write_atomic(p, json.dumps({"instance_id": iid}) + "\n")
        return iid

    def append(self, rel, kind, records):
        lines = [persist(kind, r, self.cfg["floor"]) for r in records]
        if not lines:
            return
        self.ensure()
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("".join(l + "\n" for l in lines))

    def rewrite(self, rel, kind, records):
        lines = [persist(kind, r, self.cfg["floor"]) for r in records]
        p = self.path(rel)
        if not lines and not os.path.exists(p):
            return
        self.ensure()
        write_atomic(p, "".join(l + "\n" for l in lines))

    def rewrite_raw(self, rel, rows, kind=None):
        """Rewrite a file with rows read from it (prune/purge). Rows are re-validated: by schema
        when the kind is known here, else against the never-persist floor."""
        p = self.path(rel)
        if rows:
            lines = []
            for r in rows:
                if kind:
                    lines.append(persist(kind, r, self.cfg["floor"]))
                else:
                    _check_keys(r, self.cfg["floor"], rel)
                    lines.append(json.dumps(r, sort_keys=True, separators=(",", ":")))
            write_atomic(p, "".join(l + "\n" for l in lines))
        elif os.path.exists(p):
            os.remove(p)


def read_json(p):
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def read_jsonl(p):
    out = []
    try:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def write_atomic(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, p)


# ─── work context ────────────────────────────────────────────────────────────

def _project(root):
    import lint  # sibling module
    schema = lint.Schema()
    return lint, schema, lint.Project(root, schema)


def _branch(root):
    try:
        out = subprocess.run(["git", "-C", root, "rev-parse", "--abbrev-ref", "HEAD"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3)
        b = out.stdout.decode().strip()
        return b if b and b != "HEAD" else None
    except (OSError, subprocess.SubprocessError):
        return None


def _from_branch(root):
    b = _branch(root)
    if not b:
        return None
    try:
        _, _, project = _project(root)
    except Exception:
        return None
    for g in sorted(project.galleys, key=lambda g: -len(g.id or g.name)):
        for name in filter(None, (g.id, g.name)):
            if name in b:
                slug = None
                for s in g.slugs:
                    if any(n and n in b for n in s.names()):
                        slug = s.id
                return g.id or g.name, slug
    return None


def _active(root):
    try:
        import statusline
        _, schema, project = _project(root)
        g, st, _ = statusline.active_galley(project, schema, None)
        if g is None or st != "building":
            return None
        s, _ = statusline.active_slug(schema, g, None)
        return g.id or g.name, (s.id if s is not None else None)
    except Exception:
        return None


def resolve_context(store, session_start=False, session=None):
    """(galley_id, slug_id, source): env → context.json → [checkpoint of this session, then the
    active slug, at SessionStart] → branch → none."""
    g = os.environ.get("CODEPRESS_GALLEY")
    if g:
        return safe(g), safe(os.environ.get("CODEPRESS_SLUG") or ""), "env"
    ctx = read_json(store.path("context.json")) or {}
    if session_start and session:
        cp = read_json(store.path("checkpoint.json")) or {}
        if cp.get("session_id") == session and cp.get("galley_id"):
            return safe(cp.get("galley_id")), safe(cp.get("slug_id") or ""), "checkpoint"
    if ctx.get("source") == "explicit" or (ctx and not session_start):
        return safe(ctx.get("galley_id") or ""), safe(ctx.get("slug_id") or ""), safe(ctx.get("source") or "") or "context"
    if session_start:
        a = _active(store.root)
        if a:
            return safe(a[0]), safe(a[1] or ""), "active-slug"
    b = _from_branch(store.root)
    if b:
        return safe(b[0]), safe(b[1] or ""), "branch"
    return None, None, "unattributed"


def write_context(store, galley, slug, source):
    store.ensure()
    write_atomic(store.path("context.json"),
                 json.dumps({"galley_id": galley, "slug_id": slug, "source": source}) + "\n")


# ─── event ───────────────────────────────────────────────────────────────────

def read_hook_input():
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        data = sys.stdin.read()
    except (OSError, ValueError):
        return {}
    try:
        d = json.loads(data) if data.strip() else {}
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def cmd_event(args, store):
    hook = read_hook_input()   # read even when capture is off, so the caller never blocks on a pipe
    if store.cfg["capture"] == "off" or not os.path.isdir(os.path.join(store.root, ".codepress")):
        return 0
    session = safe(args.session or hook.get("session_id"))
    if not session:
        return 0
    event = safe(args.name) or "unknown"
    start = event == "SessionStart"
    g, s, src = resolve_context(store, session_start=start, session=session)
    if start and src not in ("env", "explicit"):
        write_context(store, g, s, src)
    rec = {"schema_version": SCHEMA_VERSION, "kind": "event", "at": iso(now()), "event": event,
           "session_id": session, "galley_id": g, "slug_id": s, "context_source": src,
           "engine": safe(args.engine), "mode": safe(os.environ.get("CODEPRESS_MODE") or ""),
           "ticket": safe(os.environ.get("CODEPRESS_VERIFY_TICKET") or "")}
    tp = hook.get("transcript_path")
    if isinstance(tp, str) and tp.endswith(".jsonl") and len(tp) < 300:
        rec["transcript_path"] = tp
    for src_key, dst in (("agent_type", "agent_type"), ("source", "start_source"),
                         ("reason", "end_reason"), ("trigger", "compact_trigger"), ("tool_use_id", "call_id")):
        v = safe(hook.get(src_key))
        if v:
            rec[dst] = v
    if args.input_tokens is not None or args.output_tokens is not None:
        rec["estimate"] = {"input_tokens": args.input_tokens, "output_tokens": args.output_tokens}
    rec = {k: v for k, v in rec.items() if v is not None}
    store.instance_id()
    store.append(os.path.join("events", rec["at"][:10] + ".jsonl"), "event", [rec])
    if event in INGEST_ON:
        ingest(store, only_session=session)
    return 0


# ─── ingest ──────────────────────────────────────────────────────────────────

def load_events(store):
    out = []
    d = store.path("events")
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".jsonl"):
                out.extend(read_jsonl(os.path.join(d, fn)))
    out.sort(key=lambda e: e.get("at") or "")
    return out


def read_new_lines(path, state):
    """Complete lines appended since the last read (restart from 0 if the file shrank)."""
    st = state.get(path) or {}
    try:
        size = os.path.getsize(path)
    except OSError:
        return []
    off = st.get("offset", 0)
    if size < off:
        off = 0
    with open(path, "rb") as fh:
        fh.seek(off)
        data = fh.read()
    end = data.rfind(b"\n")
    if end < 0:
        return []
    state[path] = {"offset": off + end + 1}
    out = []
    for raw in data[:end].split(b"\n"):
        try:
            d = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


# ─── transcript readers (engine-specific; supplied by adapters) ──────────────
#
# An adapter that can read its engine's transcripts declares, in adapter.json:
#   "telemetry": {"engine": "<engine>", "provider": "<provider>", "transcript_reader": "<file>.py"}
# The reader module provides:
#   threads(transcript_path) -> [(path, thread, agent_id)]   ("main" first, then sub-threads)
#   facts(line: dict)        -> [(fact, key, at, model, usage | None)]
# Everything a reader returns is re-sanitised here, so a reader cannot widen what is stored.

ADAPTERS_DIR = os.path.join(HERE, "..", "adapters")
_READERS = {}


def engine_adapter(engine):
    """(provider, reader module | None) for an engine, from the adapters that declare it."""
    if engine in _READERS:
        return _READERS[engine]
    found = (None, None)
    if engine and os.path.isdir(ADAPTERS_DIR):
        for name in sorted(os.listdir(ADAPTERS_DIR)):
            spec = read_json(os.path.join(ADAPTERS_DIR, name, "adapter.json")) or {}
            tel = spec.get("telemetry") if isinstance(spec.get("telemetry"), dict) else {}
            if tel.get("engine") != engine:
                continue
            mod = None
            rp = tel.get("transcript_reader")
            if rp and re.match(r"^[A-Za-z0-9_-]+\.py$", rp):
                import importlib.util
                path = os.path.join(ADAPTERS_DIR, name, rp)
                if os.path.isfile(path):
                    sp = importlib.util.spec_from_file_location("codepress_reader_" + re.sub(r"\W", "_", name), path)
                    mod = importlib.util.module_from_spec(sp)
                    sp.loader.exec_module(mod)
            found = (safe(tel.get("provider")), mod)
            break
    _READERS[engine] = found
    return found


FACT_NAMES = frozenset(SCHEMA["records"]["ledger"]["facts"])


def clean_fact(f):
    """A reader's fact tuple, reduced to safe metadata — or None."""
    try:
        fact, key, at, model, usage = f
    except (TypeError, ValueError):
        return None
    if fact not in FACT_NAMES or not safe(key):
        return None
    if usage is not None:
        usage = {k: _int(usage.get(k)) for k in USAGE_KEYS} if isinstance(usage, dict) else None
    return fact, key, at if parse_ts(at) else None, safe(model), usage


def clean_threads(rows):
    out = []
    for r in rows or []:
        try:
            path, thread, agent = r
        except (TypeError, ValueError):
            continue
        if isinstance(path, str) and safe(thread):
            out.append((path, thread, safe(agent)))
    return out


def context_at(session_events, ts):
    """Attribution of a fact: the latest event at or before it, else the session's first event."""
    t = parse_ts(ts)
    best = None
    for e in session_events:
        et = parse_ts(e.get("at"))
        if t is None or et is None or et <= t:
            best = e
        else:
            break
    best = best or (session_events[0] if session_events else {})
    return best.get("galley_id"), best.get("slug_id"), best.get("context_source") or "unattributed"


def ingest(store, only_session=None):
    if store.cfg["capture"] == "off":
        return 0
    events = load_events(store)
    if not events:
        return 0
    by_session = {}
    for e in events:
        if e.get("session_id"):
            by_session.setdefault(e["session_id"], []).append(e)
    ledger = read_jsonl(store.path("ledger.jsonl"))
    seen = {(r.get("session_id"), r.get("fact"), r.get("key")) for r in ledger}
    state = read_json(store.path("ingest-state.json")) or {}
    new = []

    def add(fact, key, session, thread, agent, engine, at, model, usage, ctx, mt=(None, None)):
        if (session, fact, key) in seen:
            return
        seen.add((session, fact, key))
        g, s, src = ctx
        r = {"schema_version": SCHEMA_VERSION, "kind": "ledger", "fact": fact, "key": key,
             "session_id": session, "thread": thread, "agent_id": agent, "engine": engine,
             "provider": engine_adapter(engine)[0], "model": model,
             "at": iso(parse_ts(at)) if parse_ts(at) else None,
             "galley_id": g, "slug_id": s, "context_source": src}
        if mt[0]:
            r["mode"] = mt[0]
        if mt[1]:
            r["ticket"] = mt[1]
        if usage is not None:
            r["usage"] = usage
        new.append(r)

    for session, evs in sorted(by_session.items()):
        if only_session and session != only_session:
            continue
        first = evs[0]
        engine = next((e.get("engine") for e in evs if e.get("engine")), None)
        main_agent = next((e.get("agent_type") for e in evs if e.get("agent_type")), None)
        mt = (next((e.get("mode") for e in evs if e.get("mode")), None),
              next((e.get("ticket") for e in evs if e.get("ticket")), None))
        add("session", session, session, "main", main_agent, engine, first.get("at"), None, None,
            context_at(evs, first.get("at")), mt)
        for e in evs:
            if e.get("event") == "SessionEnd":
                add("end", session, session, "main", main_agent, engine, e.get("at"), None, None,
                    context_at(evs, e.get("at")), mt)
            if isinstance(e.get("estimate"), dict):
                key = hashlib.sha256(("%s|%s" % (e.get("at"), json.dumps(e["estimate"], sort_keys=True))).encode()).hexdigest()[:16]
                est = {k: _int(e["estimate"].get(k)) for k in ("input_tokens", "output_tokens")}
                est.update({k: None for k in USAGE_KEYS if k not in est})
                add("estimate", key, session, "main", main_agent, engine, e.get("at"), None, est,
                    context_at(evs, e.get("at")), mt)
        tp = next((e.get("transcript_path") for e in reversed(evs) if e.get("transcript_path")), None)
        reader = engine_adapter(engine)[1]
        if not tp or not os.path.isfile(tp) or reader is None:
            continue
        for path, thread, agent in clean_threads(reader.threads(tp)):
            for d in read_new_lines(path, state):
                for f in filter(None, map(clean_fact, reader.facts(d))):
                    fact, key, at, model, usage = f
                    add(fact, key, session, thread, agent if thread != "main" else main_agent,
                        engine, at, model, usage, context_at(evs, at), mt)
    if new:
        store.append("ledger.jsonl", "ledger", new)
        ledger.extend(new)
    store.ensure()
    write_atomic(store.path("ingest-state.json"), json.dumps(state, sort_keys=True) + "\n")
    rebuild_executions(store, ledger)
    return len(new)


def group_key(r):
    return (r.get("session_id"), r.get("thread") or "main", r.get("galley_id") or "", r.get("slug_id") or "")


def rebuild_executions(store, ledger):
    iid = store.instance_id()
    groups = {}
    for r in ledger:
        groups.setdefault(group_key(r), []).append(r)
    out = []
    for key, rows in sorted(groups.items()):
        session, thread, galley, slug = key
        facts = {}
        for r in rows:
            facts.setdefault(r.get("fact"), []).append(r)
        usage_rows = facts.get("usage", [])
        dq = []
        if usage_rows:
            source = "native"
            usage = {}
            for k in USAGE_KEYS:
                vals = [(r.get("usage") or {}).get(k) for r in usage_rows]
                known = [v for v in vals if v is not None]
                if len(known) == len(vals):
                    usage[k] = sum(known)
                else:
                    usage[k] = None
                    dq.append("%s unavailable for %d of %d messages" % (k, len(vals) - len(known), len(vals)))
        elif facts.get("estimate"):
            source = "estimated"
            usage = {}
            for k in USAGE_KEYS:
                vals = [(r.get("usage") or {}).get(k) for r in facts["estimate"]]
                usage[k] = sum(vals) if vals and all(v is not None for v in vals) else None
            dq.append("usage reported by the engine, not read from a transcript")
        else:
            source = "missing"
            usage = {k: None for k in USAGE_KEYS}
            dq.append("no usage available for this execution")
        native = bool(usage_rows)
        seen = any(f in facts for f in TRANSCRIPT_FACTS)

        def count(f):
            return len(facts.get(f, [])) if seen else None
        if seen:
            dq.append("human_interventions counted from typed user turns (approximate)")
        models = {}
        for r in usage_rows:
            if r.get("model"):
                models[r["model"]] = models.get(r["model"], 0) + 1
        model = max(sorted(models), key=lambda m: models[m]) if models else None
        if len(models) > 1:
            dq.append("%d models used; model is the most frequent" % len(models))
        times = sorted(r["at"] for r in rows if r.get("at"))
        engine = next((r.get("engine") for r in rows if r.get("engine")), None)
        ended = any(f == "end" for f in facts) or (thread != "main" and native)
        rec = {
            "schema_version": SCHEMA_VERSION, "kind": "execution", "instance_id": iid,
            "execution_id": hashlib.sha256("|".join((iid,) + key).encode()).hexdigest()[:16],
            "session_id": session, "thread": thread, "galley_id": galley or None, "slug_id": slug or None,
            "engine": engine, "agent_id": next((r.get("agent_id") for r in rows if r.get("agent_id")), None),
            "provider": engine_adapter(engine)[0], "model": model,
            "started_at": times[0] if times else None, "ended_at": times[-1] if times else None,
            "status": "ended" if ended else "open", "usage": usage, "usage_source": source,
            "messages": len(usage_rows) if seen else None,
            "tool_calls": count("tool_call"), "tool_failures": count("tool_failure"),
            "human_interventions": count("human"), "compactions": count("compaction"),
            "errors": count("error"), "retries": None, "data_quality": dq,
            "mode": next((r.get("mode") for r in rows if r.get("mode")), None),
            "ticket": next((r.get("ticket") for r in rows if r.get("ticket")), None),
        }
        out.append(rec)
    store.rewrite("executions.jsonl", "execution", out)
    return out


# ─── list ────────────────────────────────────────────────────────────────────

def cmd_list(args, store):
    rows = read_jsonl(store.path("executions.jsonl"))
    rows = [r for r in rows if (not args.galley or r.get("galley_id") == args.galley)
            and (not args.slug or r.get("slug_id") == args.slug)
            and (not args.session or r.get("session_id") == args.session)]
    if args.json:
        for r in rows:
            persist("execution", r, store.cfg["floor"])
        print(json.dumps({"schema": "codepress.executions", "schema_version": SCHEMA_VERSION,
                          "capture": store.cfg["capture"], "executions": rows}, indent=2, sort_keys=True))
        return 0
    if not rows:
        print("No executions recorded%s." % (" (telemetry capture is off)" if store.cfg["capture"] == "off" else ""))
        return 0

    def n(v):
        return "—" if v is None else str(v)
    print("%-18s %-14s %-30s %-6s %9s %9s %11s %9s" % ("execution", "session", "galley / slug", "usage",
                                                       "input", "output", "cache-read", "cache-new"))
    for r in rows:
        u = r.get("usage") or {}
        gs = "%s / %s" % (r.get("galley_id") or "unattributed", r.get("slug_id") or "—")
        print("%-18s %-14s %-30s %-6s %9s %9s %11s %9s" % (
            r["execution_id"], (r.get("session_id") or "")[:14], gs[:30], r.get("usage_source", "")[:6],
            n(u.get("input_tokens")), n(u.get("output_tokens")), n(u.get("cache_read_tokens")),
            n(u.get("cache_creation_tokens"))))
    return 0


# ─── context ─────────────────────────────────────────────────────────────────

def cmd_context(args, store):
    if args.clear:
        p = store.path("context.json")
        if os.path.exists(p):
            os.remove(p)
        print("Work context cleared.")
        return 0
    if args.galley:
        if store.cfg["capture"] == "off":
            print("Telemetry capture is off; context not recorded.")
            return 0
        write_context(store, safe(args.galley), safe(args.slug or ""), "explicit")
    g, s, src = resolve_context(store)
    print("%s / %s  (%s)" % (g or "unattributed", s or "—", src))
    return 0


# ─── retention ───────────────────────────────────────────────────────────────

class Holds(object):
    """D7: never remove records of a non-terminal galley, or records referenced by an open
    override or waiver, or an unconfirmed receipt."""

    def __init__(self, store):
        self.open_galleys = set()
        try:
            _, schema, project = _project(store.root)
            for g in project.galleys:
                st = schema.canon("galley", g.status)[0] if g.status else None
                if st is None or not schema.is_terminal("galley", st):
                    self.open_galleys.update(filter(None, (g.id, g.name)))
        except Exception:
            pass
        self.ref_exec, self.ref_galley, self.windows = set(), set(), []
        for a in read_jsonl(store.path("audit.jsonl")):
            if a.get("action") in ("override", "waiver") and a.get("status") == "open":
                self._refs(a.get("refs"))
        rdir = store.path("receipts")
        if os.path.isdir(rdir):
            for fn in sorted(os.listdir(rdir)):
                latest = {}
                for r in read_jsonl(os.path.join(rdir, fn)):
                    latest[r.get("receipt_id") or r.get("key")] = r
                for r in latest.values():
                    if r.get("status") not in TERMINAL_RECEIPT:
                        self._refs(r.get("refs"))
                        a, b = parse_ts(r.get("window_from")), parse_ts(r.get("window_to"))
                        if a and b:
                            self.windows.append((a, b + dt.timedelta(days=1)))

    def _refs(self, refs):
        refs = refs if isinstance(refs, dict) else {}
        self.ref_exec.update(refs.get("execution_ids") or [])
        self.ref_galley.update(refs.get("galley_ids") or [])

    def why(self, galley=None, execution=None, at=None):
        if galley and galley in self.open_galleys:
            return "galley %s is not done" % galley
        if execution and execution in self.ref_exec or galley and galley in self.ref_galley:
            return "referenced by an open override or unconfirmed receipt"
        t = parse_ts(at) if at else None
        if t and any(a <= t < b for a, b in self.windows):
            return "inside an unconfirmed receipt's window"
        return None


def retention(store):
    r = store.cfg.get("retention") or {}
    out = {}
    for k in ("events", "executions", "costs", "audit"):
        v = r.get(k, DEFAULTS["retention"][k])
        out[k] = v if isinstance(v, int) and v > 0 else DEFAULTS["retention"][k]
    return out


def _remove(store, match, reason_counts):
    """Apply `match(kind, record) -> bool` to every prunable file; keep held records.

    Returns removed counts per kind. Receipts are never touched."""
    holds = Holds(store)
    removed = {"events": 0, "executions": 0, "costs": 0, "audit": 0}

    def held(galley, execution, at):
        why = holds.why(galley, execution, at)
        if why:
            reason_counts[why] = reason_counts.get(why, 0) + 1
        return why

    # events
    d = store.path("events")
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".jsonl"):
                continue
            rows, keep = read_jsonl(os.path.join(d, fn)), []
            for e in rows:
                if match("events", e, e.get("at")) and not held(e.get("galley_id"), None, e.get("at")):
                    removed["events"] += 1
                else:
                    keep.append(e)
            if len(keep) != len(rows):
                store.rewrite_raw(os.path.join("events", fn), keep, "event")
    # executions: decided per execution, applied to its ledger rows
    ledger = read_jsonl(store.path("ledger.jsonl"))
    execs = {r["execution_id"]: r for r in read_jsonl(store.path("executions.jsonl"))}
    drop = set()
    for r in execs.values():
        if match("executions", r, r.get("ended_at") or r.get("started_at")) and \
                not held(r.get("galley_id"), r["execution_id"], r.get("ended_at")):
            drop.add((r.get("session_id"), r.get("thread") or "main", r.get("galley_id") or "", r.get("slug_id") or ""))
    if drop:
        keep = [r for r in ledger if group_key(r) not in drop]
        removed["executions"] = len(drop)
        store.rewrite_raw("ledger.jsonl", keep, "ledger")
        rebuild_executions(store, keep)
    # costs (CP05 writes them; prune applies already)
    rows = read_jsonl(store.path("costs.jsonl"))
    keep = [c for c in rows if not (match("costs", c, c.get("at")) and not held(c.get("galley_id"), c.get("execution_id"), c.get("at")))]
    if len(keep) != len(rows):
        removed["costs"] = len(rows) - len(keep)
        store.rewrite_raw("costs.jsonl", keep)
    # audit: open overrides and waivers are themselves held
    rows = read_jsonl(store.path("audit.jsonl"))
    keep = []
    for a in rows:
        if not match("audit", a, a.get("at")):
            keep.append(a)
        elif a.get("action") in ("override", "waiver") and a.get("status") == "open":
            reason_counts["open override or waiver"] = reason_counts.get("open override or waiver", 0) + 1
            keep.append(a)
        else:
            removed["audit"] += 1
    if len(keep) != len(rows):
        store.rewrite_raw("audit.jsonl", keep, "audit")
    return removed


def _report(verb, removed, reasons):
    total = sum(removed.values())
    print("telemetry %s — removed %d record(s): %s" % (verb, total, ", ".join("%s %d" % kv for kv in removed.items())))
    if reasons:
        print("  held %d record(s):" % sum(reasons.values()))
        for why, n in sorted(reasons.items()):
            print("    %4d  %s" % (n, why))
    print("  receipts are never pruned")


def _audit(store, action, removed, reasons, galley=None, before=None):
    rec = {"schema_version": SCHEMA_VERSION, "kind": "audit", "at": iso(now()), "action": action,
           "counts": removed, "held": {"total": sum(reasons.values())}}
    if galley:
        rec["galley_id"] = galley
    if before:
        rec["before"] = before
    store.append("audit.jsonl", "audit", [rec])


def cmd_prune(args, store):
    days = retention(store)
    t = now()

    def match(kind, rec, at):
        ts = parse_ts(at)
        return ts is not None and ts < t - dt.timedelta(days=days[kind])
    if not os.path.isdir(store.dir):
        print("telemetry prune — nothing stored")
        return 0
    reasons = {}
    removed = _remove(store, match, reasons)
    _audit(store, "prune", removed, reasons)
    _report("prune", removed, reasons)
    return 0


def cmd_purge(args, store):
    if not args.galley and not args.before:
        print("✗ purge needs --galley G and/or --before YYYY-MM-DD")
        return 2
    before = parse_ts(args.before) if args.before else None
    if args.before and before is None:
        print("✗ --before must be a date (YYYY-MM-DD)")
        return 2
    galley = safe(args.galley) if args.galley else None

    def match(kind, rec, at):
        if kind == "audit":
            return False          # the audit trail is pruned by retention only
        if galley and rec.get("galley_id") != galley:
            return False
        if before:
            ts = parse_ts(at)
            if ts is None or ts >= before:
                return False
        return True
    if not os.path.isdir(store.dir):
        print("telemetry purge — nothing stored")
        return 0
    reasons = {}
    removed = _remove(store, match, reasons)
    _audit(store, "purge", removed, reasons, galley=galley, before=args.before)
    _report("purge", removed, reasons)
    return 0


# ─── main ────────────────────────────────────────────────────────────────────

def main(argv=None):
    p = argparse.ArgumentParser(prog="codepress telemetry")
    p.add_argument("--root", default=".")
    sub = p.add_subparsers(dest="cmd")
    e = sub.add_parser("event")
    e.add_argument("name")
    e.add_argument("--engine")
    e.add_argument("--session")
    e.add_argument("--input-tokens", type=int)
    e.add_argument("--output-tokens", type=int)
    i = sub.add_parser("ingest")
    i.add_argument("--session")
    l = sub.add_parser("list")
    l.add_argument("--json", action="store_true")
    l.add_argument("--galley")
    l.add_argument("--slug")
    l.add_argument("--session")
    c = sub.add_parser("context")
    c.add_argument("--galley")
    c.add_argument("--slug")
    c.add_argument("--clear", action="store_true")
    sub.add_parser("prune")
    pg = sub.add_parser("purge")
    pg.add_argument("--galley")
    pg.add_argument("--before")
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 2
    store = Store(args.root, load_config(args.root))
    try:
        if args.cmd == "event":
            try:
                return cmd_event(args, store)
            except Exception as exc:   # a hook must never break the host tool
                sys.stderr.write("codepress telemetry: event not recorded (%s)\n" % type(exc).__name__)
                return 0
        if args.cmd == "ingest":
            n = ingest(store, only_session=args.session)
            print("telemetry ingest — %d new fact(s)" % n if store.cfg["capture"] != "off"
                  else "telemetry capture is off — nothing ingested")
            return 0
        return {"list": cmd_list, "context": cmd_context, "prune": cmd_prune, "purge": cmd_purge}[args.cmd](args, store)
    except PrivacyError as exc:
        sys.stderr.write("✗ telemetry: refused to write — %s\n" % exc)
        return 3


if __name__ == "__main__":
    sys.exit(main())
