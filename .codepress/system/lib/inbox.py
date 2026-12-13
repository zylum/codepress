#!/usr/bin/env python3
"""`codepress inbox` — what needs a human right now, as short cards.

Deterministic and read-only: it reuses the lifecycle's own `next_action` (who has to act) and adds just
enough context to decide — the problem line, the acceptance criteria and the exact command to run.
Nothing is approved here; the command shown is the one to run.

Usage: inbox.py [--root R] [--json | --md | --count]
Standard library only.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def first_line(text):
    import lint
    body = lint.strip_html_comments(text or "").strip()
    for line in body.split("\n"):
        line = line.strip()
        if line:
            return line
    return None


def build(root):
    import lint
    schema = lint.Schema()
    project = lint.Project(root, schema)
    items = []
    for g in project.galleys:
        canon = schema.canon("galley", g.status)[0] if g.status else None
        text, needs, blocked = lint.next_action(project, g, canon)
        if needs != "human":
            continue
        kind = "decide"
        command = "codepress status --json --galleys"
        if canon == "shaped" and "approved" in blocked:
            kind, command = "approve", "codepress galley approve %s" % g.name
        elif canon == "proposed" or (canon == "shaped" and not blocked):
            kind, command = "shape", "/shape %s" % g.name
        elif canon == "building":
            kind = "confirm"
            command = "/build %s" % g.name
        elif canon == "verifying":
            kind = "verify"
            command = "codepress check %s" % g.name
        items.append({
            "galley": g.name,
            "title": g.title(),
            "status": canon,
            "kind": kind,
            "why": text,
            "problem": first_line(lint.section_text(g.body, "Problem")),
            "acceptance": [a.get("text") or a.get("body") or "" for a in g.acs][:7],
            "command": command,
        })
    order = {"approve": 0, "confirm": 1, "verify": 2, "shape": 3, "decide": 4}
    items.sort(key=lambda i: (order.get(i["kind"], 9), i["galley"]))
    return {"count": len(items), "items": items}


def render_md(data):
    if not data["count"]:
        return "Inbox empty — nothing needs you.\n"
    out = ["**%d need%s you**\n" % (data["count"], "" if data["count"] != 1 else "s")]
    for i in data["items"]:
        out.append("### %s · %s [%s]" % (i["kind"].upper(), i["galley"], i["status"]))
        if i["why"]:
            out.append(i["why"])
        if i["problem"]:
            out.append("Problem: %s" % i["problem"])
        for ac in i["acceptance"]:
            out.append("- %s" % ac)
        out.append("Run: `%s`\n" % i["command"])
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(prog="codepress inbox")
    p.add_argument("--root", default=".")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true")
    g.add_argument("--count", action="store_true", help="print only the number (for status bars)")
    args = p.parse_args(argv)
    try:
        data = build(os.path.abspath(args.root))
    except Exception:
        if args.count:
            print(0)
            return 0
        raise
    if args.json:
        print(json.dumps(data, indent=2))
    elif args.count:
        print(data["count"])
    else:
        sys.stdout.write(render_md(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
