#!/usr/bin/env python3
"""A local stand-in for the three Demo routes the publisher uses, on 127.0.0.1 only.

  publish_stub.py <dir>   writes <dir>/port, logs every request to <dir>/requests.log
  <dir>/mode           ok | 503 | 500 | timeout   (read per request, so tests can switch it)
Records live in memory, keyed by path; POST of an existing path answers 409 like Demo.
<dir>/seed.json      {"<type>": "<content>"} pre-existing records for today's date.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

D = sys.argv[1]
RECORDS = {}


def mode():
    try:
        return open(os.path.join(D, "mode")).read().strip() or "ok"
    except OSError:
        return "ok"


def log(line):
    with open(os.path.join(D, "requests.log"), "a") as fh:
        fh.write(line + "\n")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def gate(self):
        m = mode()
        if m == "timeout":
            time.sleep(3)
        if m in ("503", "500"):
            self.reply(int(m), {"detail": "down"})
            return False
        return True

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        log("GET %s auth=%s" % (u.path, "yes" if self.headers.get("Authorization") else "no"))
        if not self.gate():
            return
        if u.path == "/health":
            return self.reply(200, {"status": "ok"})
        if u.path == "/record":
            p = urllib.parse.parse_qs(u.query).get("path", [""])[0]
            if p in RECORDS:
                return self.reply(200, {"path": p, "content": RECORDS[p]})
            return self.reply(404, {"detail": "not found"})
        self.reply(404, {"detail": "no route"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        with open(os.path.join(D, "bodies.log"), "ab") as fh:
            fh.write(body + b"\n")
        log("POST %s auth=%s" % (self.path, "yes" if self.headers.get("Authorization") else "no"))
        if not self.gate():
            return
        if self.path != "/records":
            return self.reply(404, {"detail": "no route"})
        r = json.loads(body)
        day = dt.datetime.now(dt.timezone.utc).date().isoformat()
        p = "spaces/%s/records/%s/%s-%s.md" % (r["space"], r["domain"], day, r["type"])
        try:
            for t, c in json.load(open(os.path.join(D, "seed.json"))).items():
                RECORDS.setdefault("spaces/%s/records/%s/%s-%s.md" % (r["space"], r["domain"], day, t), c)
        except (OSError, ValueError):
            pass
        if p in RECORDS:
            return self.reply(409, {"detail": "exists: %s" % p})
        RECORDS[p] = r["content"]
        self.reply(201, {"written": p})


s = ThreadingHTTPServer(("127.0.0.1", 0), H)
with open(os.path.join(D, "port.tmp"), "w") as fh:
    fh.write(str(s.server_address[1]))
os.replace(os.path.join(D, "port.tmp"), os.path.join(D, "port"))
s.serve_forever()
