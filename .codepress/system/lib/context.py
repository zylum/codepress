#!/usr/bin/env python3
"""Task context manifest for one slug — standard library only (3.8+).

    context.py <galley> <slug> [--json] [--max-optional N] [--root DIR]

The manifest says what an agent should load to execute a slug, and what it may skip. It is a
list of references (path, size, why), not a copy of the documents: nothing is loaded for you.
It is deterministic: the same files give byte-identical output (no timestamps, sorted, no
randomness). Token figures are an estimate (bytes / 4), labelled as such.

Context roles:
  mandatory   the slug, its galley, the evidence of slugs it depends on, and knowledge that the
              slug or galley names explicitly (a `knowledge/...` path or a [[wikilink]])
  optional    knowledge matched by keywords (decision, pattern, concept), signals of this galley,
              and the procedure and Definition of Done. Capped at --max-optional (default 5) for
              knowledge matches, best score first.
"""

import argparse
import fnmatch
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import miniyaml  # noqa: E402
import routing  # noqa: E402
import lint  # noqa: E402

KNOWLEDGE_KINDS = ("decisions", "patterns", "concepts")
STOP = set("this that with from have will into when then than they them their there what which while "
           "slug galley test tests should must does done make adds using used uses each only also "
           "more most some such over under about after before".split())
CONSTRAINT_CAP = 1500


def est_tokens(nbytes):
    return (nbytes + 3) // 4


def tokens_of(text):
    return set(w for w in re.findall(r"[a-z][a-z0-9]{3,}", (text or "").lower()) if w not in STOP)


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def knowledge_docs(root):
    """(kind, relpath, fm, body) for decisions, patterns and concepts, sorted by path."""
    out = []
    kdir = os.path.join(root, ".codepress", "knowledge")
    for kind in KNOWLEDGE_KINDS:
        base = os.path.join(kdir, kind)
        for dp, dns, fns in os.walk(base):
            dns.sort()
            for fn in sorted(fns):
                if not fn.endswith(".md"):
                    continue
                p = os.path.join(dp, fn)
                text = read(p)
                if text is None:
                    continue
                try:
                    fm, body = miniyaml.frontmatter(text)
                except miniyaml.YamlError:
                    fm, body = {}, text
                out.append((kind, os.path.relpath(p, root).replace(os.sep, "/"), fm or {}, body))
    out.sort(key=lambda d: d[1])
    return out


def explicit_refs(text, rel, stem):
    """True when `text` names this doc by a knowledge path or a [[wikilink]]."""
    short = rel.split(".codepress/knowledge/", 1)[-1]  # e.g. patterns/retry.md
    if rel in text or ("knowledge/" + short) in text:
        return True
    return bool(re.search(r"\[\[%s(\|[^\]]*)?\]\]" % re.escape(stem), text))


def list_field(fm, key):
    v = fm.get(key)
    if isinstance(v, list):
        return [str(x) for x in v]
    return [str(v)] if v else []


def build(root, galley_name, slug_name, max_optional=5):
    project = routing.load(root)
    g, s = routing.find(project, galley_name, slug_name)
    rel = project.rel
    plan = routing.plan_slug(root, g, s)
    spec_text = (g.text or "") + "\n" + (s.text or "")

    # ---- what the slug itself says -------------------------------------------------
    constraints = lint.section_text(g.body, "Constraints")
    constraints = lint.strip_html_comments(constraints or "").strip()
    if len(constraints) > CONSTRAINT_CAP:
        constraints = constraints[:CONSTRAINT_CAP].rstrip() + " …(truncated; see galley.md)"
    purpose = lint.strip_html_comments(lint.section_text(s.body, "Purpose") or "").strip()
    acceptance = [{"id": a["id"], "kind": a["kind"], "ref": a["payload"], "ticked": a["ticked"],
                   "text": a["text"]} for a in s.acs]
    tests = sorted(set(a["payload"].split("::")[0] for a in s.acs if a["kind"] == "test"))
    deps = [str(d) for d in (s.fm.get("depends_on") or [])]

    refs, seen = [], set()

    def add(path, kind, role, why, load="full", nbytes=None):
        if path in seen:
            return
        seen.add(path)
        b = size(os.path.join(root, path)) if nbytes is None else nbytes
        refs.append({"path": path, "kind": kind, "role": role, "why": why, "load": load,
                     "bytes": b, "est_tokens": est_tokens(b)})

    add(rel(s.path), "slug", "mandatory", "the task and its acceptance checklist")
    add(rel(g.path), "galley", "mandatory", "parent spec: problem, constraints, approach")

    by = {n: x for x in g.slugs for n in x.names()}
    for d in deps:
        dep = by.get(d)
        if dep is None:
            continue
        ev = lint.strip_html_comments(lint.section_text(dep.body, "Evidence") or "").strip()
        if ev:
            add(rel(dep.path) + "#Evidence", "dependency", "mandatory",
                "evidence of %s (%s), which this slug depends on" % (d, dep.status or "unknown"),
                load="section: Evidence", nbytes=len(ev.encode("utf-8")))

    # ---- knowledge ------------------------------------------------------------------
    query = set()
    for part in (s.id, g.id, str(s.fm.get("domain") or g.fm.get("domain") or ""), purpose):
        query |= tokens_of(part.replace("-", " ").replace("_", " "))
    scope = list_field(s.fm, "paths")
    candidates = []
    for kind, path, fm, body in knowledge_docs(root):
        stem = os.path.splitext(os.path.basename(path))[0]
        if explicit_refs(spec_text, path, stem):
            add(path, kind[:-1], "mandatory", "named in the slug or galley")
            continue
        doc_tokens = tokens_of(stem.replace("-", " ").replace("_", " "))
        title = re.search(r"^#\s+(.+)$", body, flags=re.MULTILINE)
        doc_tokens |= tokens_of(title.group(1) if title else "")
        tag_tokens = set()
        for key in ("tags", "domain", "applies-to"):
            for v in list_field(fm, key):
                tag_tokens |= tokens_of(v.replace("-", " ").replace("_", " "))
        score = len(doc_tokens & query) + 2 * len(tag_tokens & query)
        if scope and any(fnmatch.fnmatch(p, g2) or g2 in p
                         for p in list_field(fm, "paths") for g2 in scope):
            score += 3
        if score >= 1:
            candidates.append((-score, path, kind[:-1], sorted((doc_tokens | tag_tokens) & query)))
    candidates.sort()
    for negscore, path, kind, hits in candidates[:max(0, max_optional)]:
        add(path, kind, "optional", "keyword match (%s)" % ", ".join(hits[:4]))

    # prior signals of this galley
    sdir = os.path.join(root, ".codepress", "knowledge", "signals")
    sigs = []
    if os.path.isdir(sdir):
        for fn in sorted(os.listdir(sdir)):
            if not fn.endswith(".md"):
                continue
            t = read(os.path.join(sdir, fn))
            try:
                fm, _ = miniyaml.frontmatter(t or "")
            except miniyaml.YamlError:
                continue
            if fm and fm.get("record") == "signal" and str(fm.get("galley") or "") == g.id:
                sigs.append(".codepress/knowledge/signals/" + fn)
    for p in sigs[:max(0, max_optional)]:
        add(p, "signal", "optional", "recorded earlier in this galley")

    cur = ".codepress/knowledge/current-state.md"
    if os.path.isfile(os.path.join(root, cur)):
        add(cur, "knowledge", "optional", "what exists today; skip for self-contained slugs")
    for p, why in ((".codepress/system/skills/build.md", "build procedure"),
                   (".codepress/system/dod.md", "global Definition of Done")):
        if os.path.isfile(os.path.join(root, p)):
            add(p, "system", "optional", why)

    # ---- totals and the baseline this replaces --------------------------------------
    mand = sum(r["est_tokens"] for r in refs if r["role"] == "mandatory")
    opt = sum(r["est_tokens"] for r in refs if r["role"] == "optional")
    base_files = [".codepress/system/principles.md", ".codepress/system/codepress.md",
                  ".codepress/system/dod.md", cur]
    base = sum(size(os.path.join(root, p)) for p in base_files)
    kdir = os.path.join(root, ".codepress", "knowledge", "patterns")
    for dp, _, fns in os.walk(kdir):
        base += sum(size(os.path.join(dp, f)) for f in fns if f.endswith(".md"))
    base += size(g.path) + size(s.path)
    baseline = est_tokens(base)

    return {
        "galley": g.id, "slug": s.id, "status": s.status,
        "engine": plan["engine"], "risk": plan["risk"], "tier": plan["tier"],
        "autonomy": s.fm.get("autonomy") or "continuous",
        "agents": [a["agent"] for a in plan["agents"]],
        "write_scope": scope, "depends_on": deps,
        "purpose": purpose, "constraints": constraints,
        "acceptance": acceptance, "tests": tests,
        "context": refs,
        "estimate": {"basis": "bytes/4, estimated", "mandatory_tokens": mand, "optional_tokens": opt,
                     "reading_order_baseline_tokens": baseline},
    }


def render_md(m):
    L = ["# Context: %s / %s" % (m["galley"], m["slug"]), "",
         "risk: %s · tier: %s · autonomy: %s · engine: %s · agents: %s"
         % (m["risk"], m["tier"], m["autonomy"], m["engine"] or "-", ", ".join(m["agents"]) or "-"), ""]
    if m["purpose"]:
        L += ["**Purpose.** " + " ".join(m["purpose"].split()), ""]
    if m["write_scope"]:
        L += ["**Write scope:** " + ", ".join("`%s`" % p for p in m["write_scope"]), ""]
    if m["constraints"]:
        L += ["## Constraints", m["constraints"], ""]
    L += ["## Acceptance"]
    for a in m["acceptance"]:
        L.append("- [%s] %s" % ("x" if a["ticked"] else " ", a["text"]))
    if m["tests"]:
        L += ["", "Test files: " + ", ".join("`%s`" % t for t in m["tests"])]
    L += ["", "## Load (references, not contents)",
          "Read the mandatory items. Read an optional item only if the task needs it.", ""]
    for role in ("mandatory", "optional"):
        rows = [r for r in m["context"] if r["role"] == role]
        L.append("### %s" % role.capitalize())
        if not rows:
            L.append("- none")
        for r in rows:
            L.append("- `%s` · %s · ~%d tok · %s" % (r["path"], r["kind"], r["est_tokens"], r["why"]))
        L.append("")
    e = m["estimate"]
    L.append("Estimate (%s): mandatory ~%d tok, optional ~%d tok. Reading-order baseline ~%d tok."
             % (e["basis"], e["mandatory_tokens"], e["optional_tokens"], e["reading_order_baseline_tokens"]))
    return "\n".join(L) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="codepress context")
    p.add_argument("galley")
    p.add_argument("slug")
    p.add_argument("--root", default=".")
    p.add_argument("--json", action="store_true")
    p.add_argument("--max-optional", type=int, default=5)
    args = p.parse_args(argv)
    m = build(os.path.abspath(args.root), args.galley, args.slug, args.max_optional)
    if args.json:
        print(json.dumps(m, indent=2, sort_keys=True))
    else:
        sys.stdout.write(render_md(m))
    return 0


if __name__ == "__main__":
    sys.exit(main())
