"""Docs screenshots with made-up demo data and a FAKE Cloudflare (no real account is touched).
    xvfb-run -s "-screen 0 1600x940x24" python tools/screenshots.py
"""
import os
import random
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
os.environ["CFP_DATA_DIR"] = tempfile.mkdtemp(prefix="cfp-shots-")

from PIL import ImageGrab  # noqa: E402

from cfpanel import cloudflared, gui, net, webserver  # noqa: E402
from cfpanel.agreement import AGREEMENT_VERSION  # noqa: E402
from cfpanel.db import DB  # noqa: E402
from fakecf import ACCOUNT, GOOD_TOKEN, ZONE, FakeCloudflare  # noqa: E402

fake = FakeCloudflare()
net.transport = fake
cloudflared.version = lambda path=None: "2026.11.1"
cloudflared.installed = lambda: True
cloudflared.service_state = lambda: "not installed"

fake.dns = {f"r{i}": dict(id=f"r{i}", proxiable=t in ("A", "AAAA", "CNAME"), ttl=1, comment=c, **rec)
            for i, (t, rec, c) in enumerate([
                ("CNAME", {"type": "CNAME", "name": "example.com", "content": "1111-0.cfargotunnel.com", "proxied": True},
                 "Cloudflare Tunnel"),
                ("CNAME", {"type": "CNAME", "name": "blog.example.com", "content": "1111-0.cfargotunnel.com",
                           "proxied": True}, "Cloudflare Tunnel"),
                ("CNAME", {"type": "CNAME", "name": "files.example.com", "content": "1111-0.cfargotunnel.com",
                           "proxied": True}, "Cloudflare Tunnel"),
                ("CNAME", {"type": "CNAME", "name": "www.example.com", "content": "example.com", "proxied": True}, ""),
                ("MX", {"type": "MX", "name": "example.com", "content": "route1.mx.cloudflare.net", "priority": 10}, ""),
                ("TXT", {"type": "TXT", "name": "example.com", "content": "\"v=spf1 include:_spf.mx.cloudflare.net ~all\""},
                 "Email Routing"),
                ("TXT", {"type": "TXT", "name": "_dmarc.example.com", "content": "\"v=DMARC1; p=none\""}, ""),
            ])}
fake.tunnels = {"1111-0": {"id": "1111-0", "name": "home-server", "status": "healthy",
                           "connections": [{}, {}, {}, {}]}}
fake.tunnel_configs = {"1111-0": {"ingress": [{"hostname": "example.com", "service": "http://localhost:8080"},
                                              {"hostname": "blog.example.com", "service": "http://localhost:8081"},
                                              {"hostname": "files.example.com", "service": "http://localhost:8082"},
                                              {"service": "http_status:404"}]}}
fake.rulesets = {"http_request_firewall_custom": {"id": "rs-http_request_firewall_custom", "rules": [
    {"id": "r1", "description": "Block common attack probes (/.env, /.git, WordPress login)", "action": "block",
     "enabled": True, "expression": '(starts_with(http.request.uri.path, "/.env") or ...)'},
    {"id": "r2", "description": "Challenge visitors to /admin", "action": "managed_challenge", "enabled": True,
     "expression": '(starts_with(http.request.uri.path, "/admin"))'}]},
    "http_ratelimit": {"id": "rs-http_ratelimit", "rules": [
        {"id": "r3", "description": "Rate limit /login (10 per 10 s per IP)", "action": "block", "enabled": True,
         "expression": '(http.request.uri.path eq "/login")'}]}}
fake.access_apps = [{"id": "app1", "name": "Protect blog.example.com/admin", "domain": "blog.example.com/admin",
                     "type": "self_hosted"}]
fake.widgets = [{"name": "Contact form", "sitekey": "0x4AAAAAAADemoSiteKey", "mode": "managed",
                 "domains": ["example.com"]}]
for k, size in (("backups/Family-Photos/2026-12-01_030000.zip", 734_003_200),
                ("backups/Family-Photos/2026-12-02_030000.zip", 734_110_100),
                ("backups/Family-Photos/2026-12-03_030000.zip", 735_000_000),
                ("backups/Blog/2026-12-03_030500.zip", 12_400_000),
                ("web/index.html", 5120), ("web/css/site.css", 18000), ("web/img/logo.png", 92000)):
    fake.objects[("site-backups", k)] = (b"x" * 10, {"modified": "2026-12-03T08:00:00.000Z"})
fake.buckets.append({"name": "public-downloads"})

db = DB()
db.set("agreement.version", AGREEMENT_VERSION)
db.set("agreement.at", "2026-12-01 20:14:00")
db.set_secret("cf_token", GOOD_TOKEN)
db.set_secret("r2_access_key", "AKFAKE")
db.set_secret("r2_secret_key", "SKFAKE" * 6)
db.set("cf.account_id", ACCOUNT)
db.set("cf.account_name", "Example Account")
db.set("cf.zone_id", ZONE)
db.set("cf.zone_name", "example.com")
db.set("tunnel.id", "1111-0")
db.set("tunnel.name", "home-server")
db.set_secret("tunnel_token", "eyJfake")
db.set("tunnel.routes", [{"hostname": "example.com", "service": "http://localhost:8080"},
                         {"hostname": "blog.example.com", "service": "http://localhost:8081"},
                         {"hostname": "files.example.com", "service": "http://localhost:8082"}])
db.set("r2.default_bucket", "site-backups")
db.set("tray.on", False)
demo = tempfile.mkdtemp(prefix="cfp-demo-sites-")
sites = []
for name, port, host in (("Home page", 8080, "example.com"), ("Blog", 8081, "blog.example.com"),
                         ("File drop", 8082, "files.example.com")):
    f = os.path.join(demo, name.replace(" ", "_"))
    os.makedirs(f)
    with open(os.path.join(f, "index.html"), "w") as fh:
        fh.write(f"<h1>{name}</h1>")
    sites.append(db.save_site({"name": name, "kind": "static", "folder": f"C:\\Sites\\{name.replace(' ', '')}",
                               "port": port, "autostart": 1, "auto_restart": 1, "hostname": host, "health_path": "/",
                               "_real": f}))
db.save_site({"name": "Guestbook API", "kind": "python", "folder": "C:\\Sites\\Guestbook", "port": 8090,
              "command": "python app.py --port {port}", "autostart": 0, "auto_restart": 1, "hostname": "",
              "health_path": "/health"})
from cfpanel import scheduler  # noqa: E402
for s in ({"name": "Nightly backup: Family Photos", "kind": "r2_backup", "every": "daily", "at_time": "03:00",
           "params": {"folder": "D:\\Photos", "bucket": "site-backups", "name": "Family Photos"}},
          {"name": "Nightly backup: Blog", "kind": "r2_backup", "every": "daily", "at_time": "03:05",
           "params": {"folder": "C:\\Sites\\Blog", "bucket": "site-backups", "name": "Blog"}},
          {"name": "Health check", "kind": "health_check", "every": "hourly", "hours": 1},
          {"name": "Weekly update check", "kind": "update_check", "every": "weekly", "at_time": "09:00", "weekday": 0},
          {"name": "Weekly DNS copy", "kind": "dns_backup", "every": "weekly", "at_time": "04:00", "weekday": 6}):
    s["enabled"] = 1
    s["next_run"] = scheduler.next_run(s)
    sid = db.save_schedule(s)
    db.mark_schedule_run(sid, {"r2_backup": "Saved backups/... (1,204 files)", "health_check": "All sites UP",
                               "update_check": "cloudflared 2026.11.1 is up to date.",
                               "dns_backup": "Saved dns-example.com-...json"}[s["kind"]], s["next_run"])
for d in (1, 2, 3):
    db.add_backup("site-backups", f"backups/Family-Photos/2026-12-0{d}_030000.zip", "D:\\Photos", 1204, 734_000_000, True)
db.add_backup("site-backups", "backups/Blog/2026-12-03_030500.zip", "C:\\Sites\\Blog", 312, 12_400_000, True)
now = time.time()
random.seed(4)
for i in range(60):
    db.add_metric(12 + random.random() * 18 + (25 if 20 < i < 26 else 0), 41 + random.random() * 4, 58, 2e5, 4e5,
                  at=now - (60 - i) * 60)
db.add_health("Site Blog", "down", "not running")
db.add_health("Site Blog", "up", "restarted -> HTTP 200 in 4 ms")
for area, action, detail, src in (
        ("setup", "Checked the token", "1 accounts, 1 zones", "you"),
        ("tunnel", "Created tunnel home-server", "1111-0", "you"),
        ("tunnel", "Route blog.example.com -> http://localhost:8081", "", "you"),
        ("dns", "DNS backup saved", "7 records", "you"),
        ("security", "Added firewall rule: Block common attack probes", "", "you"),
        ("scheduler", "Ran: Nightly backup: Family Photos", "Saved backups/Family-Photos/2026-12-03_030000.zip",
         "scheduler"),
        ("health", "Auto-restarted Blog", "not running; restarted -> HTTP 200", "system"),
        ("helper", "Approved step: Add a scheduled job (kind: health_check)", "Scheduled (job 3)", "you (approved)")):
    db.log(area, action, detail, source=src)
db.add_ai_usage(212.4)
db.add_note("My main site is the blog; photos back up every night.")
db.add_chat("user", "My blog went down last night. Can you check what happened and make sure it comes back by "
                    "itself next time?", {"attachment": "x\ny\nz"})
db.add_chat("assistant", "Here's what I see in the log you picked: the Blog site stopped at 02:14 and the health "
                         "check restarted it 2 minutes later, so it's already back up.\n\nTo catch it faster next "
                         "time, I suggest an hourly health check (it restarts crashed sites by itself) and a quick "
                         "check right now:",
            {"neurons": 31.2, "actions": [
                {"action": "health_check", "params": {}, "why": "See if everything is up right now", "risk": "look",
                 "status": "done", "result": "UP    Blog (port 8081): HTTP 200 in 4 ms\nUP    Home page (port 8080): "
                                             "HTTP 200 in 3 ms\nUP    Tunnel process in the app"},
                {"action": "schedule_job", "params": {"kind": "health_check", "name": "Health check",
                                                      "every": "hourly", "hours": 1},
                 "why": "Checks every hour and restarts a crashed site", "risk": "change", "status": "proposed"}]})
db.close()

logs_dir = os.path.join(os.environ["CFP_DATA_DIR"], "logs")
os.makedirs(logs_dir, exist_ok=True)
blog_id = [x for x in DB().sites() if x["name"] == "Blog"][0]["id"]
with open(os.path.join(logs_dir, f"site-{blog_id}.log"), "w") as fh:
    for i, (path, code) in enumerate([("/", 200), ("/posts/hello-world", 200), ("/css/site.css", 200),
                                      ("/.env", 404), ("/wp-login.php", 404), ("/posts/fixing-my-bike", 200),
                                      ("/feed.xml", 200), ("/img/header.jpg", 200), ("/admin", 200)]):
        fh.write(f"[2026-12-03 01:{10 + i:02d}:07] [IP] \"GET {path} HTTP/1.1\" {code} -\n")
with open(os.path.join(logs_dir, "cloudflared.log"), "w") as fh:
    fh.write("2026-12-03T06:00:01Z INF Starting tunnel tunnelID=1111-0\n"
             "2026-12-03T06:00:02Z INF Registered tunnel connection connIndex=0 location=ewr01 protocol=quic\n"
             "2026-12-03T06:00:02Z INF Registered tunnel connection connIndex=1 location=iad07 protocol=quic\n"
             "2026-12-03T06:00:03Z INF Registered tunnel connection connIndex=2 location=ewr05 protocol=quic\n"
             "2026-12-03T06:00:03Z INF Registered tunnel connection connIndex=3 location=iad02 protocol=quic\n")
app = gui.App()
app.geometry("1600x900+0+0")
for s in app.db.sites():
    if s["kind"] == "static":
        real = [x for x in os.listdir(demo) if x.replace("_", "") == s["folder"].split("\\")[-1]]
        try:
            app.engine.sites.start(dict(s, folder=os.path.join(demo, real[0])))
        except Exception as ex:
            print("site", ex)
app.engine.tunnel.running = lambda: True
out = os.path.join(HERE, "docs")
os.makedirs(out, exist_ok=True)


def settle(secs=1.2):
    end = time.time() + secs
    while time.time() < end:
        app.update()
        time.sleep(0.03)


def grab(name):
    settle(0.8)
    x, y = app.winfo_rootx(), app.winfo_rooty()
    im = ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height()), xdisplay=os.environ.get("DISPLAY"))
    p = os.path.join(out, f"screenshot_{name}.png")
    im.save(p, optimize=True)
    print(p, im.size)


steps = [("dashboard", lambda: app.show("dashboard")),
         ("helper", lambda: app.show("helper")),
         ("setup", lambda: (app.show("setup"), app._setup_check())),
         ("sites", lambda: (app.show("sites"), app.site_tree.selection_set(app.site_tree.get_children()[1]))),
         ("tunnel", lambda: app.show("tunnel")),
         ("dns", lambda: app.show("dns")),
         ("r2", lambda: (app.show("r2"), settle(1), app.r2_buckets.selection_set("site-backups"), settle(1),
                         setattr(app, "_r2_prefix", "backups/Family-Photos/"), app._r2_list())),
         ("security", lambda: app.show("security")),
         ("analytics", lambda: app.show("analytics")),
         ("monitor", lambda: (app.show("monitor"), app.cb_log.set("Site: Blog"), app._log_load())),
         ("scheduler", lambda: app.show("scheduler")),
         ("settings", lambda: app.show("settings"))]
settle(1.5)
for name, fn in steps:
    fn()
    settle(1.6)
    grab(name)
app.db.set("agreement.version", "")
app.show("agreement", gated=True)
grab("agreement")
app.engine.sites.stop_all()
app.destroy()
