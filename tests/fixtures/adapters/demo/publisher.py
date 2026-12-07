"""Demo publisher (contract 10): a daily CodePress aggregate as one stored record.

The send route answers 409 when a record for that day and type exists. The body embeds payload_sha256, so a 409 is resolved by reading the record back: the same hash
means the window is already there (confirmed), a different one is a conflict and nothing is overwritten.
Only the routes declared in adapter.json are used.

The key is read from the env var named by `key-env` at send time only. The owner key is refused by name and never read.
"""
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = json.load(open(os.path.join(HERE, "adapter.json")))["publish"]
TIMEOUT = float(os.environ.get("CODEPRESS_PUBLISH_TIMEOUT") or 5)
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _root(cfg):
    return cfg.get("_root") or os.getcwd()


def requirements(cfg, env):
    out = []
    dec = cfg.get("credential-decision")
    if not dec:
        out.append("credential-decision is blank: real sends need a recorded security decision on a scoped "
                   "publishing credential (the owner key is never used)")
    elif not os.path.isfile(os.path.join(_root(cfg), str(dec))):
        out.append("credential-decision %s does not exist" % dec)
    if not cfg.get("domain") or not NAME.match(str(cfg.get("domain"))):
        out.append("domain is blank or invalid: a store domain must be registered first (none is assumed)")
    elif not cfg.get("domain-registered-on"):
        out.append("domain-registered-on is blank: record when the domain was registered in the store")
    if cfg.get("data-classification") != "personal":
        out.append("data-classification must be 'personal' for a personal store (got %r); work or client "
                   "data stays in its own environment" % cfg.get("data-classification"))
    if not cfg.get("space") or not NAME.match(str(cfg.get("space"))):
        out.append("space is blank or invalid")
    kenv = cfg.get("key-env")
    if not kenv:
        out.append("key-env is unset")
    elif kenv in SPEC["forbidden_key_envs"]:
        out.append("key-env %s names the owner credential, which is never used" % kenv)
    elif not env.get(kenv):
        out.append("key-env %s is not set in the environment" % kenv)
    uenv = cfg.get("endpoint-env") or "CODEPRESS_DEMO_URL"
    url = env.get(uenv) or ""
    u = urllib.parse.urlparse(url)
    if not url:
        out.append("endpoint-env %s is not set" % uenv)
    elif u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
        out.append("endpoint must be https (plain http only to a loopback address)")
    return out


def _type(ctx):
    kind = "retraction" if ctx.get("retraction") else "daily"
    return "codepress-%s-%s-v1" % (ctx.get("instance_id") or "unknown", kind)


def render(payload, ctx, cfg):
    """The exact JSON body POSTed to /records — what the preview prints is what is sent."""
    content = "\n".join([
        "# CodePress %s — window to %s" % ("retraction" if ctx.get("retraction") else "daily aggregate",
                                            ctx.get("window_to")),
        "",
        "payload_sha256: %s" % ctx["payload_sha256"],
        "",
        "```json",
        json.dumps(payload, indent=2, sort_keys=True),
        "```",
        "",
    ])
    return json.dumps({"space": cfg.get("space"), "domain": cfg.get("domain"), "type": _type(ctx), "content": content,
                       "source": "codepress"}, sort_keys=True)


def destination(cfg):
    return "demo:%s/%s" % (cfg.get("space") or "-", cfg.get("domain") or "-")


def _url(cfg, env, path):
    return (env.get(cfg.get("endpoint-env") or "CODEPRESS_DEMO_URL") or "").rstrip("/") + path


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the bearer key must not travel to another host or scheme."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _req(method, url, key=None, data=None):
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if key:
        headers["Authorization"] = "Bearer " + key
    r = urllib.request.Request(url, data=data, method=method, headers=headers)
    with _OPENER.open(r, timeout=TIMEOUT) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def available(cfg, env):
    try:
        st, _ = _req("GET", _url(cfg, env, "/health"))
        return 200 <= st < 300
    except Exception:
        return False


def _readback(body, ctx, cfg, env, key):
    t = json.loads(body)["type"]
    day = dt.datetime.now(dt.timezone.utc).date().isoformat()
    path = "spaces/%s/records/%s/%s-%s.md" % (cfg["space"], cfg["domain"], day, t)
    try:
        st, text = _req("GET", _url(cfg, env, "/record?" + urllib.parse.urlencode({"path": path})), key)
        content = json.loads(text).get("content") or ""
    except urllib.error.HTTPError as e:
        return {"status": "conflict", "record_id": path, "reason": "read-back failed (HTTP %d)" % e.code}
    except Exception as e:
        return {"status": "unavailable", "reason": "read-back: %s" % type(e).__name__}
    m = re.search(r"payload_sha256:\s*([0-9a-f]{64})", content)
    if m and m.group(1) == ctx.get("payload_sha256"):
        return {"status": "confirmed", "record_id": path}
    return {"status": "conflict", "record_id": path, "reason": "existing record has a different payload_sha256"}


def send(body, ctx, cfg, env):
    key = env.get(cfg["key-env"])
    if ctx.get("readback_only"):
        return _readback(body, ctx, cfg, env, key)
    try:
        st, text = _req("POST", _url(cfg, env, "/records"), key, body.encode())
        try:
            rid = json.loads(text).get("written")
        except ValueError:
            rid = None
        return {"status": "sent", "record_id": rid if isinstance(rid, str) else None}
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return _readback(body, ctx, cfg, env, key)
        if 300 <= e.code < 400:
            return {"status": "failed", "reason": "HTTP %d redirect refused" % e.code}
        if e.code >= 500:
            return {"status": "unavailable", "reason": "HTTP %d" % e.code}
        return {"status": "failed", "reason": "HTTP %d" % e.code}
    except Exception as e:
        return {"status": "unavailable", "reason": type(e).__name__}
