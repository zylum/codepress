#!/usr/bin/env python3
"""CodePress reference dashboard — optional, read-only, one server-rendered HTML page.

Usage (via `codepress dashboard`):
  dashboard.py --root R [--port 8765]          serve on 127.0.0.1 (each request re-reads the read model)
  dashboard.py --root R --render [--from FILE] print the HTML (FILE: a saved `observe --json` envelope)

It reads only the read model (`codepress observe --json`, schema/observe.schema.json) and nothing in
CodePress imports it: deleting this file changes no other command. Five views — delivery, agent execution,
economics, quality, intelligence — with drill-down Portfolio → Galley → Slug → Execution → Evidence by
anchor. A missing value renders as "—", never 0. Partial, filtered or stale data is stated in a banner.
Standard library only; no build step, no JavaScript.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
SECTIONS = ("galleys", "slugs", "dependencies", "pending", "executions", "costs", "verification", "findings",
            "signals", "patterns", "knowledge", "loops", "metrics")
STALE_MINUTES = 60
STALLED_DAYS = 14
MISSING = '<span class="missing" title="no data">—</span>'


def read_model(root):
    out = subprocess.run([sys.executable, "-B", os.path.join(HERE, "observe.py"), "--root", root, "observe", "--json"],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# ─── formatting: None is never 0 ─────────────────────────────────────────────

def e(v):
    return html.escape(str(v), quote=True)


def val(v, fmt=None):
    if v is None or v == "":
        return MISSING
    if isinstance(v, bool):
        return "yes" if v else "no"
    if fmt == "money" and isinstance(v, (int, float)):
        return "$%.4f" % v
    if fmt == "pct" and isinstance(v, (int, float)):
        return "%.0f%%" % (v * 100)
    if isinstance(v, int):
        return "{:,}".format(v)
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    return e(v)


def anchor(kind, *ids):
    return "%s-%s" % (kind, "-".join(str(i).replace(" ", "_") for i in ids))


def link(kind, label, *ids):
    return '<a href="#%s">%s</a>' % (e(anchor(kind, *ids)), e(label))


def table(head, rows):
    if not rows:
        return '<p class="empty">No data.</p>'
    h = "".join("<th>%s</th>" % e(c) for c in head)
    b = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (h, b)


def sources(lst):
    if not lst:
        return MISSING
    return "<ul class=src>%s</ul>" % "".join("<li><code>%s</code></li>" % e(s) for s in lst)


# ─── banners ─────────────────────────────────────────────────────────────────

def parse_ts(v):
    """ISO-8601 UTC, with or without fractional seconds (the read model writes milliseconds)."""
    m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]00:?00)$", str(v or ""))
    if not m:
        return None
    return dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)


def banners(env, now=None):
    out, data = [], env.get("data") or {}
    absent = [s for s in SECTIONS if data.get(s) is None]
    if absent:
        out.append(("partial", "Partial read model: no data for %s." % ", ".join(absent)))
    cov = env.get("coverage") or {}
    if cov.get("complete") is False:
        miss = ", ".join(map(str, cov.get("missing") or [])) or "unknown"
        out.append(("partial", "Incomplete coverage: missing instances %s." % miss))
    for d in env.get("data_quality") or []:
        out.append(("partial", "Data quality: %s" % d))
    f = env.get("filters") or {}
    if f.get("galley") or f.get("since") or f.get("section"):
        out.append(("info", "Filtered view: %s." % ", ".join("%s=%s" % (k, v) for k, v in f.items() if v)))
    now = now or dt.datetime.now(dt.timezone.utc)
    gen = parse_ts(env.get("generated"))
    if gen is None:
        out.append(("stale", "Unknown age: the read model has no valid generated time."))
    elif (now - gen).total_seconds() / 60 > STALE_MINUTES:
        out.append(("stale", "Stale: this read model was generated %s (%d minutes ago)." % (
            env["generated"], (now - gen).total_seconds() / 60)))
    stalled = [g.get("id") for g in data.get("galleys") or [] if g.get("stalled")
               or (g.get("days_since_activity") or 0) > STALLED_DAYS and g.get("status") not in ("done", "killed", "superseded")]
    if stalled:
        out.append(("stale", "No recent activity: %s." % ", ".join(map(str, stalled))))
    if env.get("schema_version") != 1:
        out.append(("partial", "Unexpected schema_version %r: views may be incomplete." % env.get("schema_version")))
    return out


# ─── views ───────────────────────────────────────────────────────────────────

def by_galley(rows):
    out = {}
    for r in rows or []:
        out.setdefault(r.get("galley_id") or r.get("id"), []).append(r)
    return out


def view_delivery(d):
    rows = [[link("g", g.get("id"), g.get("id")), val(g.get("status")), val((g.get("slugs") or {}).get("closed")),
             val((g.get("slugs") or {}).get("total")), val(g.get("approved")), val(g.get("needs")), e(g.get("next_action") or "")]
            for g in d.get("galleys") or []]
    pend = [[link("g", p.get("galley_id"), p.get("galley_id")), e(p.get("action") or ""), val(p.get("needs_human")),
             e(", ".join(p.get("blocked_by") or []))] for p in d.get("pending") or []]
    return (table(["Galley", "Status", "Slugs closed", "Slugs", "Approved", "Needs", "Next action"], rows)
            + "<h3>Pending actions</h3>" + table(["Galley", "Action", "Needs human", "Blocked by"], pend))


def items(d):
    """[(galley_id, item)] for every execution in the read model, newest first."""
    out = [(x.get("galley_id"), it) for x in d.get("executions") or [] for it in x.get("items") or []]
    return sorted(out, key=lambda p: p[1].get("started_at") or "", reverse=True)


def gl(gid):
    return link("g", gid, gid) if gid else '<span class="missing">unattributed</span>'


def agent(it):
    """The main thread has no agent id: say so rather than showing it as unknown."""
    if it.get("agent_id"):
        return val(it["agent_id"])
    return "main thread" if it.get("thread") in (None, "main") and it.get("execution_id") else MISSING


def exec_row(gid, it):
    slug = it.get("slug_id")
    return [link("e", (it.get("execution_id") or "")[:12], gid or "-", it.get("execution_id")), gl(gid),
            link("s", slug, gid, slug) if slug and gid else MISSING, agent(it), val(it.get("model")),
            val(it.get("mode")), val((it.get("started_at") or "")[:16].replace("T", " ") or None),
            val(it.get("usage_source")), val(it.get("token_quota")), val(it.get("cost"), "money"),
            val(it.get("human_interventions"))]


EXEC_HEAD = ["Execution", "Galley", "Slug", "Agent", "Model", "Mode", "Started (UTC)", "Usage", "Tokens (in+out)", "Cost",
             "Human turns"]


def view_execution(d):
    rows = [[gl(x.get("galley_id")), val(x.get("executions")), val(x.get("token_quota")),
             e(", ".join("%s: %s" % kv for kv in sorted((x.get("by_usage_source") or {}).items()))) or MISSING,
             val(x.get("human_interventions"))] for x in d.get("executions") or []]
    return (table(["Galley", "Executions", "Tokens (input+output)", "Usage source", "Human interventions"], rows)
            + "<h3>Executions</h3>" + table(EXEC_HEAD, [exec_row(g, it) for g, it in items(d)]))


METRIC_UNITS = {"cost_per_verified_galley": ("money", ""), "first_pass_verification_rate": ("pct", ""),
                "rework_rate": (None, " per closed slug"), "average_cycle_time_days": (None, " days"),
                "human_intervention_rate": (None, " per execution")}


def metric_value(m):
    v = m.get("value")
    if isinstance(v, list):  # quality_adjusted_cost_trend: one point per done galley
        return ", ".join("%s %s" % (link("g", p.get("galley_id"), p.get("galley_id")), val(p.get("quality_adjusted_cost"), "money"))
                         for p in v) or MISSING
    fmt, unit = METRIC_UNITS.get(m.get("id"), (None, ""))
    if v is None:
        return MISSING
    if isinstance(v, float) and fmt is None:
        return "%s%s" % (e(("%.2f" % v).rstrip("0").rstrip(".")), e(unit))
    return "%s%s" % (val(v, fmt), e(unit))


def view_economics(d):
    rows = []
    for c in d.get("costs") or []:
        con = c.get("consumed") or {}
        bud = c.get("budget") or {}
        zero = [a for a in c.get("anomalies") or [] if "zero_cost_with_tokens" in (a.get("flags") or [])]
        cost = val(con.get("amount"), "money")
        if zero and not con.get("amount"):
            cost += (' <span class="warn" title="%d cost signal(s) report $0 alongside token counts">⚠ reported $0 with '
                     'tokens</span>' % len(zero))
        rows.append([link("g", c.get("galley_id"), c.get("galley_id")), val(con.get("tokens")), val(bud.get("tokens")),
                     cost, val(bud.get("cost"), "money"), val(con.get("source")),
                     val(c.get("cache_savings"), "money"), val(len(c.get("anomalies") or []) or None)])
    mets = [[e(m.get("id")), metric_value(m), e(m.get("basis") or ""), e(m.get("formula") or "")]
            for m in d.get("metrics") or []]
    return ("<h3>Front-page metrics</h3>" + table(["Metric", "Value", "Basis", "Formula"], mets)
            + "<h3>Cost by galley</h3>" + table(["Galley", "Tokens", "Token budget", "Cost", "Cost budget", "Source",
                                                 "Cache savings", "Anomalies"], rows))


def view_quality(d):
    ver = [[link("g", v.get("galley_id"), v.get("galley_id")), val(v.get("tickets")), val(v.get("verified_by")),
            val(v.get("verified_on"))] for v in d.get("verification") or []]
    fnd = [[link("g", f.get("galley_id"), f.get("galley_id")), val(f.get("id")), val(f.get("severity")),
            val(f.get("category")), val(f.get("source")), val(f.get("corrected")), val(f.get("rework_cost"), "money")]
           for f in d.get("findings") or []]
    return ("<h3>Verification</h3>" + table(["Galley", "Tickets", "Verified by", "Verified on"], ver)
            + "<h3>Findings</h3>" + table(["Galley", "Finding", "Severity", "Category", "Source", "Corrected",
                                           "Rework cost"], fnd))


def view_intelligence(d):
    sig = [[val(s.get("id")), val(s.get("galley_id")), val(s.get("category")), val(s.get("status"))]
           for s in d.get("signals") or []]
    pat = [[val(p.get("id")), val(p.get("status")), val(p.get("category") or p.get("type"))] for p in d.get("patterns") or []]
    loops = d.get("loops") or {}
    lrows = []
    for name in ("delivery", "learning", "optimisation"):
        l = loops.get(name)
        if l is None:
            lrows.append([e(name), MISSING])
            continue
        lrows.append([e(name), e("; ".join("%s: %s" % (k, json.dumps(v) if isinstance(v, dict) else ("—" if v is None else v))
                                         for k, v in sorted(l.items()) if k != "sources"))])
    kn = d.get("knowledge") or {}
    krows = [[e(k), val(v.get("count") if "count" in v else v.get("present"))] for k, v in sorted(kn.items()) if isinstance(v, dict)]
    return ("<h3>Loops</h3>" + table(["Loop", "State"], lrows) + "<h3>Signals</h3>" + table(["Signal", "Galley", "Category", "Status"], sig)
            + "<h3>Patterns</h3>" + table(["Pattern", "Status", "Category"], pat)
            + "<h3>Knowledge</h3>" + table(["Kind", "Count"], krows))


EXEC_FIELDS = (("Slug", "slug_id"), ("Thread", "thread"), ("Agent", "agent_id"), ("Engine", "engine"), ("Model", "model"), ("Mode", "mode"),
               ("Status", "status"), ("Started (UTC)", "started_at"), ("Ended (UTC)", "ended_at"),
               ("Usage source", "usage_source"), ("Tokens (input+output)", "token_quota"),
               ("Cache read tokens", "cache_read_tokens"), ("Cost basis", "cost_basis"), ("Tool calls", "tool_calls"),
               ("Tool failures", "tool_failures"), ("Compactions", "compactions"), ("Human turns", "human_interventions"))


def exec_section(gid, it):
    xid = it.get("execution_id")
    up = [link("g", "↑ Galley " + str(gid), gid)] if gid else []
    if gid and it.get("slug_id"):
        up.append(link("s", "↑ Slug " + str(it["slug_id"]), gid, it["slug_id"]))
    dl = "".join("<dt>%s</dt><dd>%s</dd>" % (e(label), agent(it) if k == "agent_id" else val(it.get(k)))
                 for label, k in EXEC_FIELDS)
    dl += "<dt>Cost</dt><dd>%s</dd><dt>Evidence</dt><dd>%s</dd>" % (val(it.get("cost"), "money"), sources(it.get("sources")))
    return ('<section class=drill id="%s"><h4>Execution %s</h4><p>%s</p><dl>%s</dl>'
            '<p class=note>Metadata only: prompts, transcripts and tool input are never captured.</p></section>'
            % (e(anchor("e", gid or "-", xid)), e(xid), " · ".join(up), dl))


def drilldown(d):
    """Galley → Slug → Execution → Evidence, as anchored sections."""
    slugs, ex, costs_, fnd = by_galley(d.get("slugs")), by_galley(d.get("executions")), by_galley(d.get("costs")), by_galley(d.get("findings"))
    deps = by_galley(d.get("dependencies"))
    parts = []
    for g in d.get("galleys") or []:
        gid = g.get("id")
        srows = [[link("s", s.get("slug_id"), gid, s.get("slug_id")), val(s.get("status")), val(s.get("risk")),
                  val((s.get("acceptance") or {}).get("ticked")), val((s.get("acceptance") or {}).get("total"))]
                 for s in slugs.get(gid, [])]
        its = [it for x in ex.get(gid, []) for it in x.get("items") or []]
        refs = [src for x in ex.get(gid, []) for src in x.get("sources") or []]
        if its:
            erows = [exec_row(gid, it) for it in sorted(its, key=lambda i: i.get("started_at") or "")]
        else:  # an older envelope without items: ids and evidence only
            erows = [[link("e", r.split("#", 1)[-1], gid, r.split("#", 1)[-1]), "<code>%s</code>" % e(r)] for r in refs]
        c = (costs_.get(gid) or [{}])[0]
        parts.append('<section class=drill id="%s"><h3>Galley %s</h3><p><a href="#portfolio">↑ Portfolio</a></p>'
                     '<dl><dt>Status</dt><dd>%s</dd><dt>Cost</dt><dd>%s</dd><dt>Tokens</dt><dd>%s</dd>'
                     '<dt>Findings</dt><dd>%s</dd><dt>Evidence</dt><dd>%s</dd></dl><h4>Slugs</h4>%s<h4>Executions</h4>%s</section>'
                     % (e(anchor("g", gid)), e(gid), val(g.get("status")), val((c.get("consumed") or {}).get("amount"), "money"),
                        val((c.get("consumed") or {}).get("tokens")), val(len(fnd.get(gid, [])) if gid in fnd else None),
                        sources(g.get("sources")), table(["Slug", "Status", "Risk", "ACs ticked", "ACs"], srows),
                        table(EXEC_HEAD if its else ["Execution", "Evidence"], erows)))
        for s in slugs.get(gid, []):
            dep = [x.get("depends_on") for x in deps.get(gid, []) if x.get("slug_id") == s.get("slug_id")]
            mine = [it for it in its if it.get("slug_id") == s.get("slug_id")]
            ac = s.get("acceptance") or {}
            parts.append('<section class=drill id="%s"><h4>Slug %s / %s</h4><p>%s</p><dl><dt>Status</dt><dd>%s</dd>'
                         '<dt>Risk</dt><dd>%s</dd><dt>Tier</dt><dd>%s</dd><dt>Autonomy</dt><dd>%s</dd>'
                         '<dt>Acceptance</dt><dd>%s of %s ticked</dd><dt>Depends on</dt><dd>%s</dd>'
                         '<dt>Evidence</dt><dd>%s</dd></dl><h5>Executions</h5>%s</section>'
                         % (e(anchor("s", gid, s.get("slug_id"))), e(gid), e(s.get("slug_id")), link("g", "↑ Galley " + str(gid), gid),
                            val(s.get("status")), val(s.get("risk")), val(s.get("tier")), val(s.get("autonomy")),
                            val(ac.get("ticked")), val(ac.get("total")), e(", ".join(dep)) or MISSING, sources(s.get("sources")),
                            table(EXEC_HEAD, [exec_row(gid, it) for it in mine]) if mine else
                            '<p class="empty">No execution attributed to this slug.</p>'))
        if its:
            for it in its:
                parts.append(exec_section(gid, it))
        else:
            for r in refs:
                xid = r.split("#", 1)[-1]
                parts.append('<section class=drill id="%s"><h4>Execution %s</h4><p>%s</p><dl><dt>Evidence</dt><dd>%s</dd></dl>'
                             '</section>' % (e(anchor("e", gid, xid)), e(xid), link("g", "↑ Galley " + str(gid), gid), sources([r])))
    for x in ex.get(None, []):  # unattributed executions still drill down to their evidence
        for it in x.get("items") or []:
            parts.append(exec_section(None, it))
    return "".join(parts) or '<p class="empty">No galleys.</p>'


CSS = """
:root{--bg:#fbfbfa;--fg:#1d1d1b;--muted:#6b6b66;--line:#e3e2dd;--card:#fff;--warn:#8a5a00;--warnbg:#fff4dc;--info:#1d4f91;--infobg:#e8f0fb;--bad:#8f1d1d;--badbg:#fbe9e9}
@media (prefers-color-scheme:dark){:root{--bg:#151514;--fg:#ececea;--muted:#a3a39d;--line:#33332f;--card:#1d1d1b;--warn:#f3c26b;--warnbg:#3a2c10;--info:#9cc2f5;--infobg:#14253d;--bad:#f2a3a3;--badbg:#3b1717}}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,-apple-system,sans-serif}
main{max-width:1100px;margin:0 auto;padding:16px}
nav a{margin-right:14px}a{color:var(--info)}
h1{font-size:20px;margin:8px 0}h2{font-size:17px;border-bottom:1px solid var(--line);padding-bottom:4px;margin-top:28px}
h3{font-size:14px;margin:18px 0 6px}h5{font-size:13px;margin:10px 0 4px}.meta{color:var(--muted)}
table{border-collapse:collapse;width:100%;background:var(--card);display:block;overflow-x:auto}
th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:600}
.missing{color:var(--muted)}.warn{color:var(--warn);font-size:12px}.empty{color:var(--muted)}
.card{border:1px solid #8884;border-radius:6px;padding:4px 12px;margin:8px 0}.cmd{user-select:all;cursor:pointer}
.banner{padding:8px 12px;margin:6px 0;border-radius:6px}.banner.partial{background:var(--warnbg);color:var(--warn)}
.banner.stale{background:var(--badbg);color:var(--bad)}.banner.info{background:var(--infobg);color:var(--info)}
.drill{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:8px 12px;margin:10px 0}
.drill:target{outline:2px solid var(--info)}dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 12px}dt{color:var(--muted)}
ul.src{margin:0;padding-left:16px}code{font-size:12px}.note{color:var(--muted);font-size:12px}
"""


def load_inbox(root):
    """The inbox cards for this project, or None when they cannot be read (the panel then says so)."""
    try:
        sys.path.insert(0, HERE)
        import inbox
        return inbox.build(root)
    except Exception:
        return None


def view_inbox(box):
    if box is None:
        return '<p class="empty">Inbox unavailable for this view.</p>'
    if not box.get("items"):
        return '<p class="empty">Nothing needs you.</p>'
    cards = []
    for i in box["items"]:
        acs = "".join("<li>%s</li>" % e(a) for a in i.get("acceptance") or [])
        cards.append('<section class="card"><h3>%s · %s <small>[%s]</small></h3><p>%s</p>%s%s'
                     '<p>Run (click to select): <code class="cmd">%s</code></p></section>'
                     % (e(i["kind"].upper()), link("g", i["galley"], i["galley"]), e(i["status"]), e(i.get("why") or ""),
                        "<p>Problem: %s</p>" % e(i["problem"]) if i.get("problem") else "",
                        "<ul>%s</ul>" % acs if acs else "", e(i["command"])))
    return "".join(cards)


def render(env, now=None, inbox=None, with_inbox=False):
    d = env.get("data") or {}
    bn = "".join('<div class="banner %s" role="status">%s</div>' % (e(k), e(t)) for k, t in banners(env, now))
    views = [("delivery", "Delivery", view_delivery), ("execution", "Agent execution", view_execution),
             ("economics", "Economics", view_economics), ("quality", "Quality", view_quality),
             ("intelligence", "Intelligence", view_intelligence)]
    if with_inbox:
        views.insert(0, ("inbox", "Needs you", lambda _d: view_inbox(inbox)))
    nav = "".join('<a href="#%s">%s</a>' % (k, t) for k, t, _ in views) + '<a href="#portfolio">Drill-down</a>'
    body = "".join('<h2 id="%s">%s</h2>%s' % (k, t, f(d)) for k, t, f in views)
    return ("<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\">"
            "<title>CodePress Dashboard</title><style>%s</style></head><body><main><h1>CodePress</h1>"
            "<p class=meta>Read model v%s · scope %s · generated %s · read-only</p><nav>%s</nav>%s%s"
            "<h2 id=\"portfolio\">Portfolio drill-down</h2>%s</main></body></html>\n"
            % (CSS, e(env.get("schema_version")), e(env.get("scope")), e(env.get("generated")), nav, bn, body, drilldown(d)))


def serve(root, port):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.split("?")[0] not in ("/", "/index.html"):
                self.send_error(404)
                return
            try:
                page, code = render(read_model(root), inbox=load_inbox(root), with_inbox=True).encode(), 200
            except Exception as ex:  # the read model failed: say so, never show zeros
                page, code = ("<!doctype html><title>CodePress Dashboard</title><p>Read model unavailable: %s</p>"
                              % e(type(ex).__name__)).encode(), 503
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

    s = HTTPServer(("127.0.0.1", port), H)
    print("CodePress dashboard on http://127.0.0.1:%d/ (read-only; Ctrl-C to stop)" % s.server_address[1])
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="codepress dashboard")
    ap.add_argument("--root", default=".")
    ap.add_argument("--render", action="store_true", help="print the HTML instead of serving it")
    ap.add_argument("--from", dest="src", help="a saved `codepress observe --json` envelope")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    if a.render or a.src:
        env = json.load(open(a.src)) if a.src else read_model(root)
        sys.stdout.write(render(env, inbox=None if a.src else load_inbox(root), with_inbox=not a.src))
        return 0
    return serve(root, a.port)


if __name__ == "__main__":
    sys.exit(main())
