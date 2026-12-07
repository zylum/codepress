#!/usr/bin/env python3
"""CodePress leak check — what is about to be pushed, and who could read it.

Usage (via `codepress leak-check`):
  leakcheck.py [--remote NAME|URL] [RANGE]     check commits (default: everything the remote does not have)
  leakcheck.py --pre-push NAME URL             git pre-push hook: ref lines on stdin

Every outgoing commit is read, not just the final tree: a later commit does not remove what an earlier one added.
It looks for secrets, author and committer emails that are not approved, and private terms (added lines, file names,
commit and tag messages). Secrets are refused everywhere. Emails and terms are refused when the remote is public, or
when that cannot be determined, and are warnings when it is private or local.

Approved emails and private terms are yours, so they live outside every repository, one per line (# comments):
  $CODEPRESS_PRIVATE_DIR (default ~/.config/codepress)/allowed-emails.txt, private-terms.txt, allowed-findings.txt
Matches are never printed or stored. It finds known patterns only: it cannot tell that prose describes a weakness.
Exit 0 clean or warnings only, 1 refused, 2 could not check (also refuses the push). Standard library only.
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile

ZERO = re.compile(r"^0+$")
SECRETS = [
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("API key", r"\bsk-[A-Za-z0-9_-]{32,}"),
    ("access token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_-]{20,})"),
    ("cloud key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("cloud key", r"\bAIza[0-9A-Za-z_-]{35}"),
    ("chat token", r"\bxox[abprs]-[A-Za-z0-9-]{20,}"),
    ("signed token", r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}"),
    ("URL password", r"\b[a-z][a-z0-9+]*://[^/\s:@'\"<>${]+:[^/\s@'\"<>${]{6,}@[A-Za-z0-9.-]+"),
]
SECRETS = [(k, re.compile(p)) for k, p in SECRETS]


class CheckError(Exception):
    pass


def git(*args, inp=None):
    r = subprocess.run(["git"] + list(args), input=inp, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        raise CheckError("git %s failed" % args[0])
    return r.stdout.decode("utf-8", "replace")


def private_dir():
    return os.environ.get("CODEPRESS_PRIVATE_DIR") or os.path.expanduser("~/.config/codepress")


def private_list(name):
    path = os.path.join(private_dir(), name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return [l.strip() for l in fh if l.strip() and not l.lstrip().startswith("#")]


def https_url(url):
    if re.match(r"^https?://", url):
        return re.sub(r"^https?://(?:[^@/]*@)?", "https://", url)
    m = re.match(r"^(?:ssh://)?(?:[^@/]+@)?([A-Za-z0-9.-]+)(?::\d+)?[:/](.+)$", url)
    return "https://%s/%s" % (m.group(1), m.group(2).lstrip("/")) if m else None


def visibility(url):
    """public | private | local | unknown — asked of the remote with no credentials and none of the user's git config."""
    if url.startswith("file://") or os.path.isabs(url) or url.startswith((".", "~")) or os.path.isdir(url):
        return "local"
    web = https_url(url)
    if not web:
        return "unknown"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true", SSH_ASKPASS="true", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, HOME=tempfile.gettempdir(), LC_ALL="C")
    try:
        r = subprocess.run(["git", "-c", "credential.helper=", "ls-remote", web, "HEAD"], env=env, timeout=20,
                           cwd=tempfile.gettempdir(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
    except (subprocess.TimeoutExpired, OSError):
        return "unknown"
    if r.returncode == 0:
        return "public"
    err = r.stderr.decode("utf-8", "replace").lower()
    if any(s in err for s in ("authentication failed", "could not read username", "could not read password",
                              "invalid username or")):
        return "private"
    return "unknown"


ORDER = ["public", "unknown", "private", "local"]


def urls(name, url):
    """The URL git hands the hook has `insteadOf` rewrites applied, which can make a public remote look local.
    The remote's configured URLs are judged too."""
    out = [url] if url else []
    for key in ("pushurl", "url"):
        try:
            out += git("config", "--get-all", "remote.%s.%s" % (name, key)).split()
        except CheckError:
            pass
    return list(dict.fromkeys(out))


def most_open(us):
    return min((visibility(u) for u in us), key=ORDER.index) if us else "unknown"


def remote_has(url):
    """Commits the remote's branches and tags hold right now. Tracking refs are not trusted: a branch may be gone."""
    try:
        out = git("ls-remote", "--heads", "--tags", url)
    except CheckError:
        return []
    shas = [l.split()[0] for l in out.splitlines() if l.strip() and not l.rstrip().endswith("^{}")]
    got = git("cat-file", "--batch-check", inp="".join(s + "\n" for s in shas).encode()) if shas else ""
    return [l.split()[0] for l in got.splitlines() if l.split()[1:2] in (["commit"], ["tag"])]


class Findings:
    def __init__(self):
        self.rows, self.seen = [], set()
        self.allowed = set(private_list("allowed-findings.txt") or [])
        self.terms = private_list("private-terms.txt")
        self.emails = private_list("allowed-emails.txt")
        self.term_res = [re.compile(r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])", re.I)
                         for t in self.terms or []]

    def add(self, kind, match, what, commit, where):
        fp = hashlib.sha256(("%s\0%s\0%s" % (kind, what, match)).encode()).hexdigest()[:16]
        if fp in self.allowed or (fp, commit, where) in self.seen:
            return
        self.seen.add((fp, commit, where))
        self.rows.append((kind, what, commit, where, fp))

    def text(self, s, commit, where):
        for what, rx in SECRETS:
            for m in rx.finditer(s):
                self.add("secret", m.group(0), what, commit, where)
        for n, rx in enumerate(self.term_res, 1):
            if rx.search(s):
                self.add("term", self.terms[n - 1].lower(), "private term %d" % n, commit, where)

    def flagged(self, s):
        return any(rx.search(s) for rx in self.term_res) or any(rx.search(s) for _, rx in SECRETS)

    def email(self, e, commit, who):
        if e.lower() not in {a.lower() for a in self.emails or []}:
            self.add("email", e.lower(), "unapproved %s email" % who, commit, "commit metadata")


def check_commit(sha, f):
    short = sha[:9]
    ae, ce, names, body = git("show", "-s", "--format=%ae%x00%ce%x00%an %cn%x00%B", "--no-show-signature", sha).split("\0", 3)
    f.email(ae, short, "author")
    f.email(ce, short, "committer")
    f.text(names, short, "the author or committer name")
    f.text(body, short, "the commit message")
    for n in {n for n in git("diff-tree", "--root", "-r", "-m", "--no-commit-id", "--name-only", "-z", "--no-renames",
                             sha).split("\0") if n and not re.match(r"^[0-9a-f]{40,64}$", n)}:
        f.text(n, short, "a file name")
    cur, hunk = "a file", False
    for line in git("-c", "core.quotePath=false", "show", "-m", "--format=", "-p", "-U0", "--text", "--no-color",
                    "--no-renames", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
                    sha).split("\n"):
        if line.startswith("diff --git "):
            hunk = False
        elif line.startswith("@@"):
            hunk = True
        elif not hunk and line.startswith("+++ b/"):
            p = line[6:].rstrip("\t")
            cur = "a file" if f.flagged(p) else p
        elif hunk and line.startswith("+"):
            f.text(line[1:], short, cur)


def check_tip(tip, exclude, f):
    """A pushed object may be an annotated tag: its message and tagger are published too."""
    while git("cat-file", "-t", tip).strip() == "tag":
        obj = git("cat-file", "tag", tip)
        m = re.search(r"^tagger .*<([^>]*)>", obj, re.M)
        if m:
            f.email(m.group(1), tip[:9], "tagger")
        f.text(obj, tip[:9], "the tag message")
        tip = re.match(r"object ([0-9a-f]+)", obj).group(1)
    if git("cat-file", "-t", tip).strip() != "commit":
        raise CheckError("a pushed ref does not point at a commit")
    return git("rev-list", tip, "--not", *exclude).split()


def report(f, n, vis):
    open_ = vis in ("public", "unknown")
    block = [r for r in f.rows if r[0] == "secret" or open_]
    label = {"public": "PUBLIC (anyone can read it)", "unknown": "unknown, treated as PUBLIC"}.get(vis, vis)
    out = sys.stderr if block else sys.stdout
    print("codepress leak-check: %d commit(s), remote is %s" % (n, label), file=out)
    for kind, what, commit, where, fp in f.rows[:40]:
        print("  %s %s  %s in %s  [%s]" % ("✗" if (kind == "secret" or open_) else "⚠", commit, what, where, fp), file=out)
    if len(f.rows) > 40:
        print("  … and %d more" % (len(f.rows) - 40), file=out)
    if f.terms is None:
        print("  note: no private terms set (%s/private-terms.txt)" % private_dir(), file=out)
    if f.emails is None and any(r[0] == "email" for r in f.rows):
        print("  note: no approved emails set (%s/allowed-emails.txt)" % private_dir(), file=out)
    if block:
        print("✗ Push refused. A human decides: fix the commits, or approve a finding by its [id] in\n"
              "  %s/allowed-findings.txt. A secret that was ever pushed must be rotated." % private_dir(), file=out)
        return 1
    print("✓ nothing to refuse" + (" (%d warning(s))" % len(f.rows) if f.rows else ""), file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress leak-check")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--pre-push", nargs=2, metavar=("NAME", "URL"))
    ap.add_argument("range", nargs="?")
    a = ap.parse_args(argv)
    try:
        if a.pre_push:
            url, tips = a.pre_push[1], []
            for line in sys.stdin.read().splitlines():
                p = line.split()
                if len(p) != 4:
                    raise CheckError("unexpected pre-push input")
                if not ZERO.match(p[1]):   # a deletion publishes nothing
                    tips.append(p[1])
        else:
            url = a.remote
            if a.remote in git("remote").split():
                url = git("remote", "get-url", "--push", a.remote).strip()
            elif a.remote == "origin":
                url = ""
            tips = [] if a.range else [git("rev-parse", "HEAD").strip()]
        f, commits = Findings(), []
        exclude = remote_has(url) if tips and url else []
        for t in tips:
            commits += check_tip(t, exclude, f)
        if a.range:
            commits = git("rev-list", *([a.range] if ".." in a.range else ["-1", a.range])).split()
        commits = list(dict.fromkeys(commits))
        for c in commits:
            check_commit(c, f)
        return report(f, len(commits), most_open(urls(a.pre_push[0] if a.pre_push else a.remote, url)))
    except Exception as e:  # could not check: refuse. Only the type, so nothing scanned is echoed.
        print("✗ codepress leak-check could not check this push (%s) — refused." %
              (e if isinstance(e, CheckError) else type(e).__name__), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
