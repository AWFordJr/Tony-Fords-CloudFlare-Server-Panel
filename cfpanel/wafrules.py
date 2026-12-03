"""Firewall rule templates for the FREE plan (custom rules: 5 rules; rate limiting: 1 rule, 10-second
period, 10-second block). Every rule is shown to you to check before it's added."""
import re

COUNTRY_RE = re.compile(r"^[A-Z]{2}$")


def block_countries(codes):
    codes = sorted({c.strip().upper() for c in codes if c.strip()})
    bad = [c for c in codes if not COUNTRY_RE.match(c)]
    if bad or not codes:
        raise ValueError("Use two-letter country codes, like CN, RU (comma separated).")
    expr = "(ip.src.country in {" + " ".join(f'"{c}"' for c in codes) + "})"
    return {"phase": "http_request_firewall_custom",
            "rule": {"description": "Block countries: " + ", ".join(codes), "expression": expr, "action": "block",
                     "enabled": True}}


BAD_BOT_AGENTS = ["sqlmap", "nikto", "masscan", "zgrab", "nmap", "python-requests", "go-http-client", "curl/",
                  "wget/", "libwww-perl", "semrushbot", "ahrefsbot", "mj12bot", "dotbot", "petalbot"]


def block_bad_bots(extra=()):
    agents = BAD_BOT_AGENTS + [a.strip().lower() for a in extra if a.strip()]
    parts = " or ".join(f'lower(http.user_agent) contains "{a}"' for a in agents)
    expr = f'(http.user_agent eq "") or ({parts})'
    # Known good bots (search engines) are always let through.
    expr = f"(not cf.client.bot) and ({expr})"
    return {"phase": "http_request_firewall_custom",
            "rule": {"description": "Block bad bots and scanners", "expression": expr, "action": "block",
                     "enabled": True}}


def challenge_admin(path="/admin"):
    path = "/" + path.strip().strip("/")
    return {"phase": "http_request_firewall_custom",
            "rule": {"description": f"Challenge visitors to {path}",
                     "expression": f'(starts_with(http.request.uri.path, "{path}"))', "action": "managed_challenge",
                     "enabled": True}}


def block_wp_probes():
    paths = ["/wp-login.php", "/xmlrpc.php", "/wp-admin", "/.env", "/.git"]
    parts = " or ".join(f'starts_with(http.request.uri.path, "{p}")' for p in paths)
    return {"phase": "http_request_firewall_custom",
            "rule": {"description": "Block common attack probes (/.env, /.git, WordPress login)",
                     "expression": f"({parts})", "action": "block", "enabled": True}}


def rate_limit_login(path="/login", requests=10):
    """Free plan: period and block time must both be 10 seconds; match on the URL path."""
    path = "/" + path.strip().strip("/")
    requests = max(1, int(requests))
    return {"phase": "http_ratelimit",
            "rule": {"description": f"Rate limit {path} ({requests} per 10 s per IP)",
                     "expression": f'(http.request.uri.path eq "{path}")', "action": "block", "enabled": True,
                     "ratelimit": {"characteristics": ["cf.colo.id", "ip.src"], "period": 10,
                                   "requests_per_period": requests, "mitigation_timeout": 10}}}


TEMPLATES = {
    "block_countries": ("Block countries", block_countries),
    "block_bad_bots": ("Block bad bots and scanners", block_bad_bots),
    "challenge_admin": ("Challenge an admin path", challenge_admin),
    "block_probes": ("Block common attack probes", block_wp_probes),
    "rate_limit_login": ("Rate-limit a login page (free plan: 1 rule)", rate_limit_login),
}


def build(template, **params):
    if template not in TEMPLATES:
        raise ValueError(f"Unknown rule template: {template}")
    fn = TEMPLATES[template][1]
    if template == "block_countries":
        codes = params.get("countries") or params.get("codes") or ""
        if isinstance(codes, str):
            codes = codes.replace(";", ",").split(",")
        return fn(codes)
    if template == "challenge_admin":
        return fn(params.get("path") or "/admin")
    if template == "rate_limit_login":
        return fn(params.get("path") or "/login", params.get("requests") or 10)
    return fn()


FREE_LIMITS = {"http_request_firewall_custom": 5, "http_ratelimit": 1}
