#!/usr/bin/env python3
"""Review intelligence and governed Learning / Optimisation loops — standard library only (3.8+).

    intelligence.py findings [--json]                  every finding across galleys
    intelligence.py analyse [--min-galleys N] [--dry-run]
                                                       recurring findings + signals → proposed candidates
    intelligence.py list                               candidates and recommendations by status
    intelligence.py approve <id> --by NAME             human approval (signs the proposed change)
    intelligence.py reject <id> --by NAME --reason R
    intelligence.py adopt <id>                         apply an approved change as a new version
    intelligence.py evaluate <id>                      before / after on the same metric definitions

Candidates and recommendations are pattern files in knowledge/patterns/ (the existing convention),
frontmatter `kind: pattern | optimisation`. Lifecycle:

    proposed ──approve──▶ approved ──adopt──▶ adopted ──evaluate──▶ evaluated
        └──reject──▶ rejected

Nothing changes agent instructions, skills, models, routing, policy, rules or knowledge except
`adopt` of an `approved` file whose proposed change still matches what was approved (sha256).
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402

FINDING_SCHEMA = miniyaml.load(os.path.join(HERE, "..", "schema", "finding.schema.yaml"))
CATEGORIES = list(FINDING_SCHEMA["fields"]["category"]["values"])
STATUSES = ["proposed", "approved", "rejected", "adopted", "evaluated"]
# Categories whose remedy is a change to how agents run (Optimisation loop); the rest are
# lessons for knowledge or rules (Learning loop).
OPT_TARGET = {"agent-behaviour": "agent", "cost": "model", "productivity": "routing",
              "autonomy": "policy", "human-intervention": "policy"}
METRIC_DEFINITION = "v1"
FRONT_ORDER = ["id", "kind", "status", "target", "category", "class", "version", "created", "change_path",
               "change_sha256", "approved_by", "approved_on", "rejected_by", "rejected_reason", "adopted_on",
               "previous_version", "baseline_galleys", "baseline", "evaluated_on", "after", "result",
               "data_quality", "provenance"]


def today():
    fixed = os.environ.get("CODEPRESS_TODAY")
    return fixed if fixed else dt.date.today().isoformat()


# ─── findings ────────────────────────────────────────────────────────────────

def findings_block(review_text):
    """(list | None, error | None) — the yaml list under `## Findings`, if the block exists."""
    if not review_text:
        return None, None
    m = re.search(r"^## Findings[ \t]*\n(.*?)(?=^## |\Z)", review_text, flags=re.MULTILINE | re.DOTALL)
    if not m:
        return None, None
    body = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.DOTALL)
    f = re.search(r"```ya?ml[ \t]*\n(.*?)^```", body, flags=re.MULTILINE | re.DOTALL)
    if not f:
        return ([], None) if not body.strip() else (None, "## Findings has no ```yaml block")
    try:
        data = miniyaml.loads(f.group(1)) if f.group(1).strip() else []
    except miniyaml.YamlError as exc:
        return None, "## Findings yaml: %s" % exc
    if data is None:
        data = []
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        return None, "## Findings must be a list of mappings"
    return data, None


def finding_problems(lint, finding):
    probs = [m for _, m in lint.validate_fields(None, FINDING_SCHEMA, finding)]
    if finding.get("rework_cost") in (0, "0", 0.0):
        probs.append("rework_cost is 0 — leave it empty until cost records exist (never 0)")
    return probs


def all_findings(project):
    out = []
    for g in project.galleys:
        data, _ = findings_block(g.review)
        for f in data or []:
            out.append(dict(f, galley=g.id))
    return out


def structured_signals(project):
    sdir = os.path.join(project.cp, "knowledge", "signals")
    out = []
    if not os.path.isdir(sdir):
        return out
    for fn in sorted(os.listdir(sdir)):
        if not fn.endswith(".md"):
            continue
        try:
            with open(os.path.join(sdir, fn), encoding="utf-8") as fh:
                fm, _ = miniyaml.frontmatter(fh.read())
        except (OSError, miniyaml.YamlError):
            continue
        if fm.get("record") == "signal":
            out.append(dict(fm, _file=os.path.join("knowledge", "signals", fn)))
    return out


def lint_intelligence(lint, project, findings):
    """Q001/Q002: findings blocks; K001: governance of candidate and recommendation files."""
    for g in project.galleys:
        data, err = findings_block(g.review)
        rel = g.rel(project, "review.md")
        if err:
            findings.append(lint.Finding("Q001", lint.ERROR, rel, err))
            continue
        ids = set()
        for f in data or []:
            for msg in finding_problems(lint, f):
                findings.append(lint.Finding("Q001", lint.ERROR, rel, "finding %s: %s" % (f.get("id", "?"), msg)))
            if f.get("id") in ids:
                findings.append(lint.Finding("Q002", lint.ERROR, rel, "duplicate finding id %r" % f.get("id")))
            ids.add(f.get("id"))
    for p in patterns(project):
        fm, rel = p["fm"], p["rel"]
        st = fm.get("status")
        if st not in STATUSES:
            findings.append(lint.Finding("K001", lint.ERROR, rel, "status %r is not one of %s" % (st, "|".join(STATUSES))))
            continue
        if st in ("approved", "adopted", "evaluated") and not (fm.get("approved_by") and fm.get("approved_on")):
            findings.append(lint.Finding("K001", lint.ERROR, rel,
                                         "%s without approved_by/approved_on — use `codepress pattern approve`" % st))
        if st in ("adopted", "evaluated") and not fm.get("adopted_on"):
            findings.append(lint.Finding("K001", lint.ERROR, rel, "%s without adopted_on — use `codepress pattern adopt`" % st))


# ─── pattern files ───────────────────────────────────────────────────────────

def pattern_dir(project):
    return os.path.join(project.cp, "knowledge", "patterns")


def patterns(project):
    """Governed pattern files only: those with `kind:` (older prose patterns are left alone)."""
    out = []
    d = pattern_dir(project)
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".md") or fn.startswith("_"):
            continue
        path = os.path.join(d, fn)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            fm, body = miniyaml.frontmatter(text)
        except (OSError, miniyaml.YamlError):
            continue
        if fm.get("kind") in ("pattern", "optimisation"):
            out.append({"id": str(fm.get("id") or fn[:-3]), "path": path, "fm": fm, "body": body,
                        "rel": os.path.relpath(path, project.root)})
    return out


def find_pattern(project, pid):
    for p in patterns(project):
        if p["id"] == pid or os.path.basename(p["path"])[:-3] == pid:
            return p
    raise SystemExit("✗ no candidate or recommendation '%s' in knowledge/patterns/" % pid)


def _scalar(v):
    if v is None:
        return ""
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    s = str(v)
    if s == "" or re.search(r"(: |\s#|^[\[\]{}&*!|>'\"%@`,-]|^\s|\s$|[{}\[\],])", s) or s in ("true", "false", "null", "~"):
        return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')
    return s


def dump_frontmatter(fm):
    lines = ["---"]
    keys = [k for k in FRONT_ORDER if k in fm] + [k for k in fm if k not in FRONT_ORDER]
    for k in keys:
        v = fm[k]
        if isinstance(v, dict):
            lines.append("%s: {%s}" % (k, ", ".join("%s: %s" % (a, _scalar(b)) for a, b in v.items())))
        elif isinstance(v, list):
            if not v:
                lines.append("%s: []" % k)
            else:
                lines.append("%s:" % k)
                lines.extend("  - %s" % _scalar(x) for x in v)
        else:
            lines.append(("%s: %s" % (k, _scalar(v))).rstrip())
    lines.append("---")
    return "\n".join(lines) + "\n"


def write_pattern(path, fm, body):
    text = dump_frontmatter(fm) + body
    miniyaml.frontmatter(text)            # round-trip check: never write what we cannot read back
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


# ─── analysis ────────────────────────────────────────────────────────────────

def group_key(category, cls):
    return (category, cls or None)


def evidence_groups(project):
    """{(category, class): {"galleys": set, "refs": [..]}} from findings and categorised signals."""
    groups = {}
    for f in all_findings(project):
        if f.get("category") not in CATEGORIES:
            continue
        g = groups.setdefault(group_key(f["category"], f.get("class")), {"galleys": set(), "refs": []})
        g["galleys"].add(f["galley"])
        rel = os.path.relpath(os.path.join(project.galley_by_name(f["galley"]).dir, "review.md"), project.root)
        g["refs"].append("finding %s/%s" % (rel, f.get("id")))
    for s in structured_signals(project):
        if s.get("category") not in CATEGORIES:
            continue
        g = groups.setdefault(group_key(s["category"], s.get("failure_class")), {"galleys": set(), "refs": []})
        if s.get("galley"):
            g["galleys"].add(s["galley"])
        g["refs"].append("signal %s (%s)" % (s.get("id"), s["_file"]))
    return groups


def candidate_id(category, cls):
    return "cand-%s%s" % (category, "-" + re.sub(r"[^a-z0-9-]", "-", str(cls).lower()) if cls else "")


def analyse(project, min_galleys, dry):
    groups = evidence_groups(project)
    os.makedirs(pattern_dir(project), exist_ok=True)
    existing = {p["id"]: p for p in patterns(project)}
    written = []
    for (cat, cls), g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        if len(g["galleys"]) < min_galleys:
            continue
        pid = candidate_id(cat, cls)
        kind = "optimisation" if cat in OPT_TARGET else "pattern"
        target = OPT_TARGET.get(cat, "knowledge")
        prov = sorted(set(g["refs"]))
        p = existing.get(pid)
        if p is not None:
            if p["fm"].get("status") != "proposed":
                continue                 # approved or later: evidence is frozen with the decision
            fm = dict(p["fm"])
            if fm.get("provenance") == prov:
                continue
            fm["provenance"] = prov
            if not dry:
                write_pattern(p["path"], fm, p["body"])
            written.append(("updated", pid, len(g["galleys"])))
            continue
        fm = {"id": pid, "kind": kind, "status": "proposed", "target": target, "category": cat, "class": cls,
              "version": 1, "created": today(), "change_path": None, "provenance": prov}
        title = "%s%s" % (cat, " / " + cls if cls else "")
        body = ("\n# %s: %s\n\n## Evidence\nSeen in %d galleys: %s. See `provenance:` for every finding and signal.\n\n"
                "## Problem\n<!-- what keeps recurring, in one paragraph -->\n\n"
                "## Proposed change\n<!-- %s -->\n\n"
                "## Change\n<!-- Optional. Set change_path: in the frontmatter and put the complete new content of\n"
                "     that file in one fenced block here. Approval signs this block; adopt applies it. -->\n") % (
            "Recommendation" if kind == "optimisation" else "Pattern candidate", title, len(g["galleys"]),
            ", ".join(sorted(g["galleys"])),
            "the agent, skill, model, routing or policy change to evaluate" if kind == "optimisation"
            else "the lesson for knowledge/, or a rule file via your tool adapter")
        if not dry:
            write_pattern(os.path.join(pattern_dir(project), pid + ".md"), fm, body)
        written.append(("proposed", pid, len(g["galleys"])))
    return written


# ─── governance: approve, reject, adopt, evaluate ────────────────────────────

def change_block(body):
    m = re.search(r"^## Change[ \t]*\n(.*?)(?=^## |\Z)", body, flags=re.MULTILINE | re.DOTALL)
    if not m:
        return None
    f = re.search(r"^(```+|~~~+)[^\n]*\n(.*?)^\1[ \t]*$", m.group(1), flags=re.MULTILINE | re.DOTALL)
    return f.group(2) if f else None


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else None


def safe_change_path(project, rel):
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or ".." in rel.split("/"):
        return None
    full = os.path.normpath(os.path.join(project.root, rel))
    return full if full.startswith(project.root + os.sep) else None


def cmd_approve(project, pid, by):
    if not by:
        raise SystemExit("✗ approve needs --by <name>")
    p = find_pattern(project, pid)
    fm = dict(p["fm"])
    if fm.get("status") != "proposed":
        print("✗ %s is %s — only a proposed candidate can be approved" % (pid, fm.get("status")))
        return 1
    if fm.get("change_path") and change_block(p["body"]) is None:
        print("✗ %s names change_path but has no fenced block under ## Change" % pid)
        return 1
    fm.update({"status": "approved", "approved_by": by, "approved_on": today()})
    if fm.get("change_path"):
        fm["change_sha256"] = sha(change_block(p["body"]))
    write_pattern(p["path"], fm, p["body"])
    print("✓ %s approved by %s%s" % (pid, by, " (change to %s signed)" % fm["change_path"] if fm.get("change_path") else ""))
    return 0


def cmd_reject(project, pid, by, reason):
    if not by or not reason:
        raise SystemExit("✗ reject needs --by <name> and --reason <why>")
    p = find_pattern(project, pid)
    fm = dict(p["fm"])
    if fm.get("status") not in ("proposed", "approved"):
        print("✗ %s is %s — it can no longer be rejected" % (pid, fm.get("status")))
        return 1
    fm.update({"status": "rejected", "rejected_by": by, "rejected_reason": reason})
    write_pattern(p["path"], fm, p["body"])
    print("✓ %s rejected by %s" % (pid, by))
    return 0


def done_galleys(project):
    out = []
    for g in project.galleys:
        st = project.schema.canon("galley", g.status)[0] if g.status else None
        if st == "done":
            out.append(g)
    return out


def metrics(project, galleys, category, cls, since=None):
    """Metric definition v1, applied identically to baseline and after:
       recurrence_rate = matching findings + signals per galley; tokens_per_slug = mean measured
       input+output tokens per slug of these galleys (null without telemetry).
       `since` (the adoption date) bounds the after window: a signal created before it is evidence the
       lesson came from, not a recurrence, so it is left out; an undated signal is left out and named.
       Findings carry no date — they are counted, and named when their galley started before `since`."""
    names = {n for g in galleys for n in (g.id, g.name)}
    started = {n: str(g.fm.get("created") or "") for g in galleys for n in (g.id, g.name)}
    dq = []
    n = len(galleys)
    hits = 0
    early = set()
    for f in all_findings(project):
        if f["galley"] in names and f.get("category") == category and (cls is None or f.get("class") == cls):
            hits += 1
            if since and not (started.get(f["galley"]) and started[f["galley"]] >= since):
                early.add(f["galley"])
    pre = undated = 0
    for s in structured_signals(project):
        if s.get("galley") in names and s.get("category") == category and (cls is None or s.get("failure_class") == cls):
            created = str(s.get("created") or "")
            if since and not created:
                undated += 1
            elif since and created < since:
                pre += 1
            else:
                hits += 1
    if pre:
        dq.append("%d matching signal(s) created before adoption (%s) left out: they are the evidence, not a recurrence"
                  % (pre, since))
    if undated:
        dq.append("%d matching signal(s) without a created date left out" % undated)
    if early:
        dq.append("findings are undated: %s started before adoption, so its findings may predate it"
                  % ", ".join(sorted(early)))
    rate = round(hits / float(n), 3) if n else None
    if not n:
        dq.append("no galleys in this window")
    tokens = None
    tpath = os.path.join(project.root, ".codepress", "telemetry", "executions.jsonl")
    if os.path.isfile(tpath):
        per_slug = {}
        with open(tpath, encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("galley_id") in names and e.get("slug_id") and e.get("usage_source") == "native":
                    u = e.get("usage") or {}
                    if u.get("input_tokens") is not None and u.get("output_tokens") is not None:
                        k = (e["galley_id"], e["slug_id"])
                        per_slug[k] = per_slug.get(k, 0) + u["input_tokens"] + u["output_tokens"]
        if per_slug:
            tokens = int(sum(per_slug.values()) / len(per_slug))
    if tokens is None:
        dq.append("tokens_per_slug unavailable (no native telemetry for these galleys)")
    return {"definition": METRIC_DEFINITION, "galleys": n, "recurrence_rate": rate, "tokens_per_slug": tokens}, dq


def cmd_adopt(project, pid):
    p = find_pattern(project, pid)
    fm = dict(p["fm"])
    if fm.get("status") != "approved" or not fm.get("approved_by"):
        print("✗ %s is %s — only an approved recommendation can be adopted. Nothing was changed."
              % (pid, fm.get("status")))
        return 1
    target_rel = fm.get("change_path")
    version = int(fm.get("version") or 1)
    if target_rel:
        full = safe_change_path(project, target_rel)
        if full is None:
            print("✗ change_path %r is not a path inside the project. Nothing was changed." % target_rel)
            return 1
        content = change_block(p["body"])
        if content is None or sha(content) != fm.get("change_sha256"):
            print("✗ the ## Change block differs from what was approved (sha256). Re-approve it. Nothing was changed.")
            return 1
        vdir = os.path.join(pattern_dir(project), "versions", p["id"])
        os.makedirs(vdir, exist_ok=True)
        prev_rel = None
        if os.path.isfile(full):
            prev = os.path.join(vdir, "v%d-%s" % (version, os.path.basename(full)))
            with open(full, encoding="utf-8") as src, open(prev, "w", encoding="utf-8") as dst:
                dst.write(src.read())
            prev_rel = os.path.relpath(prev, project.root)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
        fm["previous_version"] = prev_rel or "none (file was new)"
    base = done_galleys(project)
    baseline, dq = metrics(project, base, fm.get("category"), fm.get("class"))
    fm.update({"status": "adopted", "version": version + 1, "adopted_on": today(),
               "baseline_galleys": sorted(g.id for g in base), "baseline": baseline, "data_quality": dq})
    write_pattern(p["path"], fm, p["body"])
    print("✓ %s adopted as version %d%s" % (pid, version + 1, " — wrote %s" % target_rel if target_rel else ""))
    print("  baseline (%s, %d galleys): %s" % (METRIC_DEFINITION, baseline["galleys"], json.dumps(baseline, sort_keys=True)))
    return 0


def cmd_evaluate(project, pid):
    p = find_pattern(project, pid)
    fm = dict(p["fm"])
    if fm.get("status") != "adopted":
        print("✗ %s is %s — only an adopted recommendation can be evaluated" % (pid, fm.get("status")))
        return 1
    base = fm.get("baseline") or {}
    if base.get("definition") != METRIC_DEFINITION:
        print("✗ baseline uses metric definition %r, this CodePress measures %r — not comparable"
              % (base.get("definition"), METRIC_DEFINITION))
        return 1
    before = set(fm.get("baseline_galleys") or [])
    later = [g for g in done_galleys(project) if g.id not in before]
    if not later:
        print("→ %s: no galley has finished since adoption — nothing to compare yet" % pid)
        return 0
    after, dq = metrics(project, later, fm.get("category"), fm.get("class"), since=str(fm.get("adopted_on") or ""))
    b, a = base.get("recurrence_rate"), after.get("recurrence_rate")
    if a is None or b is None:
        result = "inconclusive"
    elif a < b:
        result = "improved"
    elif a > b:
        result = "worse"
    else:
        result = "unchanged"
    fm.update({"status": "evaluated", "evaluated_on": today(), "after": after, "result": result,
               "data_quality": list(fm.get("data_quality") or []) + ["after: " + x for x in dq]})
    write_pattern(p["path"], fm, p["body"])
    print("✓ %s evaluated: %s — recurrence %s → %s per galley (%d → %d galleys, definition %s)"
          % (pid, result, b, a, base.get("galleys", 0), after["galleys"], METRIC_DEFINITION))
    return 0


# ─── main ────────────────────────────────────────────────────────────────────

def load(root):
    import lint
    return lint, lint.Project(root, lint.Schema())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress pattern")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd")
    f = sub.add_parser("findings")
    f.add_argument("--json", action="store_true")
    a = sub.add_parser("analyse")
    a.add_argument("--min-galleys", type=int, default=2)
    a.add_argument("--dry-run", action="store_true")
    sub.add_parser("list")
    ap_ = sub.add_parser("approve")
    ap_.add_argument("id")
    ap_.add_argument("--by")
    r = sub.add_parser("reject")
    r.add_argument("id")
    r.add_argument("--by")
    r.add_argument("--reason")
    ad = sub.add_parser("adopt")
    ad.add_argument("id")
    ev = sub.add_parser("evaluate")
    ev.add_argument("id")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 2
    lint, project = load(os.path.abspath(args.root))
    if args.cmd == "findings":
        rows = all_findings(project)
        if args.json:
            print(json.dumps({"schema": "codepress.findings", "schema_version": 1, "findings": rows},
                             indent=2, sort_keys=True, default=str))
        else:
            for x in rows:
                print("%-24s %-4s %-8s %-18s %-7s %s" % (x["galley"], x.get("id"), x.get("severity"), x.get("category"),
                                                        x.get("source"), x.get("class") or ""))
            print("%d finding(s)" % len(rows))
        return 0
    if args.cmd == "analyse":
        out = analyse(project, max(1, args.min_galleys), args.dry_run)
        for what, pid, n in out:
            print("  %s %-9s %s  (%d galleys)" % ("+" if what == "proposed" else "~", what, pid, n))
        print("%s%d candidate(s) %s — each is status: proposed until a human runs `codepress pattern approve`"
              % ("(dry run) " if args.dry_run else "", len(out), "would change" if args.dry_run else "written"))
        return 0
    if args.cmd == "list":
        rows = patterns(project)
        for p in rows:
            fm = p["fm"]
            print("%-40s %-12s %-10s %-9s v%s" % (p["id"], fm.get("kind"), fm.get("status"), fm.get("target"), fm.get("version")))
        print("%d governed pattern file(s)" % len(rows))
        return 0
    if args.cmd == "approve":
        return cmd_approve(project, args.id, args.by)
    if args.cmd == "reject":
        return cmd_reject(project, args.id, args.by, args.reason)
    if args.cmd == "adopt":
        return cmd_adopt(project, args.id)
    if args.cmd == "evaluate":
        return cmd_evaluate(project, args.id)
    return 2


if __name__ == "__main__":
    sys.exit(main())
