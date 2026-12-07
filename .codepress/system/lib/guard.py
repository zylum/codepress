#!/usr/bin/env python3
"""CodePress guard — deterministic execution controls for agent tool calls (CP03).

Usage (via `codepress guard`; hooks pipe the hook JSON on stdin):
  guard.py --root R pre-tool-use --engine E      decide one tool call: deny | ask | (nothing)
  guard.py --root R budget --engine E [--hook]   token budget of the active slug (warn / stop)
  guard.py --root R checkpoint --engine E        save the work context before compaction
  guard.py --root R override --by NAME --reason TEXT (--path P | --command-sha SHA) [--tool T] [--minutes N]
  guard.py --root R audit [--json]               the guard's audit trail

Policy, in order (first match decides):
  1. a write outside the project, or to a `controls.protected` path         → deny
  2. a shell command that writes to a protected path                        → deny
  3. a write outside the active slug's `paths:` scope                       → deny
  4. slug autonomy `stop`: any write or shell call                          → ask
  5. a shell command in `controls.approve-commands` (plus `approve-commands-high` for
     risk high/critical or security_sensitive slugs)                       → ask
  6. the active slug at or over `controls.budget.stop` % of budget.tokens   → `at-stop` (ask | block)
A matching, unexpired human override (one operation, recorded with identity and reason) lifts a deny
or ask. Every deny, ask, warn and override is appended to <telemetry>/audit.jsonl — metadata only:
a project-relative path or the sha256 of a command, never the command or any tool input.

Fails closed: if the guard cannot evaluate (no config, unreadable config, crash, timeout), every
tool the engine adapter does not declare read-only is denied. Engine specifics (tool names, the
hook output format) come from adapters/*/adapter.json `"guard"`; nothing here names an engine.
Standard library only.
"""
import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import signal
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402
import telemetry  # noqa: E402

ADAPTERS_DIR = os.path.join(HERE, "..", "adapters")
DEFAULTS = {
    "guard": "on",
    "timeout": 5,
    # The engine adapter adds its own control files (its settings and hook scripts) via "guard.protected".
    "protected": [".git/**", ".env", ".env.*", ".codepress/telemetry/**"],
    "approve-commands": ["git push", "git reset --hard", "git clean", "rm -rf", "codepress galley approve",
                         "codepress galley move", "./codepress galley approve", "./codepress galley move"],
    "approve-commands-high": ["git commit", "git merge", "git rebase", "git tag"],
    "budget": {"warn": 80, "stop": 100, "at-stop": "ask", "ask-step": 20},
}
ALWAYS_IN_SCOPE = [".codepress/knowledge/**"]
SHELL_WRITE = re.compile(r"(>|\brm\b|\bmv\b|\bcp\b|\btee\b|\bsed\s+-i|\btruncate\b|\bchmod\b|\bln\b|\bdd\b|\btouch\b|\bmkdir\b|\bchown\b|\binstall\b|\brsync\b|\bshred\b|\bunlink\b|\bperl\b|\bruby\b)")
# Shell write targets: redirects (not to /dev/* or an fd), and the operands of commands that modify files.
INLINE_CODE = re.compile(r"\b(python[\d.]*|node|find)\b")
ALL_OPERANDS = {"rm", "rmdir", "mv", "tee", "truncate", "touch", "mkdir", "chmod", "chown", "shred", "unlink"}
LAST_OPERAND = {"cp", "ln", "install", "rsync"}
IN_PLACE = {"sed", "perl", "ruby"}  # only with an in-place flag
WRAPPERS = {"sudo", "env", "command", "nohup", "time", "xargs", "exec"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "{", "!"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
INTERPRETERS = {"python", "python3", "perl", "ruby", "node"}
# Inline interpreter code that looks like it changes files: then any mention of a protected path denies.
CODE_WRITE = re.compile(r"""write|unlink|remove|rename|rmtree|system|subprocess|exec|spawn|truncate|copy|move|>|['"][rb]*[wax+]+b?\+?['"]|\brm\b""")


class GuardError(Exception):
    pass


def _timeout(signum, frame):
    raise GuardError("guard timed out")


# ─── configuration ───────────────────────────────────────────────────────────

def load_controls(root):
    cfg = json.loads(json.dumps(DEFAULTS))
    text = telemetry.config_text(root)
    if not text:
        raise GuardError("no .codepress/system/codepress.md — the guard has no policy to apply")
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(r"^controls:\s*(#.*)?$", line):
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
            raise GuardError("controls: block in codepress.md is not readable (%s)" % e)
        if not isinstance(block, dict):
            raise GuardError("controls: block in codepress.md is not a map")
        for k, v in block.items():
            if k == "protected" and isinstance(v, list):
                cfg[k] = list(dict.fromkeys(cfg[k] + v))  # config may add protected paths, never remove
            elif isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update({a: b for a, b in v.items() if b is not None})
            elif v is not None:
                cfg[k] = v
    if cfg["budget"].get("at-stop") not in ("ask", "block"):
        raise GuardError("controls.budget.at-stop must be ask or block")
    step = cfg["budget"].get("ask-step")
    if isinstance(step, bool) or not isinstance(step, (int, float)) or step <= 0:
        raise GuardError("controls.budget.ask-step must be a number above 0")
    return cfg


def adapter_spec(engine):
    if engine and os.path.isdir(ADAPTERS_DIR):
        for name in sorted(os.listdir(ADAPTERS_DIR)):
            spec = telemetry.read_json(os.path.join(ADAPTERS_DIR, name, "adapter.json")) or {}
            g = spec.get("guard")
            if isinstance(g, dict) and g.get("engine") == engine:
                return g
    return None


# ─── the active slug ─────────────────────────────────────────────────────────

def frontmatter(path):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    m = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not m:
        return {}
    try:
        return miniyaml.loads(m.group(1)) or {}
    except miniyaml.YamlError as e:
        raise GuardError("%s: frontmatter not readable (%s)" % (os.path.relpath(path), e))


def active(root, store):
    g, s, src = telemetry.resolve_context(store)
    info = {"galley": g, "slug": s, "source": src, "fm": {}}
    if g and s:
        d = os.path.join(root, ".codepress", "product", "galleys", g, "slugs")
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                if not fn.endswith(".md"):
                    continue
                fm = frontmatter(os.path.join(d, fn))
                if fm is None:
                    continue
                if (fm.get("id") or re.sub(r"^\d+-", "", fn[:-3])) == s:
                    info["fm"] = fm
                    break
    return info


# ─── decisions ───────────────────────────────────────────────────────────────

def rel(root, p):
    if not isinstance(p, str) or not p:
        return None
    full = os.path.realpath(p if os.path.isabs(p) else os.path.join(root, p))
    r = os.path.relpath(full, os.path.realpath(root))
    return None if r == ".." or r.startswith(".." + os.sep) else r.replace(os.sep, "/")


def matches(path, globs):
    """fnmatch globs (`*` already crosses `/`); `dir/**` also matches `dir` itself."""
    return any(fnmatch.fnmatchcase(path, g) or (g.endswith("/**") and path == g[:-3])
               for g in globs if isinstance(g, str))


def _in_place(name, args):
    for a in args:
        if a.startswith("--in-place") or a == "-i" or (name == "sed" and re.match(r"^-i\S{0,5}$", a)):
            return True
        if name != "sed" and re.match(r"^-[A-Za-z]*i", a):  # perl -pi -e, ruby -i
            return True
    return False


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def strip_heredocs(cmd):
    """Drop here-document bodies: they are data for the command (often an interpreter), not shell.
    The command line that opens one (`cat > f <<EOF`) is kept and still judged."""
    lines, out, ends = cmd.split("\n"), [], []
    for line in lines:
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        out.append(line)
        ends = [m.group(2) for m in HEREDOC.finditer(line)]
    return "\n".join(out)


class Unparseable(Exception):
    pass


def _closing(cmd, i):
    """The index of the `)` that closes the `$(` whose body starts at i."""
    depth, q = 1, None
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and q != "'":
            i += 2
            continue
        if q:
            if c == q:
                q = None
        elif c in "'\"":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    raise Unparseable()


def shell_scan(cmd):
    """(segments, redirect targets, command substitutions), honouring quotes: a separator or `>` inside quotes is text."""
    segs, words, redirs, subs = [], [], [], []
    cur, q, want, i = None, None, False, 0   # want: the next word is a redirect's target

    def end_word():
        nonlocal cur, want
        if cur is not None:
            (redirs if want else words).append(cur)
            cur, want = None, False

    def end_seg():
        nonlocal words, want
        end_word()
        want = False
        if words:
            segs.append(words)
        words = []

    while i < len(cmd):
        c, two = cmd[i], cmd[i:i + 2]
        if q == "'":
            if c == "'":
                q = None
            else:
                cur += c
        elif q == "$'":
            if c == "\\" and i + 1 < len(cmd):
                cur += cmd[i + 1]
                i += 1
            elif c == "'":
                q = None
            else:
                cur += c
        elif c == "\\":
            if i + 1 >= len(cmd):
                raise Unparseable()
            if cmd[i + 1] != "\n":
                cur = (cur or "") + ("\\" if q and cmd[i + 1] not in "\"\\$`" else "") + cmd[i + 1]
            i += 1
        elif two == "$(":
            end = _closing(cmd, i + 2)
            subs.append(cmd[i + 2:end])
            cur = (cur or "") + cmd[i:end + 1]
            i = end
        elif c == "`":
            end = cmd.find("`", i + 1)
            if end < 0:
                raise Unparseable()
            subs.append(cmd[i + 1:end])
            cur = (cur or "") + cmd[i:end + 1]
            i = end
        elif q == '"':
            if c == '"':
                q = None
            else:
                cur += c
        elif two == "$'":
            cur, q = cur or "", "$'"
            i += 1
        elif c in "'\"":
            cur, q = cur or "", c
        elif c == "#" and cur is None:
            end = cmd.find("\n", i)
            i = len(cmd) if end < 0 else end
            continue
        elif two == "&>":
            end_word()
            i += 2 if cmd[i + 2:i + 3] == ">" else 1
            want = True
        elif c == ">":
            if cur is not None and cur.isdigit():
                cur = None
            end_word()
            if cmd[i + 1:i + 2] in (">", "|"):
                i += 1
            m = re.match(r"&\s*(\d+|-)", cmd[i + 1:])
            if m:
                i += m.end()
            else:
                if cmd[i + 1:i + 2] == "&":
                    i += 1
                want = cmd[i + 1:i + 2] != "("   # >(cmd) is a process substitution
        elif c == "<":
            m = re.match(r"<>\s*", cmd[i:])
            if m:
                end_word()
                i += m.end() - 1
                want = True
            else:
                end_word()
                m = re.match(r"<+-?(&\d+)?", cmd[i:])
                i += m.end() - 1
        elif c in ";|&()\n":
            end_seg()
        elif c.isspace():
            end_word()
        else:
            cur = (cur or "") + c
        i += 1
    if q:
        raise Unparseable()
    end_seg()
    return segs, redirs, subs


def _segment_targets(words, out, inline, nested):
    while words:
        if words[0] in KEYWORDS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words = words[1:]
        elif os.path.basename(words[0]) in WRAPPERS:
            known = ALL_OPERANDS | LAST_OPERAND | IN_PLACE | SHELLS | INTERPRETERS | {"dd", "eval", "find"}
            rest = words[1:]
            at = next((i for i, w in enumerate(rest) if os.path.basename(w) in known), None)
            words = rest[at:] if at is not None else []
        else:
            break
    if not words:
        return
    name, args = os.path.basename(words[0]), words[1:]
    ops = [a for a in args if not a.startswith("-")]
    if name == "eval":
        nested.append(" ".join(args))
    elif name in SHELLS:
        for i, a in enumerate(args[:-1]):
            if re.match(r"^-[A-Za-z]*c[A-Za-z]*$", a):
                nested.append(args[i + 1])
                break
    elif name == "find":
        start = ops[0] if ops and args[0] == ops[0] else "."
        pats = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-name", "-iname", "-path", "-ipath")
                and args[i - 1] not in ("!", "-not")]
        narrow = [p for p in pats if p.strip("*.") and not os.path.isabs(p)]
        found = [os.path.join(start, p) for p in narrow] if pats and len(narrow) == len(pats) else [start]
        for i, a in enumerate(args):
            if a == "-delete":
                out.extend(found)
            elif a in ("-exec", "-execdir", "-ok", "-okdir"):
                for f in found:
                    _segment_targets([f if w == "{}" else w for w in args[i + 1:] if w not in (";", "+")], out, inline, nested)
    elif name == "dd":
        out += [a[3:] for a in args if a.startswith("of=")]
    elif name in ALL_OPERANDS:
        out += ops
    elif name in LAST_OPERAND and ops:
        out.append(ops[-1])
        if name == "rsync" and "--remove-source-files" in args:
            out += ops[:-1]
    elif name in IN_PLACE and _in_place(name, args):
        out += ops[1:]  # the first operand is the script
    if name in INTERPRETERS or re.match(r"^python[\d.]+$", name):
        for i, a in enumerate(args[:-1]):
            if re.match(r"^-[A-Za-z]*[ce]$", a):
                inline.append(args[i + 1])


def shell_targets(cmd, depth=0):
    """(paths a shell command may write, inline interpreter code that may write), or None when the command cannot be
    parsed (the caller then fails strict). A guardrail, not a sandbox: `cd` and variables are not followed."""
    if depth > 6:
        return None
    try:
        segs, out, subs = shell_scan(strip_heredocs(cmd))
    except Unparseable:
        return None
    out = [t for t in out if not t.startswith("/dev/")]
    inline, nested = [], list(subs)
    for words in segs:
        _segment_targets(words, out, inline, nested)
    var = {}
    for words in segs:  # `f=.env; rm $f`: simple assignments in the same command are followed
        for w in words:
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", w, re.S)
            if not m:
                break
            var.setdefault(m.group(1), []).append(m.group(2))
    for t in list(out):
        m = re.search(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", t)
        for v in var.get(m.group(1), []) if m else []:
            out.append(t[:m.start()] + v + t[m.end():])
    for n in nested:
        r = shell_targets(n, depth + 1)
        if r is None:
            return None
        out += r[0]
        inline += r[1]
    return out, [c for c in inline if CODE_WRITE.search(c)]


def mentions_protected(text, globs):
    """The strict rule: the first protected path the text mentions at all."""
    for g in globs:
        base = g.split("*")[0].rstrip("/") if isinstance(g, str) else ""
        if base and re.search(re.escape(base) + r"(?![A-Za-z0-9_-])", text) or base.endswith(".") and base in text:
            return g
    return None


def protected_target(root, targets, globs):
    """The first protected glob a write target matches, or sits under (`rm -rf .codepress`)."""
    for t in targets:
        r = rel(root, t)
        if r is None:
            continue
        for g in globs:
            if not isinstance(g, str):
                continue
            base = g.split("*")[0].rstrip("/")
            if matches(r, [g]) or r in (".", "") or (base and base.startswith(r.rstrip("/") + "/")):
                return g
    return None


def command_hits(cmd, patterns):
    for p in patterns:
        if isinstance(p, str) and re.search(r"(^|[;&|(]\s*|\s)" + re.escape(p) + r"(\s|$|;)", cmd):
            return p
    return None


def sha(cmd):
    return hashlib.sha256(cmd.strip().encode("utf-8")).hexdigest()[:16]


def decide(root, cfg, spec, hook, ctx):
    """(decision, rule, reason, subject) with decision in deny | ask | None."""
    tool = hook.get("tool_name")
    tin = hook.get("tool_input") if isinstance(hook.get("tool_input"), dict) else {}
    fm = ctx["fm"] or {}
    writes, shells = spec.get("write_tools") or {}, spec.get("shell_tools") or {}
    slug = ctx["slug"]
    if tool in writes:
        raw = tin.get(writes[tool])
        path = rel(root, raw)
        subject = {"tool": tool, "path": path or "(outside project)"}
        if path is None:
            return "deny", "outside-project", "%s outside the project is not allowed" % tool, subject
        if matches(path, cfg["protected"]):
            return "deny", "protected", "%s is protected (controls.protected)" % path, subject
        scope = fm.get("paths")
        if isinstance(scope, list) and scope:
            own = [".codepress/product/galleys/%s/**" % ctx["galley"]] + ALWAYS_IN_SCOPE
            if not matches(path, scope + own):
                return "deny", "out-of-scope", "%s is outside slug %s's paths: %s" % (path, slug, ", ".join(scope)), subject
        if fm.get("autonomy") == "stop":
            return "ask", "autonomy-stop", "slug %s has autonomy stop — a human approves each change" % slug, subject
        return None, None, None, subject
    if tool in shells:
        cmd = tin.get(shells[tool])
        cmd = cmd if isinstance(cmd, str) else ""
        subject = {"tool": tool, "command_sha": sha(cmd)}
        if SHELL_WRITE.search(cmd) or INLINE_CODE.search(cmd):
            found = shell_targets(cmd)
            if found is None:  # unparseable: the strict rule — any mention of a protected path denies
                hit = next((g for g in cfg["protected"] if isinstance(g, str) and g.split("*")[0].rstrip("/")
                            and g.split("*")[0].rstrip("/") in cmd), None)
            else:
                hit = protected_target(root, found[0], cfg["protected"]) or \
                    next((h for h in (mentions_protected(c, cfg["protected"]) for c in found[1]) if h), None)
            if hit:
                return "deny", "protected", "the command writes to protected %s (controls.protected)" % hit, subject
        if fm.get("autonomy") == "stop":
            return "ask", "autonomy-stop", "slug %s has autonomy stop — a human approves each command" % slug, subject
        pats = list(cfg["approve-commands"])
        high = fm.get("risk") in ("high", "critical") or fm.get("security_sensitive") is True
        if high:
            pats += cfg["approve-commands-high"]
        hit = command_hits(cmd, pats)
        if hit:
            why = "risk %s slug %s: " % (fm.get("risk") or "critical", slug) if high and hit in cfg["approve-commands-high"] else ""
            return "ask", "approve-command", "%s`%s` needs human approval (controls.approve-commands)" % (why, hit), subject
        return None, None, None, subject
    return None, None, None, {"tool": tool}


# ─── budget ──────────────────────────────────────────────────────────────────

def consumption(store, galley, slug):
    """(tokens, basis) for one slug: native input+output, else estimated, else (None, missing)."""
    native = est = None
    for ex in telemetry.read_jsonl(store.path("executions.jsonl")):
        if ex.get("galley_id") != galley or ex.get("slug_id") != slug:
            continue
        u = ex.get("usage") or {}
        if u.get("input_tokens") is None and u.get("output_tokens") is None:
            continue
        n = (u.get("input_tokens") or 0) + (u.get("output_tokens") or 0)
        if ex.get("usage_source") == "native":
            native = (native or 0) + n
        elif ex.get("usage_source") == "estimated":
            est = (est or 0) + n
    if native is not None:
        return native, "actual"
    if est is not None:
        return est, "estimated"
    return None, "missing"


def budget_state(store, cfg, ctx):
    """None, or {level: warn|stop, pct, used, budget, basis, message}."""
    b = (ctx["fm"] or {}).get("budget")
    limit = b.get("tokens") if isinstance(b, dict) else None
    if not isinstance(limit, int) or limit <= 0 or not ctx["slug"]:
        return None
    used, basis = consumption(store, ctx["galley"], ctx["slug"])
    if used is None:
        return None
    pct = used * 100.0 / limit
    level = "stop" if pct >= cfg["budget"]["stop"] else "warn" if pct >= cfg["budget"]["warn"] else None
    if not level:
        return None
    label = "" if basis == "actual" else " (%s)" % basis
    msg = "slug %s has used %s of %s budgeted tokens%s — %d%%" % (ctx["slug"], "{:,}".format(used), "{:,}".format(limit), label, pct)
    return {"level": level, "pct": round(pct, 1), "used": used, "budget": limit, "basis": basis, "message": msg}


def ask_step(cfg, pct):
    """How many ask-steps past the stop threshold a percentage is."""
    return int((pct - cfg["budget"]["stop"]) // cfg["budget"]["ask-step"])


def budget_approved(store, cfg, ctx, session, b):
    """True when a budget-stop prompt in this session, for this slug, budget and overspend step, was approved.
    A prompt counts as approved only when the very call that raised it then ran (its call id is in a PostToolUse
    event of the session); a denied prompt leaves no such event. Without ids or events the guard keeps asking."""
    if not session or store.cfg.get("capture") == "off":
        return False
    step = ask_step(cfg, b["pct"])
    asked = {a["call_id"]: a.get("at") or "" for a in telemetry.read_jsonl(store.path("audit.jsonl"))
             if a.get("rule") == "budget-stop" and a.get("decision") == "ask" and a.get("call_id")
             and a.get("session_id") == session and a.get("galley_id") == ctx["galley"]
             and a.get("slug_id") == ctx["slug"] and a.get("budget_limit") == b["budget"]
             and isinstance(a.get("budget_pct"), (int, float)) and ask_step(cfg, a["budget_pct"]) >= step}
    if not asked:
        return False
    first, d = min(asked.values())[:10], store.path("events")
    for fn in sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []:
        if fn[:10] < first:
            break
        for e in telemetry.read_jsonl(os.path.join(d, fn)):
            if e.get("event") == "PostToolUse" and e.get("session_id") == session and e.get("call_id") in asked:
                return True
    return False


# ─── audit and overrides ─────────────────────────────────────────────────────

def now():
    return telemetry.now()


def audit(store, **fields):
    rec = {"schema_version": telemetry.SCHEMA_VERSION, "kind": "audit", "at": telemetry.iso(now())}
    rec.update({k: v for k, v in fields.items() if v is not None})
    store.append("audit.jsonl", "audit", [rec])
    return rec


def open_override(store, subject):
    t = now()
    for a in telemetry.read_jsonl(store.path("audit.jsonl")):
        if a.get("action") != "override" or a.get("status") != "open":
            continue
        exp = telemetry.parse_ts(a.get("expires"))
        if exp and exp < t:
            continue
        if a.get("tool") and a.get("tool") != subject.get("tool"):
            continue
        if subject.get("path") and a.get("path") == subject["path"]:
            return a
        if subject.get("command_sha") and a.get("command_sha") == subject["command_sha"]:
            return a
    return None


def consume(store, ov, ctx, session):
    rows = telemetry.read_jsonl(store.path("audit.jsonl"))
    for r in rows:
        if r.get("action") == "override" and r.get("override_id") == ov["override_id"]:
            r["status"] = "used"
    store.rewrite_raw("audit.jsonl", rows, "audit")
    audit(store, action="override-used", override_id=ov["override_id"], by=ov.get("by"), tool=ov.get("tool"),
          path=ov.get("path"), command_sha=ov.get("command_sha"), galley_id=ctx["galley"], slug_id=ctx["slug"],
          session_id=session)


# ─── commands ────────────────────────────────────────────────────────────────

def emit(spec, kind, reason):
    tpl = (spec.get("output") or {}).get(kind)
    if tpl is None:
        return
    def fill(v):
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        if isinstance(v, str):
            return v.replace("{reason}", "CodePress guard: " + reason)
        return v
    print(json.dumps(fill(tpl), ensure_ascii=False))


def override_hint(subject):
    if subject.get("path"):
        return " To allow this one change: codepress guard override --path %s --by <you> --reason <why>" % subject["path"]
    if subject.get("command_sha"):
        return " To allow this one command: codepress guard override --command-sha %s --by <you> --reason <why>" % subject["command_sha"]
    return ""


def cmd_pre_tool_use(root, store, spec, cfg, hook, engine):
    session = telemetry.safe(hook.get("session_id"))
    ctx = active(root, store)
    decision, rule, reason, subject = decide(root, cfg, spec, hook, ctx)
    extra = {}
    if decision is None and subject.get("tool") in (spec.get("write_tools") or {}) or \
            decision is None and subject.get("tool") in (spec.get("shell_tools") or {}):
        b = budget_state(store, cfg, ctx)
        if b and b["level"] == "stop":
            block = cfg["budget"]["at-stop"] == "block"
            if not block and budget_approved(store, cfg, ctx, session, b):
                return 0
            decision = "deny" if block else "ask"
            rule, reason = "budget-stop", b["message"] + " (controls.budget.stop %s%%)" % cfg["budget"]["stop"]
            if not block:
                extra = {"call_id": telemetry.safe(hook.get("tool_use_id")), "budget_pct": b["pct"],
                         "budget_limit": b["budget"]}
                if extra["call_id"] and session and store.cfg.get("capture") != "off":
                    again = cfg["budget"]["stop"] + (ask_step(cfg, b["pct"]) + 1) * cfg["budget"]["ask-step"]
                    reason += ". Approving covers this slug for this session; it asks again at %g%%" % again
        elif b and b["level"] == "warn":
            warn_once(store, spec, cfg, ctx, session, b, engine)
    if decision is None:
        return 0
    if rule != "budget-stop":
        ov = open_override(store, subject)
        if ov:
            consume(store, ov, ctx, session)
            return 0
    audit(store, action="guard", decision=decision, rule=rule, reason=reason[:300], tool=subject.get("tool"),
          path=subject.get("path"), command_sha=subject.get("command_sha"), galley_id=ctx["galley"],
          slug_id=ctx["slug"], session_id=session, engine=engine, **extra)
    emit(spec, decision, reason + ("" if rule == "budget-stop" else override_hint(subject)))
    return 0


def warn_once(store, spec, cfg, ctx, session, b, engine):
    for a in telemetry.read_jsonl(store.path("audit.jsonl")):
        if a.get("action") == "budget" and a.get("decision") == "warn" and a.get("slug_id") == ctx["slug"] \
                and a.get("session_id") == session:
            return
    audit(store, action="budget", decision="warn", rule="budget-warn", reason=b["message"], galley_id=ctx["galley"],
          slug_id=ctx["slug"], session_id=session, engine=engine)
    emit(spec, "warn", b["message"] + " (controls.budget.warn %s%%)" % cfg["budget"]["warn"])


def cmd_budget(root, store, spec, cfg, hook, engine, as_hook):
    ctx = active(root, store)
    b = budget_state(store, cfg, ctx)
    if as_hook:
        if b:
            session = telemetry.safe(hook.get("session_id"))
            if b["level"] == "warn":
                warn_once(store, spec, cfg, ctx, session, b, engine)
            else:
                emit(spec, "warn", b["message"] + " — tool calls now need approval (controls.budget.at-stop %s)" % cfg["budget"]["at-stop"])
        return 0
    if not ctx["slug"]:
        print("guard budget: no active slug")
        return 0
    used, basis = consumption(store, ctx["galley"], ctx["slug"])
    fb = (ctx["fm"] or {}).get("budget")
    limit = fb.get("tokens") if isinstance(fb, dict) else None
    print("guard budget — %s/%s: %s of %s tokens (%s)%s" % (ctx["galley"], ctx["slug"],
          "—" if used is None else "{:,}".format(used), limit or "no budget", basis,
          ("  ⚠️ %s" % b["level"].upper()) if b else ""))
    return 0


def cmd_checkpoint(root, store, hook, engine):
    session = telemetry.safe(hook.get("session_id"))
    if not session or store.cfg.get("capture") == "off":
        return 0
    g, s, src = telemetry.resolve_context(store)
    last = None
    for e in reversed(telemetry.load_events(store)):
        if e.get("session_id") == session:
            last = {"at": e.get("at"), "event": e.get("event")}
            break
    cp = {"session_id": session, "galley_id": g, "slug_id": s, "context_source": src, "engine": telemetry.safe(engine),
          "agent_id": telemetry.safe(hook.get("agent_type")) or "main", "last_activity": last,
          "at": telemetry.iso(now()), "trigger": telemetry.safe(hook.get("trigger"))}
    telemetry._check_keys(cp, store.cfg["floor"], "checkpoint")
    store.ensure()
    telemetry.write_atomic(store.path("checkpoint.json"), json.dumps(cp, sort_keys=True) + "\n")
    return 0


def cmd_override(store, args):
    if not (args.path or args.command_sha):
        print("✗ guard override: give --path or --command-sha (one operation only)")
        return 2
    if not args.by or not args.reason or not args.reason.strip():
        print("✗ guard override: --by and --reason are required")
        return 2
    exp = now() + dt.timedelta(minutes=args.minutes)
    oid = uuid.uuid4().hex[:12]
    rec = audit(store, action="override", status="open", override_id=oid, by=args.by[:100], reason=args.reason[:300],
                tool=args.tool, path=args.path, command_sha=args.command_sha, expires=telemetry.iso(exp))
    print("guard override %s recorded — %s by %s, valid for one operation until %s" % (
        oid, args.path or args.command_sha, args.by, rec["expires"]))
    return 0


def cmd_audit(store, as_json):
    rows = [a for a in telemetry.read_jsonl(store.path("audit.jsonl"))
            if a.get("action") in ("guard", "budget", "override", "override-used")]
    if as_json:
        print(json.dumps(rows, indent=2, sort_keys=True))
        return 0
    for a in rows:
        print("%s  %-13s %-5s %-16s %s %s" % (a.get("at"), a.get("action"), a.get("decision") or a.get("status") or "",
              a.get("rule") or "", a.get("path") or a.get("command_sha") or "", a.get("by") or ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress guard")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("pre-tool-use", "budget", "checkpoint"):
        p = sub.add_parser(name)
        p.add_argument("--engine")
        if name == "budget":
            p.add_argument("--hook", action="store_true")
    o = sub.add_parser("override")
    o.add_argument("--by")
    o.add_argument("--reason")
    o.add_argument("--path")
    o.add_argument("--command-sha")
    o.add_argument("--tool")
    o.add_argument("--minutes", type=int, default=30)
    a = sub.add_parser("audit")
    a.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)

    if args.cmd == "pre-tool-use":
        hook = telemetry.read_hook_input()
        spec = adapter_spec(args.engine)
        if spec is None:
            sys.stderr.write("CodePress guard: no adapter declares a guard for engine %r — denied (fail closed)\n" % args.engine)
            return 2
        if not os.path.isdir(os.path.join(root, ".codepress")):
            return 0  # not a CodePress project: nothing to guard
        try:
            signal.signal(signal.SIGALRM, _timeout)
            cfg = load_controls(root)
            cfg["protected"] = list(dict.fromkeys(cfg["protected"] + list(spec.get("protected") or [])))
            signal.alarm(int(cfg.get("timeout") or 5))
            if cfg.get("guard") == "off":
                return 0
            fault = os.environ.get("CODEPRESS_GUARD_FAULT")  # tests: prove the fail-closed paths
            if fault == "crash":
                raise RuntimeError("injected fault")
            if fault == "sleep":
                import time
                time.sleep(int(cfg.get("timeout") or 5) + 2)
            store = telemetry.Store(root, telemetry.load_config(root))
            return cmd_pre_tool_use(root, store, spec, cfg, hook, telemetry.safe(args.engine))
        except Exception as e:  # fail closed
            if hook.get("tool_name") in (spec.get("read_tools") or []):
                return 0
            msg = "CodePress guard could not evaluate (%s: %s) — denied (fail closed). Fix the cause, or set `controls: guard: off` in codepress.md." % (
                type(e).__name__, str(e)[:200])
            emit(spec, "deny", msg)
            sys.stderr.write(msg + "\n")
            return 0 if (spec.get("output") or {}).get("deny") else int(spec.get("error_exit") or 2)
        finally:
            signal.alarm(0)
    if args.cmd in ("budget", "checkpoint"):
        hook = telemetry.read_hook_input() if (args.cmd == "checkpoint" or getattr(args, "hook", False)) else {}
        try:
            cfg = load_controls(root)
            store = telemetry.Store(root, telemetry.load_config(root))
            if args.cmd == "checkpoint":
                return cmd_checkpoint(root, store, hook, args.engine)
            return cmd_budget(root, store, adapter_spec(args.engine) or {}, cfg, hook, telemetry.safe(args.engine), args.hook)
        except Exception as e:
            sys.stderr.write("CodePress guard %s: %s\n" % (args.cmd, e))
            return 0 if getattr(args, "hook", False) or args.cmd == "checkpoint" else 1
    store = telemetry.Store(root, telemetry.load_config(root))
    if args.cmd == "override":
        return cmd_override(store, args)
    if args.cmd == "audit":
        return cmd_audit(store, args.json)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
