#!/usr/bin/env python3
"""Engines, agent routing and verification independence — standard library only (3.8+).

    routing.py engine <stage> [--galley G] [--slug S]     the engine for a stage
    routing.py route <galley> [<slug>] [--json]           engine, agents and models per slug
    routing.py handoff <galley> <slug>                    the YAML handoff block for a slug
    routing.py verify <galley> [--run]                    issue a verification ticket; print or dispatch
    routing.py independence <galley>                      verdict independence problems (one per line)

Tool-neutral: engine and agent names are data from codepress.md, galley/slug frontmatter and
adapters. The documented fallback engine comes from the CLI in CODEPRESS_DEFAULT_ENGINE.

Engine precedence (build stage): slug `engine:` → galley `engines.build` → codepress.md
`engines.build` → default. Other stages: galley `engines.<stage>` → codepress.md → default.

Independence levels, weakest → strongest (D2):
  agent-session    verifier agent differs from every builder agent AND its session is fresh
  context-session  agent-session, from a session started by `codepress verify` (spec + artefacts only)
  engine           verifier engine built no slug of the galley
  engine+human     engine, plus `verification-approved-by:` (a recorded human approval)
A different agent identity alone never establishes independence.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402

LEVELS = ["agent-session", "context-session", "engine", "engine+human"]
RISKS = ["low", "medium", "high", "critical"]
DEFAULT_INDEPENDENCE = {"low": "agent-session", "medium": "context-session", "high": "engine",
                        "critical": "engine+human"}
# Floors are code, not config: config may raise them, never lower them.
FLOORS = {"high": "engine", "critical": "engine+human"}

DEFAULT_ROUTING = {
    "tier": {"plan": "solution-architect", "build": "implementation-engineer",
             "mechanical": "implementation-engineer"},
    "domain": {"product": "product-analyst", "knowledge": "knowledge-engineer"},
    "add-reviewer": {"risk-high": "security-reviewer", "needs-review": "test-engineer"},
    "max-agents": 2,
}
AGENTS = ["product-analyst", "solution-architect", "implementation-engineer", "test-engineer",
          "security-reviewer", "knowledge-engineer"]


def level_rank(level):
    return LEVELS.index(level) if level in LEVELS else -1


def risk_rank(risk):
    return RISKS.index(risk) if risk in RISKS else RISKS.index("medium")


# ─── config ──────────────────────────────────────────────────────────────────

def config_text(root):
    for fn in ("codepress.md", "config.md"):
        p = os.path.join(root, ".codepress", "system", fn)
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                return fh.read()
    return ""


def config_block(root, name):
    """A top-level `name:` block from codepress.md (inside or outside a ```yaml fence), or {}."""
    lines, inside = [], False
    for line in config_text(root).splitlines():
        if re.match(r"^%s:\s*(#.*)?$" % re.escape(name), line):
            inside = True
            continue
        if inside:
            if line.startswith("```") or (line.strip() and not line[0].isspace()):
                break
            lines.append(line)
    if not lines:
        return {}
    try:
        v = miniyaml.loads("\n".join(lines))
    except miniyaml.YamlError:
        return {}
    return v if isinstance(v, dict) else {}


def default_engine():
    return os.environ.get("CODEPRESS_DEFAULT_ENGINE", "")


# ─── engines ─────────────────────────────────────────────────────────────────

def project_engine(root, stage):
    v = config_block(root, "engines").get(stage)
    return v if isinstance(v, str) and v else None


def resolve_engine(root, stage, galley=None, slug=None):
    """(engine, source) for a stage, following the precedence in the module docstring."""
    if stage == "build" and slug is not None and isinstance(slug.fm.get("engine"), str) and slug.fm["engine"]:
        return slug.fm["engine"], "slug"
    if galley is not None and isinstance(galley.fm.get("engines"), dict):
        v = galley.fm["engines"].get(stage)
        if isinstance(v, str) and v:
            return v, "galley"
    v = project_engine(root, stage)
    if v:
        return v, "project"
    return default_engine(), "default"


def build_engines(root, galley):
    """Every engine that builds a slug of this galley (or the galley itself, if it has no slugs)."""
    if not galley.slugs:
        return {resolve_engine(root, "build", galley)[0]} - {""}
    return {resolve_engine(root, "build", galley, s)[0] for s in galley.slugs} - {""}


# ─── routing ─────────────────────────────────────────────────────────────────

def routing_config(root):
    cfg = json.loads(json.dumps(DEFAULT_ROUTING))
    block = config_block(root, "routing")
    for k, v in block.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update({a: b for a, b in v.items() if b})
        elif v is not None:
            cfg[k] = v
    if not isinstance(cfg.get("max-agents"), int) or cfg["max-agents"] < 1:
        cfg["max-agents"] = DEFAULT_ROUTING["max-agents"]
    return cfg


def slug_risk(slug):
    if slug.fm.get("security_sensitive") is True:
        return "critical"
    r = slug.fm.get("risk")
    return r if r in RISKS else "medium"


def route(cfg, slug):
    """The smallest sufficient set of agents for a slug, from its own metadata only."""
    fm = slug.fm
    tier = fm.get("tier") if fm.get("tier") in ("plan", "build", "mechanical") else "build"
    primary = (cfg["domain"].get(fm.get("domain")) if isinstance(fm.get("domain"), str) else None) \
        or cfg["tier"].get(tier) or "implementation-engineer"
    agents = [primary]
    risk = slug_risk(slug)
    reviewers = []
    if risk_rank(risk) >= risk_rank("high") and cfg["add-reviewer"].get("risk-high"):
        reviewers.append(cfg["add-reviewer"]["risk-high"])
    if fm.get("needs_review") is True and cfg["add-reviewer"].get("needs-review"):
        reviewers.append(cfg["add-reviewer"]["needs-review"])
    for r in reviewers:
        if r not in agents and len(agents) < cfg["max-agents"]:
            agents.append(r)
    return agents


def model_for(root, engine, agent):
    """models.<engine>.<agent> from codepress.md, else None (the engine's default)."""
    m = config_block(root, "models").get(engine)
    if isinstance(m, dict):
        v = m.get(agent)
        if isinstance(v, str) and v:
            return v
    return None


def plan_slug(root, galley, slug, cfg=None):
    cfg = cfg or routing_config(root)
    engine, source = resolve_engine(root, "build", galley, slug)
    agents = route(cfg, slug)
    return {"slug": slug.id, "engine": engine, "engine_source": source, "risk": slug_risk(slug),
            "tier": slug.fm.get("tier") or "build",
            "agents": [{"agent": a, "role": "primary" if i == 0 else "reviewer",
                        "model": model_for(root, engine, a)} for i, a in enumerate(agents)]}


# ─── handoff ─────────────────────────────────────────────────────────────────

def handoff(root, project, galley, slug):
    """The handoff contract for a slug: what an agent needs, and nothing it should not see."""
    plan = plan_slug(root, galley, slug)
    by = {n: s for s in galley.slugs for n in s.names()}
    deps = []
    for d in slug.fm.get("depends_on") or []:
        s = by.get(d)
        deps.append({"slug": d, "status": (s.status if s else "unknown"),
                     "artefact": (os.path.relpath(s.path, project.root) if s else None)})
    lines = ["```yaml", "handoff:", "  galley: %s" % galley.id, "  slug: %s" % slug.id,
             "  engine: %s" % plan["engine"], "  risk: %s" % plan["risk"], "  agents:"]
    for a in plan["agents"]:
        lines.append("    - {agent: %s, role: %s, model: %s}" % (a["agent"], a["role"], a["model"] or "default"))
    lines.append("  contract:")
    lines.append("    spec: %s" % os.path.relpath(galley.path, project.root))
    lines.append("    slug: %s" % os.path.relpath(slug.path, project.root))
    lines.append("    acceptance:")
    for ac in slug.acs:
        if ac.get("id"):
            lines.append("      - %s" % ac["id"])
    lines.append("  dependencies:" + (" []" if not deps else ""))
    for d in deps:
        lines.append("    - {slug: %s, status: %s}" % (d["slug"], d["status"]))
    lines.append("  prior_outputs:" + (" []" if not [d for d in deps if d["artefact"]] else ""))
    for d in deps:
        if d["artefact"]:
            lines.append("    - %s#Evidence" % d["artefact"])
    lines.append("```")
    return "\n".join(lines)


# ─── verification independence ───────────────────────────────────────────────

def verdict_fields(sec):
    sec = re.sub(r"<!--.*?-->", "", sec or "", flags=re.DOTALL)  # the template's example verdict is a comment
    out = {}
    for key in ("verified-by", "verified-on", "verified-model", "verified-agent", "verified-session",
                "verification-approved-by", "builders-attested-by"):
        m = re.search(r"^%s:[ \t]*(.*?)[ \t]*$" % re.escape(key), sec, flags=re.MULTILINE)
        out[key] = m.group(1) if m and m.group(1) else None
    return out


def independence_config(root):
    block = (config_block(root, "verification").get("independence") or {})
    out = dict(DEFAULT_INDEPENDENCE)
    if isinstance(block, dict):
        for r, lvl in block.items():
            if r in out and lvl in LEVELS:
                out[r] = lvl
    return out, block if isinstance(block, dict) else {}


def floor_violations(root, galley=None):
    """Config that sets a level below its risk's floor: (where, risk, level, floor)."""
    out = []
    _, raw = independence_config(root)
    for r, floor in FLOORS.items():
        lvl = raw.get(r)
        if lvl in LEVELS and level_rank(lvl) < level_rank(floor):
            out.append(("codepress.md verification.independence.%s" % r, r, lvl, floor))
    if galley is not None:
        g_lvl = galley.fm.get("independence")
        g_risk = galley_risk(galley)
        if g_lvl in LEVELS and g_risk in FLOORS and level_rank(g_lvl) < level_rank(FLOORS[g_risk]):
            out.append(("galley independence", g_risk, g_lvl, FLOORS[g_risk]))
        for s in galley.slugs:
            s_lvl, s_risk = s.fm.get("independence"), slug_risk(s)
            if s_lvl in LEVELS and s_risk in FLOORS and level_rank(s_lvl) < level_rank(FLOORS[s_risk]):
                out.append(("slug %s independence" % s.id, s_risk, s_lvl, FLOORS[s_risk]))
    return out


def galley_risk(galley):
    if not galley.slugs:
        return "medium"
    return max((slug_risk(s) for s in galley.slugs), key=risk_rank)


def required_level(root, galley):
    """The level the verdict must reach: per slug, max(floor, override or config); then the max."""
    cfg, _ = independence_config(root)
    slugs = galley.slugs or [None]
    best = None
    for s in slugs:
        risk = slug_risk(s) if s is not None else "medium"
        want = (s.fm.get("independence") if s is not None else None) or galley.fm.get("independence") or cfg[risk]
        if want not in LEVELS:
            want = cfg[risk]
        if risk in FLOORS and level_rank(want) < level_rank(FLOORS[risk]):
            want = FLOORS[risk]
        if best is None or level_rank(want) > level_rank(best):
            best = want
    return best, galley_risk(galley)


def telemetry_dir(root):
    p = config_block(root, "telemetry").get("path") or ".codepress/telemetry"
    return p if os.path.isabs(p) else os.path.join(root, p)


def read_jsonl(p):
    out = []
    try:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def builder_evidence(root, galley):
    """Builder sessions, agents and engines for a galley, from local telemetry and routing."""
    names = {galley.id, galley.name}
    sessions, agents, engines = set(), set(), set(build_engines(root, galley))
    cfg = routing_config(root)
    for s in galley.slugs:
        agents.update(route(cfg, s)[:1])           # the primary (building) agent of each slug
    for e in read_jsonl(os.path.join(telemetry_dir(root), "executions.jsonl")):
        if e.get("galley_id") in names and e.get("mode") != "verify":
            sessions.add(e.get("session_id"))
            if e.get("agent_id"):
                agents.add(e["agent_id"])
            if e.get("engine"):
                engines.add(e["engine"])
    return sessions - {None}, agents, engines


def verify_sessions(root, galley, ticket):
    """Sessions recorded under a verification ticket issued for this galley, or None if no such ticket."""
    tdir = telemetry_dir(root)
    names = {galley.id, galley.name}
    issued = [v for v in read_jsonl(os.path.join(tdir, "verifications.jsonl"))
              if v.get("ticket") == ticket and v.get("galley_id") in names]
    if not issued:
        return None
    sessions = set()
    for e in read_jsonl(os.path.join(tdir, "executions.jsonl")):
        if e.get("ticket") == ticket and e.get("mode") == "verify":
            sessions.add(e.get("session_id"))
    return sessions - {None}


def verify_mode_sessions(root, galley):
    names = {galley.id, galley.name}
    return {e.get("session_id") for e in read_jsonl(os.path.join(telemetry_dir(root), "executions.jsonl"))
            if e.get("galley_id") in names and e.get("mode") == "verify"} - {None}


def builder_recorded(root, galley):
    """True when local telemetry records at least one engine building this galley."""
    names = {galley.id, galley.name}
    return any(e.get("galley_id") in names and e.get("mode") != "verify" and e.get("engine")
               for e in read_jsonl(os.path.join(telemetry_dir(root), "executions.jsonl")))


def achieved_level(root, galley, v):
    """(level | None, reasons) — the strongest level the verdict's evidence establishes."""
    sessions, agents, engines = builder_evidence(root, galley)
    reasons = []
    by = v.get("verified-by")
    if by and by not in engines:
        # Telemetry is local: a clone knows only the configured build engine. Without a record of who built the
        # galley, "a different engine" is only a claim, so it stops short of the high and critical floors.
        if not builder_recorded(root, galley) and not v.get("builders-attested-by"):
            return "context-session", reasons + [
                "no record of which engines built this galley (no local telemetry for it here) — run the gate where "
                "it was built, or have a human add builders-attested-by:"]
        if v.get("verification-approved-by"):
            return "engine+human", reasons
        return "engine", reasons + ["no verification-approved-by: (needed for engine+human)"]
    if by:
        proj = project_engine(root, "build") or default_engine()
        if by == proj:
            reasons.append("verified-by '%s' equals engines.build — the builder cannot verdict its own work" % by)
        else:
            reasons.append("verified-by '%s' built a slug of this galley (%s)" % (by, ", ".join(sorted(engines))))
    agent = v.get("verified-agent")
    if not agent:
        reasons.append("same engine: verified-agent: is required")
        return None, reasons
    if agent in agents:
        reasons.append("verified-agent '%s' also built this galley" % agent)
        return None, reasons
    ref = v.get("verified-session")
    if not ref:
        reasons.append("a different agent alone is not independent: verified-session: is required")
        return None, reasons
    ticketed = verify_sessions(root, galley, ref)
    if ticketed is not None:
        if not ticketed:
            reasons.append("verification ticket %s has no recorded session" % ref)
            return None, reasons
        if ticketed & sessions:
            reasons.append("verification ticket %s ran in a builder session" % ref)
            return None, reasons
        return "context-session", reasons
    if ref in sessions:
        reasons.append("verified-session %s is a builder session" % ref)
        return None, reasons
    if ref not in verify_mode_sessions(root, galley):
        reasons.append("verified-session %s is not a recorded verify-mode session" % ref)
        return None, reasons
    reasons.append("session %s is fresh but has no verification ticket (no independent context)" % ref)
    return "agent-session", reasons


def independence_problems(root, galley, sec):
    v = verdict_fields(sec)
    if not v.get("verified-by"):
        return []          # reported by the caller as a missing verified-by:
    need, risk = required_level(root, galley)
    got, reasons = achieved_level(root, galley, v)
    if got is not None and level_rank(got) >= level_rank(need):
        return []
    msg = "verdict independence is %s; risk %s requires %s" % (got or "none", risk, need)
    return [msg] + ["  " + r for r in reasons]


# ─── verify (issue a ticket, print or dispatch) ──────────────────────────────

def artefacts(project, galley):
    """What the verifier is given: the spec, the run sheet and review.md (where the Verdict goes).
    Not slug files — their Evidence and Signals are builder commentary (skills/verify.md)."""
    out = [galley.path]
    for fn in ("run-sheet.md", "review.md"):
        p = os.path.join(galley.dir, fn)
        if os.path.isfile(p):
            out.append(p)
    return [os.path.relpath(p, project.root) for p in out]


def dispatch_command(root, engine):
    """An adapter-declared command for the engine: adapter.json "dispatch": {"engine", "command"}."""
    for base in (os.path.join(root, ".codepress", "system", "adapters"), os.path.join(HERE, "..", "adapters")):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            try:
                with open(os.path.join(base, name, "adapter.json"), encoding="utf-8") as fh:
                    spec = json.load(fh)
            except (OSError, ValueError):
                continue
            d = spec.get("dispatch") if isinstance(spec.get("dispatch"), dict) else {}
            if d.get("engine") == engine and isinstance(d.get("command"), list) and d["command"]:
                return [str(x) for x in d["command"]]
    return None


def cmd_verify(root, project, galley, run):
    engine, source = resolve_engine(root, "verifier", galley)
    ticket = uuid.uuid4().hex[:12]
    files = artefacts(project, galley)
    tdir = telemetry_dir(root)
    prompt = ["# Verify galley %s" % galley.id, "",
              "You are the independent verifier. Read only these files — the spec and its artefacts.",
              "Do not read build history: git log, diffs of past commits, telemetry or transcripts.", ""]
    prompt += ["- %s" % f for f in files]
    prompt += ["", "Follow .codepress/system/skills/verify.md and write ## Verdict in review.md with:",
               "verified-by: %s" % engine, "verified-on: <YYYY-MM-DD>", "verified-agent: <your agent role>",
               "verified-model: <your model>", "verified-session: %s" % ticket]
    capture_off = (config_block(root, "telemetry").get("capture") == "off")
    if not capture_off:
        os.makedirs(os.path.join(tdir, "verify"), exist_ok=True)
        rec = {"schema_version": 1, "kind": "verification", "at": _now(), "galley_id": galley.id,
               "ticket": ticket, "engine": engine, "mode": "verify", "inputs": files}
        with open(os.path.join(tdir, "verifications.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        pfile = os.path.join(tdir, "verify", ticket + ".md")
        with open(pfile, "w", encoding="utf-8") as fh:
            fh.write("\n".join(prompt) + "\n")
    env = {"CODEPRESS_GALLEY": galley.id, "CODEPRESS_MODE": "verify", "CODEPRESS_VERIFY_TICKET": ticket}
    print("verify %s — engine %s (%s), ticket %s" % (galley.id, engine or "(none)", source, ticket))
    print("  inputs (spec + artefacts only):")
    for f in files:
        print("    %s" % f)
    if capture_off:
        print("  ! telemetry capture is off: the session cannot be evidenced, so only engine-level")
        print("    independence (a different engine) can satisfy the verdict gate. At high or critical risk a human")
        print("    must also add builders-attested-by: to the Verdict.")
    cmd = dispatch_command(root, engine)
    print("  environment: " + " ".join("%s=%s" % kv for kv in sorted(env.items())))
    if not run or cmd is None:
        if cmd is None:
            print("  no dispatch command is declared for engine '%s' — start a fresh %s session with the" % (engine, engine))
            print("  environment above and give it the prompt in %s" %
                  (os.path.relpath(os.path.join(tdir, "verify", ticket + ".md"), root) if not capture_off else "this output"))
        else:
            print("  dispatch: %s < <prompt>   (run with --run)" % " ".join(cmd))
        if capture_off:
            print("")
            print("\n".join(prompt))
        return 0
    full = dict(os.environ)
    full.update(env)
    print("  dispatching: %s" % " ".join(cmd))
    with open(os.path.join(tdir, "verify", ticket + ".md"), encoding="utf-8") as fh:
        rc = subprocess.call(cmd, cwd=root, env=full, stdin=fh)
    return rc


def _now():
    import datetime as dt
    t = dt.datetime.now(dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (t.microsecond // 1000)


# ─── main ────────────────────────────────────────────────────────────────────

def load(root):
    import lint
    schema = lint.Schema()
    return lint.Project(root, schema)


def find(project, galley, slug=None):
    g = project.galley_by_name(galley)
    if g is None:
        raise SystemExit("✗ no galley '%s'" % galley)
    if slug is None:
        return g, None
    for s in g.slugs:
        if slug in s.names():
            return g, s
    raise SystemExit("✗ no slug '%s' in galley %s" % (slug, g.id))


def main(argv=None):
    p = argparse.ArgumentParser(prog="codepress route")
    p.add_argument("--root", default=".")
    sub = p.add_subparsers(dest="cmd")
    e = sub.add_parser("engine")
    e.add_argument("stage")
    e.add_argument("--galley")
    e.add_argument("--slug")
    r = sub.add_parser("route")
    r.add_argument("galley")
    r.add_argument("slug", nargs="?")
    r.add_argument("--json", action="store_true")
    h = sub.add_parser("handoff")
    h.add_argument("galley")
    h.add_argument("slug")
    v = sub.add_parser("verify")
    v.add_argument("galley")
    v.add_argument("--run", action="store_true")
    i = sub.add_parser("independence")
    i.add_argument("galley")
    args = p.parse_args(argv)
    root = os.path.abspath(args.root)
    if args.cmd is None:
        p.print_help()
        return 2
    project = load(root)
    if args.cmd == "engine":
        g, s = (find(project, args.galley, args.slug) if args.galley else (None, None))
        print(resolve_engine(root, args.stage, g, s)[0])
        return 0
    if args.cmd == "route":
        g, s = find(project, args.galley, args.slug)
        cfg = routing_config(root)
        plans = [plan_slug(root, g, x, cfg) for x in ([s] if s else g.slugs)]
        if args.json:
            print(json.dumps({"galley": g.id, "slugs": plans}, indent=2, sort_keys=True))
            return 0
        for pl in plans:
            print("%-34s %-10s %-8s %s" % (pl["slug"], pl["engine"] or "-", pl["risk"],
                                           ", ".join("%s%s" % (a["agent"], " (%s)" % a["model"] if a["model"] else "")
                                                     for a in pl["agents"])))
        return 0
    if args.cmd == "handoff":
        g, s = find(project, args.galley, args.slug)
        print(handoff(root, project, g, s))
        return 0
    if args.cmd == "verify":
        g, _ = find(project, args.galley)
        return cmd_verify(root, project, g, args.run)
    if args.cmd == "independence":
        g, _ = find(project, args.galley)
        import lint
        sec = lint.section_text(g.review or "", "Verdict") or ""
        sec = lint.strip_html_comments(sec)
        for line in independence_problems(root, g, sec):
            print(line)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
