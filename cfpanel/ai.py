"""The built-in helper: Cloudflare Workers AI (free tier), with the person's OWN token and account.

Rules I built in:
  * Free allowance only. Cloudflare gives every account 10,000 neurons a day (reset 00:00 UTC). I count
    every call, check Cloudflare's own count when the token can read it, and STOP before the cap you set
    (9,000 by default, never more than 10,000). Only models with a known free-tier price are allowed.
  * It only sends what you send: your chat message, the text or log lines you pick, and (if you leave it on)
    a short panel summary with names, ports and statuses. Tokens, keys and IP addresses are scrubbed first.
  * It never changes anything by itself. It can only PROPOSE steps; each one runs only after you click Approve,
    and deletes ask a second time.
"""
import json
import re
import time
from datetime import datetime, timedelta

from . import scheduler, wafrules
from .cfapi import CFError

FREE_NEURONS_PER_DAY = 10_000
DEFAULT_CAP = 9_000

# neurons per 1M tokens (input, output), from Cloudflare's Workers AI pricing page.
MODELS = {
    "@cf/meta/llama-3.1-8b-instruct-fp8-fast": (4119, 34868, "Llama 3.1 8B fast (default, very light)"),
    "@cf/meta/llama-3.2-3b-instruct": (4625, 30475, "Llama 3.2 3B (lightest)"),
    "@cf/qwen/qwen3-30b-a3b-fp8": (4625, 30475, "Qwen3 30B A3B (smart, still light)"),
    "@cf/google/gemma-4-26b-a4b-it": (9091, 27273, "Gemma 4 26B A4B"),
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": (26668, 204805, "Llama 3.3 70B (smartest, uses ~6x more)"),
}
DEFAULT_MODEL = "@cf/meta/llama-3.1-8b-instruct-fp8-fast"


class BudgetError(Exception):
    pass


# ---------------------------------------------------------------- privacy scrubbing
_SCRUB = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{12,}"), r"\1[hidden]"),
    (re.compile(r"eyJ[A-Za-z0-9_=-]{10,}(?:\.[A-Za-z0-9_=-]+){0,2}"), "[hidden token]"),
    (re.compile(r"\b[a-fA-F0-9]{32,}\b"), "[hidden key]"),
    (re.compile(r"\b[A-Za-z0-9_-]{40}\b"), "[hidden token]"),
    (re.compile(r"(?i)(token|secret|password|api[_-]?key)(\s*[=:]\s*)\S+"), r"\1\2[hidden]"),
    (re.compile(r"\b(?!127\.)(?!0\.)(\d{1,3}\.){3}\d{1,3}\b"), "[IP]"),
]


def redact(text):
    text = str(text or "")
    for rx, rep in _SCRUB:
        text = rx.sub(rep, text)
    return text


def est_tokens(text):
    return max(1, len(text) // 3 + 1)


def neurons(model, tin, tout):
    rin, rout, _ = MODELS[model]
    return tin * rin / 1e6 + tout * rout / 1e6


# ---------------------------------------------------------------- actions the helper may PROPOSE
def _s(p, k, default=""):
    v = p.get(k, default)
    return str(v).strip()[:300] if v is not None else default


def _a_health(e, p):
    return e.health_check()


def _a_cert(e, p):
    return e.tunnel_cert_check()


def _a_updates(e, p):
    return e.check_updates()["summary"]


def _a_update_cfd(e, p):
    return "Installed cloudflared " + e.update_cloudflared()["version"] + " (checksum and signature verified)."


def _a_site(verb):
    def run(e, p):
        s = e.site_by_name(_s(p, "name"))
        getattr(e, f"site_{verb}")(s)
        return f"{verb.title()}ed {s['name']}." if verb != "stop" else f"Stopped {s['name']}."
    return run


def _a_add_site(e, p):
    kind = _s(p, "kind", "static") or "static"
    if kind not in ("static", "php", "python"):
        raise ValueError("Site type must be static, php or python.")
    port = int(p.get("port") or 0) or None
    from .webserver import suggest_port
    port = port or suggest_port({int(s["port"] or 0) for s in e.db.sites()})
    if e.db.port_in_use_by_site(port):
        raise ValueError(f"Port {port} is already used by another site.")
    sid = e.db.save_site({"name": _s(p, "name") or "My site", "kind": kind, "folder": _s(p, "folder"), "port": port,
                          "command": _s(p, "command"), "autostart": 1, "auto_restart": 1, "hostname": "",
                          "health_path": "/"})
    e.db.log("sites", f"Added site {_s(p, 'name')}", f"port {port}", source="helper (approved)")
    return f"Added the site on port {port} (id {sid}). Start it from Sites."


def _a_tunnel(verb):
    def run(e, p):
        getattr(e, f"tunnel_{verb}")()
        return f"Tunnel {verb}ed." if verb == "start" else "Tunnel stopped."
    return run


def _a_route(e, p):
    e.tunnel_route(_s(p, "hostname"), _s(p, "service"))
    return f"{_s(p, 'hostname')} now goes to {_s(p, 'service')} through the tunnel."


def _rec(p):
    t = _s(p, "type", "A").upper()
    if t not in ("A", "AAAA", "CNAME", "TXT", "MX", "CAA", "SRV", "NS"):
        raise ValueError("Unsupported record type.")
    return {"type": t, "name": _s(p, "name"), "content": _s(p, "content"), "proxied": bool(p.get("proxied")),
            "ttl": 1, "priority": p.get("priority")}


def _a_dns_add(e, p):
    e.dns_add(_rec(p))
    return "Record added (a DNS backup was saved first)."


def _a_dns_update(e, p):
    r = _rec(p)
    hits = e.dns_find(r["name"], r["type"])
    if len(hits) != 1:
        raise ValueError(f"I found {len(hits)} matching records, so I didn't change anything. Use the DNS page.")
    e.dns_update(hits[0]["id"], r)
    return "Record updated (a DNS backup was saved first)."


def _a_dns_delete(e, p):
    hits = e.dns_find(_s(p, "name"), _s(p, "type", "A").upper())
    if len(hits) != 1:
        raise ValueError(f"I found {len(hits)} matching records, so I deleted nothing.")
    e.dns_delete(hits[0]["id"], f"{hits[0]['type']} {hits[0]['name']}")
    return "Record deleted (a DNS backup was saved first)."


def _a_purge(e, p):
    urls = p.get("urls") or []
    if isinstance(urls, str):
        urls = [u for u in re.split(r"[\s,]+", urls) if u]
    cf, z = e.cf(), e.need_zone()
    if urls:
        cf.purge_urls(z, urls)
        e.db.log("cache", "Purged URLs", "\n".join(urls), source="helper (approved)")
        return f"Purged {len(urls)} URL(s)."
    cf.purge_everything(z)
    e.db.log("cache", "Purged everything", source="helper (approved)")
    return "Purged the whole cache."


ALLOWED_SETTINGS = {"always_use_https": ("on", "off"), "development_mode": ("on", "off"),
                    "security_level": ("essentially_off", "low", "medium", "high", "under_attack")}


def _a_setting(e, p):
    name, val = _s(p, "setting"), _s(p, "value")
    if name not in ALLOWED_SETTINGS or val not in ALLOWED_SETTINGS[name]:
        raise ValueError("That setting isn't one the helper may change.")
    e.cf().set_setting(e.need_zone(), name, val)
    e.db.log("security", f"Set {name} = {val}", source="helper (approved)")
    return f"{name} is now {val}."


def _a_rule(e, p):
    params = p.get("params") if isinstance(p.get("params"), dict) else p
    params = {k: v for k, v in params.items() if k in ("countries", "codes", "path", "requests")}
    built = wafrules.build(_s(p, "template"), **params)
    cf, z = e.cf(), e.need_zone()
    _, rules = cf.phase_rules(z, built["phase"])
    if len(rules) >= wafrules.FREE_LIMITS[built["phase"]]:
        raise ValueError("The free plan's rules of this kind are all used. Delete one on the Security page first. "
                         "(I won't turn on a paid plan.)")
    cf.add_phase_rule(z, built["phase"], built["rule"])
    e.db.log("security", f"Added firewall rule: {built['rule']['description']}", built["rule"]["expression"],
             source="helper (approved)")
    return f"Added: {built['rule']['description']}"


def _a_schedule(e, p):
    kind = _s(p, "kind")
    if kind not in scheduler.KINDS:
        raise ValueError("Unknown job type.")
    params = p.get("params") if isinstance(p.get("params"), dict) else {}
    if kind in ("r2_backup", "r2_sync") and not (params.get("folder") and params.get("bucket")):
        raise ValueError("A backup job needs a folder and a bucket.")
    sid = e.add_schedule({"name": _s(p, "name") or scheduler.KINDS[kind], "kind": kind,
                          "every": _s(p, "every", "daily") or "daily", "at_time": _s(p, "at_time", "03:00") or "03:00",
                          "weekday": int(p.get("weekday") or 0), "hours": int(p.get("hours") or 6),
                          "params": params, "enabled": 1})
    return f"Scheduled (job {sid}). You can pause or change it on the Scheduler page."


def _a_backup(e, p):
    r = e.run_backup(_s(p, "folder"), _s(p, "bucket"), _s(p, "name") or "backup", source="helper (approved)")
    return f"Backed up to {r['bucket']}/{r['key']}."


def _a_sync(e, p):
    r = e.run_sync(_s(p, "folder"), _s(p, "bucket"), _s(p, "prefix"), source="helper (approved)")
    return f"Uploaded {r['uploaded']} file(s); nothing in R2 was deleted."


def _a_bucket(e, p):
    name = _s(p, "name").lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", name):
        raise ValueError("Bucket names: 3-63 lowercase letters, numbers and dashes.")
    e.cf().r2_create_bucket(name)
    e.db.log("r2", f"Created bucket {name}", source="helper (approved)")
    return f"Created bucket {name}."


def _a_remember(e, p):
    e.db.add_note(_s(p, "note"))
    return "Saved to the helper's notes (you can see and delete them on the Helper page)."


def _a_activity(e, p):
    hours = min(168, max(1, int(p.get("hours") or 24)))
    since = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    rows = [r for r in e.db.activity(300) if r["at"] >= since]
    return "\n".join(f"{r['at']} [{r['area']}] {'' if r['ok'] else 'FAILED '}{r['action']}" for r in reversed(rows)) \
        or "Nothing happened in that time."


# name: (title, risk, params help, function).  risk: look = read only, change = changes something,
# danger = deletes; asks twice.
ACTIONS = {
    "health_check": ("Run a health check", "look", "", _a_health),
    "tunnel_cert_check": ("Check the tunnel and certificates", "look", "", _a_cert),
    "check_updates": ("Check for updates (official releases)", "look", "", _a_updates),
    "show_activity": ("Show what happened", "look", "hours", _a_activity),
    "update_cloudflared": ("Download and install the newest official cloudflared", "change", "", _a_update_cfd),
    "start_site": ("Start a site", "change", "name", _a_site("start")),
    "stop_site": ("Stop a site", "change", "name", _a_site("stop")),
    "restart_site": ("Restart a site", "change", "name", _a_site("restart")),
    "add_site": ("Add a local site", "change", "name, kind(static|php|python), folder, port, command", _a_add_site),
    "start_tunnel": ("Start the tunnel", "change", "", _a_tunnel("start")),
    "stop_tunnel": ("Stop the tunnel", "change", "", _a_tunnel("stop")),
    "route_hostname": ("Send a hostname through the tunnel", "change", "hostname, service(http://localhost:PORT)",
                       _a_route),
    "dns_add": ("Add a DNS record", "change", "type, name, content, proxied", _a_dns_add),
    "dns_update": ("Change a DNS record", "change", "type, name, content, proxied", _a_dns_update),
    "dns_delete": ("DELETE a DNS record", "danger", "type, name", _a_dns_delete),
    "purge_cache": ("Purge the cache", "change", "urls (optional list; empty = everything)", _a_purge),
    "zone_setting": ("Change a website setting", "change",
                     "setting(always_use_https|development_mode|security_level), value", _a_setting),
    "add_firewall_rule": ("Add a firewall rule", "change",
                          "template(" + "|".join(wafrules.TEMPLATES) + "), params{countries|path|requests}", _a_rule),
    "schedule_job": ("Add a scheduled job", "change",
                     "kind(" + "|".join(scheduler.KINDS) + "), name, every(hourly|daily|weekly), at_time(HH:MM), "
                     "weekday(0=Mon), hours, params{folder,bucket,name,prefix}", _a_schedule),
    "run_backup": ("Back up a folder to R2 now", "change", "folder, bucket, name", _a_backup),
    "sync_folder": ("Upload a folder to R2 (one-way)", "change", "folder, bucket, prefix", _a_sync),
    "create_bucket": ("Create an R2 bucket", "change", "name", _a_bucket),
    "remember": ("Save a note to the helper's memory", "change", "note", _a_remember),
}


def describe_action(a):
    title, risk, _, _ = ACTIONS[a["action"]]
    p = a.get("params") or {}
    shown = ", ".join(f"{k}: {v}" for k, v in p.items() if v not in ("", None, [], {}))
    return title + (f" ({shown})" if shown else "")


def run_action(engine, a):
    fn = ACTIONS[a["action"]][3]
    res = fn(engine, a.get("params") or {})
    engine.db.log("helper", f"Approved step: {describe_action(a)}", str(res)[:1000], source="you (approved)")
    return res


def parse_reply(text):
    """Splits the model's reply into (text for the person, [proposed actions]). Unknown actions are dropped."""
    acts, body = [], text or ""
    blocks = re.findall(r"```(?:actions|json)?\s*(\[.*?\]|\{.*?\})\s*```", body, flags=re.S)
    for b in blocks:
        try:
            data = json.loads(b)
        except ValueError:
            continue
        if isinstance(data, dict):
            data = data.get("actions") or [data]
        for a in data if isinstance(data, list) else []:
            if isinstance(a, dict) and a.get("action") in ACTIONS:
                params = a.get("params") if isinstance(a.get("params"), dict) else {}
                acts.append({"action": a["action"], "params": params, "why": str(a.get("why") or "")[:300],
                             "risk": ACTIONS[a["action"]][1]})
    body = re.sub(r"```(?:actions|json)?\s*(\[.*?\]|\{.*?\})\s*```", "", body, flags=re.S).strip()
    return body, acts[:6]


SYSTEM = """You are the built-in helper inside "Tony Ford's CloudFlare Server Panel", a free Windows app that
hosts websites, apps and files from the user's PC through Cloudflare (Tunnel, DNS, R2 storage, Pages, security,
analytics). Answer in short, plain, friendly words. Step-by-step when it helps.

Rules:
- Free plans only. Never suggest paid Cloudflare plans or add-ons. If something needs a paid plan, say so plainly.
- Never ask for the API token, R2 keys or passwords, and never repeat secrets.
- You cannot change anything yourself. To do something in the panel, PROPOSE steps in ONE fenced block:
```actions
[{"action": "name", "params": {...}, "why": "short reason"}]
```
  The user approves each step with one click. Only use these actions:
%ACTIONS%
- Deleting is a last resort; prefer pausing or changing. Keep proposals few (1-4) and exact.
- Hosting here goes: local site (127.0.0.1:port) -> Cloudflare Tunnel -> hostname. No router ports are opened.
- R2 free tier: 10 GB storage, 1M writes, 10M reads a month. Backups are dated .zip files that never overwrite.
- If you are unsure, say what you'd check and ask.
"""


class Helper:
    def __init__(self, db, engine):
        self.db = db
        self.engine = engine
        self._remote = (0.0, None)              # (checked at, neurons) from Cloudflare's analytics

    # ------------------------------------------------------------ settings
    def enabled(self):
        return bool(self.db.get("ai.enabled", True))

    def model(self):
        m = self.db.get("ai.model", DEFAULT_MODEL)
        return m if m in MODELS else DEFAULT_MODEL

    def cap(self):
        return max(100, min(FREE_NEURONS_PER_DAY, int(self.db.get("ai.daily_cap", DEFAULT_CAP) or DEFAULT_CAP)))

    def include_summary(self):
        return bool(self.db.get("ai.include_summary", True))

    # ------------------------------------------------------------ budget
    def used_today(self, refresh=False):
        local = float(self.db.ai_usage()["neurons"])
        at, remote = self._remote
        if refresh or time.time() - at > 600:
            try:
                remote = self.engine.cf().ai_neurons_today()
            except Exception:
                remote = None
            self._remote = (time.time(), remote)
        return max(local, remote or 0.0), remote is not None

    def budget_text(self):
        used, from_cf = self.used_today()
        return (f"{used:,.0f} of {self.cap():,} neurons used today (free: {FREE_NEURONS_PER_DAY:,}/day, resets 00:00 UTC)"
                + ("" if from_cf else " - counted by this app"))

    # ------------------------------------------------------------ the request
    def build_messages(self, user_text, history=(), attachment=""):
        acts = "\n".join(f"  {k}: {v[0]}" + (f" [params: {v[2]}]" if v[2] else "") + (" (DELETES)" if v[1] == "danger" else "")
                         for k, v in ACTIONS.items())
        sys_msg = SYSTEM.replace("%ACTIONS%", acts)
        notes = self.db.notes()
        if notes:
            sys_msg += "\nNotes the user asked you to remember:\n" + "\n".join(f"- {n['note']}" for n in notes[-20:])
        if self.include_summary():
            sys_msg += "\nCurrent panel summary (no secrets):\n" + redact(self.engine.summary())
        msgs = [{"role": "system", "content": sys_msg}]
        for h in list(history)[-8:]:
            if h["role"] in ("user", "assistant"):
                msgs.append({"role": h["role"], "content": redact(h["content"])[:2500]})
        content = redact(user_text)
        if attachment:
            content += "\n\n--- What I picked to show you ---\n" + redact(attachment)[-6000:]
        msgs.append({"role": "user", "content": content})
        return msgs

    def ask(self, user_text, history=(), attachment="", max_tokens=700):
        if not self.enabled():
            raise BudgetError("The AI helper is turned off (Settings).")
        model = self.model()
        msgs = self.build_messages(user_text, history, attachment)
        tin = sum(est_tokens(m["content"]) for m in msgs)
        worst = neurons(model, tin, max_tokens)
        used, _ = self.used_today()
        if used + worst > self.cap():
            raise BudgetError(f"I stopped here to stay inside the free Workers AI allowance: {used:,.0f} of your "
                              f"{self.cap():,} neuron daily cap is used. It resets at 00:00 UTC. Nothing was sent.")
        try:
            res = self.engine.cf().ai_run(model, msgs, max_tokens=max_tokens) or {}
        except CFError as ex:
            if any(c in (3036, 4006) for c in ex.codes) or "neuron" in str(ex).lower() or ex.status == 429:
                self.db.add_ai_usage(0)
                raise BudgetError("Cloudflare says today's free Workers AI allowance is used up. It resets at "
                                  "00:00 UTC. Nothing was charged.")
            raise
        text = res.get("response")
        if text is None and res.get("choices"):
            text = ((res["choices"][0].get("message") or {}).get("content")) or ""
        if not isinstance(text, str):
            text = json.dumps(text)
        usage = res.get("usage") or {}
        spent = neurons(model, int(usage.get("prompt_tokens") or tin),
                        int(usage.get("completion_tokens") or est_tokens(text)))
        self.db.add_ai_usage(spent)
        body, acts = parse_reply(text)
        return {"text": body, "actions": acts, "neurons": spent, "model": model}
