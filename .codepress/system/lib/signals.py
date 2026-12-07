#!/usr/bin/env python3
"""Signals: capture an observation in one step, and show whether the lessons held.

    signals.py --root . add "<what happened>" [--class C] [--category C] [--caught-by X]
                                               [--should-have-been-caught-by Y] [--action A]
                                               [--galley G] [--slug S]
    signals.py --root . summary [--galley G]
    signals.py --root . lessons            # short list printed when a galley is created

A signal is a structured record in .codepress/knowledge/signals/ (schema/signal.schema.yaml).
`add` fills the parts a person should not have to type: the date, an id, and the galley and
slug being worked on. It then says whether this kind of failure was seen before, and whether
the earlier fix held. Standard library only.
"""
import argparse
import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import miniyaml  # noqa: E402

ACTIONS = ("undecided", "new-gate", "pattern", "accepted-risk")


def signals_dir(root):
    return os.path.join(root, ".codepress", "knowledge", "signals")


def load(root):
    """Structured signal records, oldest first: [(path, frontmatter, title)]."""
    d = signals_dir(root)
    out = []
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        if not fn.endswith(".md") or not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as fh:
                fm, body = miniyaml.frontmatter(fh.read())
        except (miniyaml.YamlError, OSError, UnicodeDecodeError):
            continue
        if fm.get("record") != "signal":
            continue
        m = re.search(r"^# Signal:\s*(.+?)\s*$", body, flags=re.MULTILINE)
        out.append((p, fm, m.group(1) if m else fn))
    out.sort(key=lambda r: (str(r[1].get("created") or ""), os.path.basename(r[0])))
    return out


def recurrences(records):
    """{id: [earlier resolved records of the same failure_class]}: fixes that did not hold."""
    seen = {}
    out = {}
    for rec in records:
        fm = rec[1]
        cls = str(fm.get("failure_class") or "")
        if not cls or cls == "unclassified":
            continue
        earlier = [r for r in seen.get(cls, []) if r[1].get("status") == "resolved"]
        if earlier:
            out[str(fm.get("id"))] = earlier
        seen.setdefault(cls, []).append(rec)
    return out


def context(root):
    """(galley, slug) being worked on: env, else the telemetry context, else none."""
    g = os.environ.get("CODEPRESS_GALLEY")
    if g:
        return g, os.environ.get("CODEPRESS_SLUG") or ""
    try:
        import telemetry
        store = telemetry.Store(root, telemetry.load_config(root))
        g, s, _ = telemetry.resolve_context(store)
        return g or "", s or ""
    except Exception:
        return "", ""


def slugify(text, n=6):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words[:n]) or "signal"


def cmd_add(root, a):
    text = " ".join(a.text).strip()
    if not text:
        print("✗ Say what happened: codepress signal \"<observation>\"", file=sys.stderr)
        return 1
    if a.action not in ACTIONS:
        print("✗ --action must be one of %s" % ", ".join(ACTIONS), file=sys.stderr)
        return 1
    today = dt.date.today().isoformat()
    galley, slug = a.galley, a.slug
    if galley is None and slug is None:
        galley, slug = context(root)
    records = load(root)
    used = set(str(r[1].get("id")) for r in records)
    letter = "abcdefghijklmnopqrstuvwxyz"
    sid = next(("sig-%s-%s" % (today, c) for c in letter if "sig-%s-%s" % (today, c) not in used),
               "sig-%s-%d" % (today, len(used)))
    cls = a.failure_class or "unclassified"
    d = signals_dir(root)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "%s-%s.md" % (today, slugify(text)))
    if os.path.exists(path):
        path = path[:-3] + "-" + sid.rsplit("-", 1)[1] + ".md"
    lines = ["---", "record: signal", "id: %s" % sid, "created: %s" % today]
    lines.append("galley: %s" % galley if galley else "galley:")
    lines.append("slug: %s" % slug if slug else "slug:")
    if a.category:
        lines.append("category: %s" % a.category)
    lines += ["failure_class: %s" % cls,
              "caught_by: %s" % a.caught_by,
              "should_have_been_caught_by: %s" % a.should,
              "action: %s" % a.action,
              "status: open",
              "---", "", "# Signal: %s" % text, ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("✓ Signal %s captured: %s" % (sid, os.path.relpath(path, root)))
    where = "galley %s" % galley if galley else "no galley (set CODEPRESS_GALLEY, or pass --galley)"
    if slug:
        where += ", slug %s" % slug
    print("  from: %s" % where)
    if cls == "unclassified":
        print("  Give it a --class (e.g. silent-failure, stale-state, format-drift) so recurrences can be counted.")
    else:
        same = [r for r in records if str(r[1].get("failure_class")) == cls]
        held = [r for r in same if r[1].get("status") == "resolved"]
        if held:
            print("  ⚠ Seen before and marked fixed, so that fix did not hold:")
            for r in held:
                print("    %s — %s (resolved by %s)" % (r[1].get("id"), r[2], r[1].get("resolved_by") or "?"))
        elif same:
            print("  Seen before (still open): %s" % ", ".join(str(r[1].get("id")) for r in same))
    if a.action == "undecided":
        print("  Decide its action before the galley closes: new-gate, pattern or accepted-risk.")
    return 0


def cmd_summary(root, a):
    records = load(root)
    if a.galley:
        records = [r for r in records if str(r[1].get("galley") or "") == a.galley]
    if not records:
        print("No signal records%s. Capture one: codepress signal \"<what happened>\"" % (
            " for galley " + a.galley if a.galley else ""))
        return 0
    rec = recurrences(load(root))
    by_status = {}
    for _, fm, _ in records:
        by_status[str(fm.get("status"))] = by_status.get(str(fm.get("status")), 0) + 1
    print("Signals%s: %d recorded — %d open, %d resolved, %d dropped" % (
        " for " + a.galley if a.galley else "", len(records), by_status.get("open", 0),
        by_status.get("resolved", 0), by_status.get("dropped", 0)))
    resolved = [r for r in records if r[1].get("status") == "resolved"]
    broke = set()
    for sid, earlier in rec.items():
        for r in earlier:
            broke.add(str(r[1].get("id")))
    if resolved:
        held = [r for r in resolved if str(r[1].get("id")) not in broke]
        print("Fixes: %d of %d resolved signals have not recurred" % (len(held), len(resolved)))
    undecided = [r for r in records if r[1].get("action") == "undecided" and r[1].get("status") == "open"]
    if undecided:
        print("\nNeeds a decision (new-gate, pattern or accepted-risk):")
        for _, fm, title in undecided:
            print("  %s  %s" % (fm.get("id"), title))
    recurred = [r for r in records if str(r[1].get("id")) in rec]
    if recurred:
        print("\nRecurred after a fix:")
        for _, fm, title in recurred:
            print("  %s  %s  (class %s; earlier: %s)" % (fm.get("id"), title, fm.get("failure_class"),
                                                     ", ".join(str(r[1].get("id")) for r in rec[str(fm.get("id"))])))
    opened = [r for r in records if r[1].get("status") == "open" and r[1].get("action") != "undecided"]
    if opened:
        print("\nOpen, action decided but not landed:")
        for _, fm, title in opened:
            print("  %s  %-13s %s" % (fm.get("id"), fm.get("action"), title))
    classes = {}
    for _, fm, _ in records:
        c = str(fm.get("failure_class") or "unclassified")
        classes[c] = classes.get(c, 0) + 1
    top = sorted(classes.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    print("\nMost common classes: %s" % ", ".join("%s ×%d" % kv for kv in top))
    return 0


def cmd_lessons(root, a):
    """What a new galley should read first. Silent when there is nothing to say."""
    records = load(root)
    rec = recurrences(records)
    open_ = [r for r in records if r[1].get("status") == "open"]
    pdir = os.path.join(root, ".codepress", "knowledge", "patterns")
    patterns = [f for f in sorted(os.listdir(pdir)) if f.endswith(".md") and not f.startswith("_")] \
        if os.path.isdir(pdir) else []
    if not open_ and not patterns and not rec:
        return 0
    print("")
    print("Lessons from earlier work (read before shaping):")
    if patterns:
        print("  %d pattern(s) in .codepress/knowledge/patterns/" % len(patterns))
    for _, fm, title in [r for r in records if str(r[1].get("id")) in rec][-3:]:
        print("  ⚠ recurred after a fix: %s" % title)
    for _, fm, title in [r for r in open_ if str(r[1].get("id")) not in rec][-5:]:
        print("  open: %s" % title)
    print("  Full list: codepress signal")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="signals.py")
    p.add_argument("--root", default=".")
    sub = p.add_subparsers(dest="cmd")
    sa = sub.add_parser("add")
    sa.add_argument("text", nargs="*")
    sa.add_argument("--class", dest="failure_class")
    sa.add_argument("--category")
    sa.add_argument("--caught-by", default="human")
    sa.add_argument("--should-have-been-caught-by", dest="should", default="unknown")
    sa.add_argument("--action", default="undecided")
    sa.add_argument("--galley")
    sa.add_argument("--slug")
    ss = sub.add_parser("summary")
    ss.add_argument("--galley")
    sub.add_parser("lessons")
    a = p.parse_args(argv)
    root = os.path.abspath(a.root)
    if a.cmd == "add":
        return cmd_add(root, a)
    if a.cmd == "lessons":
        return cmd_lessons(root, a)
    return cmd_summary(root, a if a.cmd == "summary" else argparse.Namespace(galley=None))


if __name__ == "__main__":
    sys.exit(main())
