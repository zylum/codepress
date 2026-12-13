#!/usr/bin/env python3
"""`codepress statusline` — one line of delivery context for any tool's status bar.

Tool-agnostic: prints the active galley and slug from CodePress artefacts only.
Adapters may decorate it (e.g. model, context %) from their own inputs.
Never fails loudly: a status bar must not break the host tool.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ORDER = ["building", "verifying", "shaped", "proposed"]


def active_galley(project, schema, wanted):
    rows = []
    for g in project.galleys:
        canon = schema.canon("galley", g.status)[0] if g.status else None
        rows.append((g, canon or g.status))
    if wanted:
        for g, st in rows:
            if wanted in (g.id, g.name):
                return g, st, 0
    for want in ORDER:
        hits = [(g, st) for g, st in rows if st == want]
        if hits:
            return hits[0][0], hits[0][1], len(hits) - 1
    return None, None, 0


def active_slug(schema, galley, wanted):
    slugs = []
    for s in galley.slugs:
        slugs.append((s, schema.canon("slug", s.status)[0] if s.status else "open"))
    if wanted:
        for s, st in slugs:
            if wanted in s.names():
                return s, st
    for s, st in slugs:
        if st == "building":
            return s, st
    settled = {n for s, st in slugs if st in ("closed", "dropped") for n in s.names()}
    for s, st in slugs:
        deps = s.fm.get("depends_on") or []
        if st == "open" and all(d in settled for d in deps):
            return s, st
    return None, None


def line(root):
    import lint  # noqa: E402 — sibling module
    schema = lint.Schema()
    project = lint.Project(root, schema)
    g, st, more = active_galley(project, schema, os.environ.get("CODEPRESS_GALLEY"))
    if g is None:
        return "CodePress · no active galley"
    out = "CodePress · %s [%s]" % (g.id, st)
    if more:
        out += " (+%d)" % more
    s, sst = active_slug(schema, g, os.environ.get("CODEPRESS_SLUG"))
    if s is not None:
        out += " · %s [%s]" % (s.id, sst)
    try:
        import inbox  # noqa: E402 — sibling module
        n = inbox.build(root)["count"]
        if n:
            out += " · \u2691 %d need%s you" % (n, "" if n != 1 else "s")
    except Exception:
        pass
    return out


def main(argv=None):
    root = (argv or sys.argv[1:] or ["."])[0]
    try:
        print(line(root))
    except Exception:  # a status bar must never error
        print("CodePress")
    return 0


if __name__ == "__main__":
    sys.exit(main())
