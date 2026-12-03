"""The panel's 'doing' layer. The window, the scheduler and the AI helper's approved steps all call these,
so every change goes through the same checks, backups and activity log."""
import json
import os
import threading
import time
from datetime import datetime

from . import GITHUB_REPO, VERSION, cfapi, cloudflared, net, scheduler, sync, webserver
from .cfapi import CF, CFError, R2_FREE
from .db import now_iso
from .monitor import Monitor, human_si
from .paths import sub_dir
from .s3r2 import R2


class Engine:
    def __init__(self, db, notify=None):
        self.db = db
        self.notify = notify or (lambda msg, title="CloudFlare Server Panel": None)
        self.sites = webserver.SiteManager()
        self.tunnel = cloudflared.Runner(on_exit=self._tunnel_exited)
        self.monitor = Monitor()
        self.lock = threading.RLock()
        self._down = {}                     # target -> True while it's known to be down (for down/up alerts)

    # ------------------------------------------------------------ connections
    @property
    def account_id(self):
        return self.db.get("cf.account_id", "")

    @property
    def zone_id(self):
        return self.db.get("cf.zone_id", "")

    @property
    def zone_name(self):
        return self.db.get("cf.zone_name", "")

    def cf(self):
        return CF(self.db.secret("cf_token"), self.account_id)

    def r2(self):
        return R2(self.account_id, self.db.secret("r2_access_key"), self.db.secret("r2_secret_key"),
                  endpoint=self.db.get("r2.endpoint") or None)

    def need_zone(self):
        if not self.zone_id:
            raise CFError("Pick a website (zone) first, in Setup.")
        return self.zone_id

    # ------------------------------------------------------------ DNS (always backed up before a change)
    def dns_backup(self, zone_id=None, why="manual"):
        zone_id = zone_id or self.need_zone()
        recs = self.cf().dns_list(zone_id)
        folder = sub_dir(os.path.join("backups", "dns"))
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = os.path.join(folder, f"dns-{self.zone_name or zone_id}-{stamp}-{why}")
        p, n = base + ".json", 1
        while os.path.exists(p):
            n += 1
            p = f"{base}-{n}.json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"zone_id": zone_id, "zone": self.zone_name, "saved": now_iso(), "records": recs}, f, indent=2)
        self.db.log("dns", "DNS backup saved", f"{len(recs)} records -> {p}")
        return p

    def dns_add(self, rec):
        z = self.need_zone()
        self.dns_backup(z, "before-add")
        r = self.cf().dns_create(z, rec)
        self.db.log("dns", f"Added {rec['type']} {rec['name']}", json.dumps(rec))
        return r

    def dns_update(self, rid, rec):
        z = self.need_zone()
        self.dns_backup(z, "before-edit")
        r = self.cf().dns_update(z, rid, rec)
        self.db.log("dns", f"Edited {rec['type']} {rec['name']}", json.dumps(rec))
        return r

    def dns_delete(self, rid, label=""):
        z = self.need_zone()
        self.dns_backup(z, "before-delete")
        r = self.cf().dns_delete(z, rid)
        self.db.log("dns", f"Deleted DNS record {label}", rid)
        return r

    def dns_find(self, name, rtype=None):
        name = name.strip().lower()
        if self.zone_name and not name.endswith(self.zone_name.lower()):
            name = f"{name}.{self.zone_name}".strip(".") if name not in ("@", "") else self.zone_name
        out = []
        for r in self.cf().dns_list(self.need_zone()):
            if r["name"].lower() == name and (rtype is None or r["type"] == rtype):
                out.append(r)
        return out

    # ------------------------------------------------------------ tunnel
    def tunnel_info(self):
        return {"id": self.db.get("tunnel.id", ""), "name": self.db.get("tunnel.name", ""),
                "routes": self.db.get("tunnel.routes", [])}

    def tunnel_create(self, name):
        cf = self.cf()
        t = cf.tunnel_create(name)
        self.db.set("tunnel.id", t["id"])
        self.db.set("tunnel.name", t.get("name", name))
        self.db.set_secret("tunnel_token", cf.tunnel_token(t["id"]))
        self.db.log("tunnel", f"Created tunnel {name}", t["id"])
        return t

    def tunnel_use(self, t):
        self.db.set("tunnel.id", t["id"])
        self.db.set("tunnel.name", t.get("name", ""))
        self.db.set_secret("tunnel_token", self.cf().tunnel_token(t["id"]))
        try:
            ing = self.cf().tunnel_config(t["id"]).get("ingress") or []
            self.db.set("tunnel.routes", [{"hostname": i["hostname"], "service": i["service"]}
                                          for i in ing if i.get("hostname")])
        except CFError:
            pass
        self.db.log("tunnel", f"Using tunnel {t.get('name')}", t["id"])

    def tunnel_route(self, hostname, service):
        """Maps hostname -> local service in the tunnel config, and points DNS at the tunnel (proxied CNAME)."""
        tid = self.db.get("tunnel.id")
        if not tid:
            raise CFError("Create or pick a tunnel first.")
        hostname = hostname.strip().lower()
        if not service.startswith(("http://", "https://", "tcp://", "ssh://", "rdp://", "http_status:")):
            service = "http://" + service
        routes = [r for r in self.db.get("tunnel.routes", []) if r["hostname"] != hostname]
        routes.append({"hostname": hostname, "service": service})
        cf = self.cf()
        cf.tunnel_set_ingress(tid, [(r["hostname"], r["service"]) for r in routes])
        self.db.set("tunnel.routes", routes)
        target = f"{tid}.cfargotunnel.com"
        existing = self.dns_find(hostname)
        if existing:
            ex = existing[0]
            if not (ex["type"] == "CNAME" and ex["content"] == target):
                self.dns_update(ex["id"], {"type": "CNAME", "name": hostname, "content": target, "proxied": True})
        else:
            self.dns_add({"type": "CNAME", "name": hostname, "content": target, "proxied": True,
                          "comment": "Cloudflare Tunnel (Tony Ford's CloudFlare Server Panel)"})
        self.db.log("tunnel", f"Route {hostname} -> {service}")
        return routes

    def tunnel_unroute(self, hostname):
        tid = self.db.get("tunnel.id")
        routes = [r for r in self.db.get("tunnel.routes", []) if r["hostname"] != hostname]
        self.cf().tunnel_set_ingress(tid, [(r["hostname"], r["service"]) for r in routes])
        self.db.set("tunnel.routes", routes)
        self.db.log("tunnel", f"Removed route {hostname}", "DNS record left in place")
        return routes

    def tunnel_start(self):
        self.tunnel.start(self.db.secret("tunnel_token"))
        self.db.log("tunnel", "Tunnel started (in the app)")

    def tunnel_stop(self):
        self.tunnel.stop()
        self.db.log("tunnel", "Tunnel stopped")

    def _tunnel_exited(self, code):
        self.db.log("tunnel", "Tunnel stopped by itself", f"exit code {code}", ok=False, source="system")
        self.notify("The Cloudflare Tunnel stopped. I'll try to start it again.", "Tunnel down")
        if self.db.get("tunnel.auto_restart", True):
            def again():
                time.sleep(10)
                try:
                    if not self.tunnel.running():
                        self.tunnel.start(self.db.secret("tunnel_token"))
                        self.db.log("tunnel", "Tunnel restarted automatically", source="system")
                except Exception as ex:
                    self.db.log("tunnel", "Tunnel restart failed", str(ex), ok=False, source="system")
            threading.Thread(target=again, daemon=True).start()

    def tunnel_status(self):
        info = self.tunnel_info()
        out = {"configured": bool(info["id"]), "name": info["name"], "running_here": self.tunnel.running(),
               "service": cloudflared.service_state(), "connections": None, "status": None,
               "cloudflared": cloudflared.version()}
        if info["id"]:
            try:
                t = self.cf().tunnel_get(info["id"])
                out["status"] = t.get("status")
                out["connections"] = len(t.get("connections") or [])
            except Exception as ex:
                out["status"] = f"unknown ({str(ex).splitlines()[0][:80]})"
        return out

    # ------------------------------------------------------------ sites
    def site_start(self, site):
        self.sites.start(site)
        self.db.log("sites", f"Started {site['name']}", f"port {site['port']}")

    def site_stop(self, site):
        self.sites.stop(site)
        self.db.log("sites", f"Stopped {site['name']}")

    def site_restart(self, site):
        self.sites.restart(site)
        self.db.log("sites", f"Restarted {site['name']}")

    def autostart_sites(self):
        started = []
        for s in self.db.sites():
            if s["autostart"] and not self.sites.running(s["id"]):
                try:
                    self.sites.start(s)
                    started.append(s["name"])
                except Exception as ex:
                    self.db.log("sites", f"Auto-start failed: {s['name']}", str(ex), ok=False, source="system")
        if started:
            self.db.log("sites", "Auto-started sites", ", ".join(started), source="system")
        return started

    def site_by_name(self, name):
        for s in self.db.sites():
            if s["name"].lower() == str(name).strip().lower():
                return s
        raise ValueError(f"There's no site called {name}.")

    # ------------------------------------------------------------ health
    def _state_change(self, target, up, detail):
        was_down = self._down.get(target, False)
        if not up and not was_down:
            self._down[target] = True
            self.db.add_health(target, "down", detail)
            self.db.log("health", f"{target} is DOWN", detail, ok=False, source="system")
            self.notify(f"{target} is down: {detail}", "Down")
        elif up and was_down:
            self._down[target] = False
            self.db.add_health(target, "up", detail)
            self.db.log("health", f"{target} is back up", detail, source="system")
            self.notify(f"{target} is back up.", "Up again")

    def health_check(self, auto_restart=True):
        lines = []
        for s in self.db.sites():
            r = self.sites.runners.get(s["id"])
            should_run = bool(r and r.started) or bool(s["autostart"])
            if not should_run:
                continue
            if r and r.running():
                up, detail = r.check()
            else:
                up, detail = False, "not running"
            if not up and auto_restart and s["auto_restart"]:
                try:
                    self.sites.restart(s)
                    time.sleep(0.5)
                    up, detail2 = self.sites.runners[s["id"]].check()
                    detail = f"{detail}; restarted -> {detail2}"
                    self.db.log("health", f"Auto-restarted {s['name']}", detail, ok=up, source="system")
                except Exception as ex:
                    detail = f"{detail}; restart failed: {ex}"
            self._state_change(f"Site {s['name']}", up, detail)
            lines.append(f"{'UP  ' if up else 'DOWN'}  {s['name']} (port {s['port']}): {detail}")
        if self.db.get("tunnel.id"):
            if self.tunnel.want or self.tunnel.running():
                up = self.tunnel.running()
                self._state_change("Tunnel (in app)", up, "running" if up else "stopped")
                lines.append(f"{'UP  ' if up else 'DOWN'}  Tunnel process in the app")
            st = cloudflared.service_state()
            if st not in ("not installed", "not on Windows", "unknown"):
                lines.append(f"{'UP  ' if st == 'running' else 'DOWN'}  cloudflared Windows service: {st}")
        m = self.monitor.sample()
        if m.get("ok"):
            lines.append(f"PC    CPU {m['cpu']:.0f}%  RAM {m['ram']:.0f}%  Disk {m['disk']:.0f}%")
            if m["disk"] > 92:
                lines.append("WARN  Disk is almost full.")
        if not lines:
            lines.append("Nothing to check yet: no sites are running and no tunnel is set up.")
        text = "\n".join(lines)
        self.db.log("health", "Health check", text, source="system")
        return text

    def tunnel_cert_check(self):
        """Checks the tunnel's state at Cloudflare and the website's SSL setting and Universal SSL certificate."""
        lines = []
        st = self.tunnel_status()
        if st["configured"]:
            lines.append(f"Tunnel '{st['name']}': {st['status']}, {st['connections'] or 0} connection(s)")
            self._state_change("Tunnel (Cloudflare)", st["status"] == "healthy", str(st["status"]))
        else:
            lines.append("No tunnel set up yet.")
        if self.zone_id:
            try:
                cf = self.cf()
                lines.append(f"SSL/TLS mode: {cf.setting(self.zone_id, 'ssl')}")
                packs = cf.call("GET", f"/zones/{self.zone_id}/ssl/certificate_packs", params={"status": "all"}) or []
                for p in packs:
                    exp = ", ".join(sorted({c.get('expires_on', '')[:10] for c in p.get('certificates') or []}))
                    lines.append(f"Certificate ({p.get('type')}): {p.get('status')}"
                                 + (f", expires {exp}" if exp else ""))
            except Exception as ex:
                lines.append(f"Couldn't read SSL details: {str(ex).splitlines()[0]}")
        text = "\n".join(lines)
        self.db.log("health", "Tunnel & certificate check", text, source="system")
        return text

    # ------------------------------------------------------------ updates (official releases only; nothing installs by itself)
    def check_updates(self):
        out = {"cloudflared_installed": cloudflared.version(), "cloudflared_latest": None, "app": VERSION,
               "app_latest": None, "app_page": f"https://github.com/{GITHUB_REPO}/releases"}
        try:
            out["cloudflared_latest"] = cloudflared.latest_release()["version"]
        except Exception as ex:
            out["cloudflared_error"] = str(ex)[:200]
        try:
            r = net.request("GET", f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                            headers={"Accept": "application/vnd.github+json"}).json()
            out["app_latest"] = (r.get("tag_name") or "").lstrip("v") or None
        except Exception as ex:
            out["app_error"] = str(ex)[:200]
        lines = []
        ci, cl = out["cloudflared_installed"], out["cloudflared_latest"]
        if cl and (not ci or cloudflared.newer(cl, ci)):
            lines.append(f"cloudflared {cl} is available (you have {ci or 'none'}). Update from the Tunnel page.")
        elif ci:
            lines.append(f"cloudflared {ci} is up to date.")
        al = out["app_latest"]
        if al and cloudflared.newer(al, VERSION):
            lines.append(f"A new version of this app ({al}) is on my GitHub: {out['app_page']}")
        elif al:
            lines.append(f"This app ({VERSION}) is up to date.")
        out["summary"] = "\n".join(lines) or "Couldn't check for updates right now."
        self.db.log("updates", "Checked for updates", out["summary"], source="system")
        return out

    def update_cloudflared(self, progress=lambda *_: None):
        restart = self.tunnel.running()
        if restart:
            self.tunnel.stop()
        try:
            r = cloudflared.download(progress)
        finally:
            if restart:
                self.tunnel_start()
        self.db.log("tunnel", f"Installed cloudflared {r['version']}", f"sha256 {r['sha256']}")
        return r

    # ------------------------------------------------------------ R2
    def r2_usage(self):
        try:
            u = self.cf().r2_usage()
            u["source"] = "Cloudflare analytics"
        except Exception as ex:
            u = {"storage_bytes": None, "class_a": None, "class_b": None, "buckets": {}, "error": str(ex)[:200],
                 "source": "unavailable"}
        u["limits"] = dict(R2_FREE)
        return u

    def r2_room_for(self, nbytes):
        """(ok, message). Warns before an upload would push storage past the 10 GB free tier."""
        u = self.r2_usage()
        if u.get("storage_bytes") is None:
            return True, "I couldn't read your R2 usage, so I can't tell how close you are to the free 10 GB."
        after = u["storage_bytes"] + nbytes
        if after > R2_FREE["storage_bytes"]:
            return False, (f"This would bring R2 storage to {human_si(after)}, over the free {human_si(R2_FREE['storage_bytes'])}. "
                           "Cloudflare bills for storage over the free tier.")
        if after > 0.9 * R2_FREE["storage_bytes"]:
            return True, f"Heads up: R2 storage would be {human_si(after)} of the free 10 GB."
        return True, ""

    def run_backup(self, folder, bucket, name, progress=lambda *_: None, source="you"):
        try:
            r = sync.backup_folder(self.r2(), bucket, folder, name, progress)
        except Exception as ex:
            self.db.add_backup(bucket, "", folder, 0, 0, False, str(ex)[:300])
            self.db.log("r2", f"Backup FAILED: {name}", str(ex), ok=False, source=source)
            self.notify(f"Backup of {name} failed: {str(ex)[:120]}", "Backup failed")
            raise
        self.db.add_backup(bucket, r["key"], folder, r["files"], r["bytes"], True)
        self.db.log("r2", f"Backed up {name}", f"{r['files']} files, {human_si(r['bytes'])} -> {bucket}/{r['key']}",
                    source=source)
        return r

    def run_sync(self, folder, bucket, prefix, progress=lambda *_: None, source="you"):
        r2 = self.r2()
        plan = sync.plan_sync(r2, bucket, folder, prefix)
        res = sync.run_sync(r2, plan, progress)
        self.db.log("r2", f"Synced {folder}", f"{res['uploaded']} uploaded, {plan['same']} unchanged, "
                    f"{len(res['errors'])} errors -> {bucket}/{plan['prefix']}", ok=not res["errors"], source=source)
        return res

    # ------------------------------------------------------------ scheduler
    def add_schedule(self, s):
        s = dict(s)
        if s.get("kind") not in scheduler.KINDS:
            raise ValueError("Unknown job type.")
        s.setdefault("enabled", 1)
        s["next_run"] = scheduler.next_run(s)
        sid = self.db.save_schedule(s)
        self.db.log("scheduler", f"Scheduled: {s.get('name')}", scheduler.describe(s))
        return sid

    def run_job(self, s):
        k, p = s["kind"], s.get("params") or {}
        if k == "r2_backup":
            r = self.run_backup(p["folder"], p["bucket"], p.get("name") or s["name"], source="scheduler")
            return f"Saved {r['key']} ({r['files']} files)"
        if k == "r2_sync":
            r = self.run_sync(p["folder"], p["bucket"], p.get("prefix", ""), source="scheduler")
            return f"{r['uploaded']} uploaded, {len(r['errors'])} errors"
        if k == "health_check":
            return self.health_check()
        if k == "tunnel_check":
            return self.tunnel_cert_check()
        if k == "update_check":
            u = self.check_updates()
            if "available" in u["summary"] or "new version" in u["summary"]:
                self.notify(u["summary"][:240], "Update available")
            return u["summary"]
        if k == "dns_backup":
            return self.dns_backup(p.get("zone_id") or None, "scheduled")
        raise ValueError(f"Unknown job type {k}")

    def run_due(self, now=None):
        ran = []
        for s in scheduler.due(self.db.schedules(), now):
            try:
                res, ok = self.run_job(s), True
            except Exception as ex:
                res, ok = f"FAILED: {ex}", False
            self.db.mark_schedule_run(s["id"], res, scheduler.next_run(s))
            self.db.log("scheduler", f"Ran: {s['name']}", res, ok=ok, source="scheduler")
            ran.append((s["name"], ok, res))
        return ran

    # ------------------------------------------------------------ summary for the AI helper (no secrets, ever)
    def summary(self):
        lines = [f"App version {VERSION}. Mode: {self.db.get('mode', 'side')}."]
        lines.append(f"Cloudflare: account {'set' if self.account_id else 'not set'}, website (zone) "
                     f"{self.zone_name or 'not picked'}. Token saved: {'yes' if self.db.secret('cf_token') else 'no'}. "
                     f"R2 keys saved: {'yes' if self.db.secret('r2_access_key') else 'no'}.")
        t = self.tunnel_info()
        lines.append(f"Tunnel: {t['name'] or 'none'}; running in app: {self.tunnel.running()}; "
                     f"cloudflared installed: {cloudflared.installed()}.")
        for r in t["routes"]:
            lines.append(f"  route {r['hostname']} -> {r['service']}")
        for s in self.db.sites():
            lines.append(f"Site '{s['name']}' ({s['kind']}) port {s['port']}, folder {s['folder'] or '-'}, "
                         f"running: {self.sites.running(s['id'])}, auto-start: {bool(s['autostart'])}, "
                         f"hostname: {s['hostname'] or '-'}")
        for s in self.db.schedules():
            lines.append(f"Job '{s['name']}' ({s['kind']}) {scheduler.describe(s)}, "
                         f"{'on' if s['enabled'] else 'paused'}, last: {s['last_result'][:60] if s['last_result'] else 'never'}")
        bk = self.db.get("r2.default_bucket")
        if bk:
            lines.append(f"Default R2 bucket: {bk}")
        return "\n".join(lines)
