#!/usr/bin/env python3
"""Install, upgrade and inspect tool adapters — standard library only (3.8+).

An adapter is a directory under .codepress/system/adapters/<name>/ with an
`adapter.json` that says what to copy where and which JSON files to merge.
This module knows nothing about any particular tool: everything tool-specific
is data in the adapter directory (see adapters/README.md).

adapter.json:
  {
    "name": "<name>",
    "manifest": "<project-relative path of the install record>",
    "copy":  [["<src dir or file>", "<dest dir or file>"], ...],
    "merge_json": [["<src json>", "<dest json>"], ...]
  }

Semantics (install and upgrade share one algorithm):
  - a destination that does not exist is written                      -> added
  - a destination unchanged since we wrote it, whose source changed  -> updated
  - a destination edited locally since we wrote it                    -> kept (never overwritten)
  - a destination that existed before install and differs             -> kept (not ours)
  - merged JSON: our previous fragment is removed, the new one merged in;
    values the project set itself are never replaced                  -> merged / kept
"""

import argparse
import copy
import hashlib
import json
import os
import shutil
import stat
import sys

MANIFEST_VERSION = 1


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def canon(value):
    return json.dumps(value, sort_keys=True)


# ─── file copy ───────────────────────────────────────────────────────────────

def expand_copy(source_dir, pairs):
    """[(src_abs, dest_rel)] for every file named by the copy pairs."""
    out = []
    for src, dest in pairs:
        s = os.path.join(source_dir, src)
        if os.path.isdir(s):
            for dirpath, dirnames, filenames in os.walk(s):
                dirnames.sort()
                for fn in sorted(filenames):
                    full = os.path.join(dirpath, fn)
                    rel = os.path.relpath(full, s)
                    out.append((full, os.path.normpath(os.path.join(dest, rel))))
        elif os.path.isfile(s):
            out.append((s, os.path.normpath(dest)))
        else:
            raise SystemExit("✗ adapter source missing: %s" % src)
    return out


def copy_file(src, dest):
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    shutil.copyfile(src, dest)
    mode = os.stat(src).st_mode
    if mode & stat.S_IXUSR:
        os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def sync_files(root, source_dir, spec, manifest, dry, report):
    files = manifest.setdefault("files", {})
    seen = set()
    for src, rel in expand_copy(source_dir, spec.get("copy", [])):
        seen.add(rel)
        dest = os.path.join(root, rel)
        src_sha = sha(src)
        recorded = files.get(rel)
        if not os.path.exists(dest):
            if not dry:
                copy_file(src, dest)
            files[rel] = src_sha
            report.append(("added", rel))
            continue
        dest_sha = sha(dest)
        if recorded is None:
            if dest_sha == src_sha:
                files[rel] = src_sha
                report.append(("adopted", rel))
            else:
                report.append(("kept", rel + "  (existed before install; not overwritten)"))
            continue
        if dest_sha != recorded:
            note = "  (local edit kept"
            note += "; upstream also changed)" if src_sha != recorded else ")"
            report.append(("kept", rel + note))
            continue
        if src_sha != recorded:
            if not dry:
                copy_file(src, dest)
            files[rel] = src_sha
            report.append(("updated", rel))
        else:
            report.append(("unchanged", rel))
    for rel in sorted(set(files) - seen):
        report.append(("orphaned", rel + "  (no longer shipped; left in place)"))


# ─── JSON merge ──────────────────────────────────────────────────────────────

def subtract(target, fragment):
    """Remove from `target` exactly what `fragment` previously contributed."""
    if not isinstance(target, dict) or not isinstance(fragment, dict):
        return target
    for k, v in fragment.items():
        if k not in target:
            continue
        if isinstance(v, dict) and isinstance(target[k], dict):
            subtract(target[k], v)
            if not target[k]:
                del target[k]
        elif isinstance(v, list) and isinstance(target[k], list):
            drop = {canon(x) for x in v}
            target[k] = [x for x in target[k] if canon(x) not in drop]
            if not target[k]:
                del target[k]
        elif canon(target[k]) == canon(v):
            del target[k]
    return target


def merge(target, fragment, path, report):
    for k, v in fragment.items():
        here = "%s.%s" % (path, k) if path else k
        if k not in target:
            target[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(target[k], dict):
            merge(target[k], v, here, report)
        elif isinstance(v, list) and isinstance(target[k], list):
            have = {canon(x) for x in target[k]}
            target[k].extend(copy.deepcopy(x) for x in v if canon(x) not in have)
        elif canon(target[k]) != canon(v):
            report.append(("kept", "%s  (project value kept for %s)" % (path.split(":")[0], here.split(":", 1)[-1])))
    return target


def sync_json(root, source_dir, spec, manifest, dry, report):
    merged = manifest.setdefault("merged", {})
    for src, rel in spec.get("merge_json", []):
        fragment = load_json(os.path.join(source_dir, src))
        dest = os.path.join(root, rel)
        existed = os.path.exists(dest)
        current = load_json(dest, {})
        before = canon(current)
        previous = merged.get(rel)
        if previous is not None:
            subtract(current, previous)
        merge(current, fragment, rel + ":", report)
        if canon(current) != before or not existed:
            if not dry:
                write_json(dest, current)
            report.append(("merged" if existed else "added", rel))
        else:
            report.append(("unchanged", rel))
        merged[rel] = fragment


# ─── commands ────────────────────────────────────────────────────────────────

def load_spec(source_dir):
    spec = load_json(os.path.join(source_dir, "adapter.json"))
    if not spec:
        raise SystemExit("✗ %s has no adapter.json" % source_dir)
    return spec


SYMBOL = {"added": "+", "updated": "~", "merged": "~", "adopted": "=", "unchanged": " ",
          "kept": "!", "orphaned": "?", "ok": " ", "modified": "!", "missing": "-"}


def print_report(report, verbose):
    counts = {}
    for kind, what in report:
        counts[kind] = counts.get(kind, 0) + 1
        if kind != "unchanged" or verbose:
            print("  %s %-9s %s" % (SYMBOL.get(kind, " "), kind, what))
    order = ["added", "updated", "merged", "adopted", "kept", "orphaned", "unchanged"]
    print("  " + ", ".join("%d %s" % (counts[k], k) for k in order if counts.get(k)))


def cmd_sync(args, mode):
    root = os.path.abspath(args.root)
    spec = load_spec(args.source)
    mpath = os.path.join(root, spec["manifest"])
    manifest = load_json(mpath)
    if mode == "install" and manifest is not None:
        print("→ %s adapter already installed (%s); upgrading instead." % (spec["name"], spec["manifest"]))
    if mode == "upgrade" and manifest is None:
        print("✗ %s adapter is not installed. Run 'codepress adapter install %s'." % (spec["name"], spec["name"]))
        return 1
    manifest = manifest or {"adapter": spec["name"], "manifest_version": MANIFEST_VERSION}
    report = []
    sync_files(root, args.source, spec, manifest, args.dry_run, report)
    sync_json(root, args.source, spec, manifest, args.dry_run, report)
    verb = "would apply" if args.dry_run else ("installed" if mode == "install" else "upgraded")
    print("%s adapter — %s" % (spec["name"], verb))
    print_report(report, args.verbose)
    if not args.dry_run:
        write_json(mpath, manifest)
    return 0


def cmd_status(args):
    root = os.path.abspath(args.root)
    spec = load_spec(args.source)
    manifest = load_json(os.path.join(root, spec["manifest"]))
    if manifest is None:
        print("%s adapter — not installed" % spec["name"])
        return 1
    report = []
    shipped = dict((rel, sha(src)) for src, rel in expand_copy(args.source, spec.get("copy", [])))
    for rel, recorded in sorted(manifest.get("files", {}).items()):
        dest = os.path.join(root, rel)
        if not os.path.exists(dest):
            report.append(("missing", rel))
        elif sha(dest) != recorded:
            report.append(("modified", rel + "  (local edit)"))
        elif rel in shipped and shipped[rel] != recorded:
            report.append(("updated", rel + "  (newer version available — run upgrade)"))
        else:
            report.append(("ok", rel))
    for rel, fragment in sorted(manifest.get("merged", {}).items()):
        current = load_json(os.path.join(root, rel))
        if current is None:
            report.append(("missing", rel))
        elif canon(subtract(copy.deepcopy(current), fragment)) == canon(current):
            report.append(("modified", rel + "  (our merged entries were removed)"))
        else:
            report.append(("ok", rel))
    for rel in sorted(set(shipped) - set(manifest.get("files", {}))):
        report.append(("added", rel + "  (new in this version — run upgrade)"))
    print("%s adapter — installed" % spec["name"])
    for kind, what in report:
        if kind != "ok" or args.verbose:
            print("  %s %-9s %s" % (SYMBOL.get(kind, " "), kind, what))
    print("  %d tracked file(s), %d need attention" % (len(report), len([r for r in report if r[0] != "ok"])))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="adapter.py")
    p.add_argument("command", choices=["install", "upgrade", "status"])
    p.add_argument("--source", required=True, help="adapter directory")
    p.add_argument("--root", default=".")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args(argv)
    if args.command == "status":
        return cmd_status(args)
    return cmd_sync(args, args.command)


if __name__ == "__main__":
    sys.exit(main())
