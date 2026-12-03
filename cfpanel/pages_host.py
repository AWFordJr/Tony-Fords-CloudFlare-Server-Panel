"""Pages for this PC: Local Sites (+ SQLite tool), Tunnel, Monitor & Logs, Scheduler, Activity Log."""
import csv
import os
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, cloudflared, scheduler, sitedb, webserver
from .monitor import human_bytes, human_si
from .paths import file_in_data, sub_dir
from .ui_base import ACCENT, ACCENT_LIGHT, BAD, BG, BLUE, FG, GOOD, MUTED, PANEL, PANEL2, WARN


class HostPagesMixin:
    # ================================================================ local sites
    def _build_sites_page(self):
        c, tools = self.page("sites", "Local Sites", "Websites and apps served from this PC on 127.0.0.1 only. "
                             "The tunnel carries them to the internet.")
        self.btn(tools, "SQLite tool", self._sqlite_tool, side="right")
        bar = tk.Frame(c, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.btn(bar, "Add site", lambda: self._site_dialog(None), "Accent.TButton")
        self.btn(bar, "Edit", lambda: self._site_dialog(self._site_sel()))
        self.btn(bar, "Start", lambda: self._site_do("start"))
        self.btn(bar, "Stop", lambda: self._site_do("stop"))
        self.btn(bar, "Restart", lambda: self._site_do("restart"))
        self.btn(bar, "Open in browser", self._site_open)
        self.btn(bar, "Put it online (tunnel)", self._site_publish)
        self.btn(bar, "Back up to R2", self._site_backup)
        self.btn(bar, "View log", self._site_log)
        self.btn(bar, "Remove", self._site_remove, "Danger.TButton")
        box, self.site_tree = self._tree(c, [("name", "Name", 200), ("kind", "Type", 80), ("port", "Port", 70),
                                             ("status", "Status", 110), ("auto", "Auto-start", 90),
                                             ("host", "Online at", 260), ("folder", "Folder / command", 520)], height=14)
        box.pack(fill="both", expand=True)
        self.site_tree.bind("<Double-1>", lambda e: self._site_dialog(self._site_sel()))
        self.site_php = tk.Label(c, text="", font=self.F(10), fg=MUTED, bg=BG, anchor="w")
        self.site_php.pack(fill="x", pady=(6, 0))

    def _refresh_sites(self):
        self.site_tree.delete(*self.site_tree.get_children())
        for s in self.db.sites():
            up = self.engine.sites.running(s["id"])
            what = s["command"] if s["kind"] == "python" else s["folder"]
            if s["kind"] == "python" and s["folder"]:
                what = f"{s['command']}   (in {s['folder']})"
            self.site_tree.insert("", "end", iid=str(s["id"]), values=(
                s["name"], s["kind"], s["port"], "● running" if up else "○ stopped", "Yes" if s["autostart"] else "No",
                f"https://{s['hostname']}" if s["hostname"] else "-", what))
        php = webserver.find_php_cgi()
        self.site_php.config(text=f"PHP: found {php}" if php else "PHP: not found on this PC (only needed for PHP "
                                                                  "sites; get it from windows.php.net).")

    def _site_sel(self, quiet=False):
        sel = self.site_tree.selection()
        if not sel:
            if not quiet:
                messagebox.showinfo(APP_NAME, "Pick a site first.")
            return None
        return self.db.site(int(sel[0]))

    def _site_dialog(self, site):
        if site is None and self.site_tree.selection() and False:
            return
        w = self._dialog("Edit site" if site else "Add a site", 860, 560)
        s = dict(site or {})
        taken = {int(x["port"] or 0) for x in self.db.sites() if x["id"] != s.get("id")}
        v = {"name": tk.StringVar(value=s.get("name", "My website")),
             "kind": tk.StringVar(value=s.get("kind", "static")),
             "folder": tk.StringVar(value=s.get("folder", "")),
             "port": tk.StringVar(value=str(s.get("port") or webserver.suggest_port(taken))),
             "command": tk.StringVar(value=s.get("command", "")),
             "health_path": tk.StringVar(value=s.get("health_path", "/") or "/")}
        auto = tk.BooleanVar(value=bool(s.get("autostart", 1)))
        rest = tk.BooleanVar(value=bool(s.get("auto_restart", 1)))
        tk.Frame(w, bg=PANEL, height=self.S(10)).pack()
        self.entry_row(w, "Name", v["name"])
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Type", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        for k, label in (("static", "Static files"), ("php", "PHP (php-cgi)"), ("python", "Python / any app command")):
            ttk.Radiobutton(row, text=label, value=k, variable=v["kind"]).pack(side="left", padx=6)
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Folder", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        ttk.Entry(row, textvariable=v["folder"]).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", style="Small.TButton",
                   command=lambda: v["folder"].set(filedialog.askdirectory(parent=w) or v["folder"].get())).pack(
            side="left", padx=4)
        self.entry_row(w, "Port", v["port"], width=8, hint="127.0.0.1 only")
        self.entry_row(w, "App command", v["command"], hint="Python type only, e.g. python app.py  ({port} = the port)")
        self.entry_row(w, "Health check path", v["health_path"], width=20)
        ttk.Checkbutton(w, text="Start this site when the panel starts", variable=auto).pack(anchor="w",
                                                                                           padx=self.S(14), pady=2)
        ttk.Checkbutton(w, text="Restart it automatically if it crashes or stops answering", variable=rest).pack(
            anchor="w", padx=self.S(14), pady=2)
        self._note(w, "Static and PHP sites never list folders and never serve hidden files (.env, .git), databases "
                      "or PHP source. Python apps should listen on 127.0.0.1 and the PORT they're given.",
                   width=780).pack(anchor="w", padx=self.S(14), pady=6)

        def save():
            try:
                port = int(v["port"].get())
                assert 1024 <= port <= 65535
            except (ValueError, AssertionError):
                messagebox.showinfo(APP_NAME, "Pick a port between 1024 and 65535.", parent=w)
                return
            if self.db.port_in_use_by_site(port, s.get("id")):
                messagebox.showinfo(APP_NAME, f"Another site already uses port {port}.", parent=w)
                return
            kind = v["kind"].get()
            if kind in ("static", "php") and not os.path.isdir(v["folder"].get()):
                messagebox.showinfo(APP_NAME, "Pick the folder with your site's files.", parent=w)
                return
            if kind == "python" and not v["command"].get().strip():
                messagebox.showinfo(APP_NAME, "Type the command that starts your app.", parent=w)
                return
            s.update({k: x.get().strip() for k, x in v.items()})
            s.update(port=port, autostart=1 if auto.get() else 0, auto_restart=1 if rest.get() else 0)
            s.setdefault("hostname", "")
            was_running = s.get("id") and self.engine.sites.running(s["id"])
            sid = self.db.save_site(s)
            self.db.log("sites", f"{'Edited' if site else 'Added'} site {s['name']}", f"{kind}, port {port}")
            w.destroy()
            if was_running and self.confirm("Restart the site now so the changes take effect?"):
                self._site_do("restart", self.db.site(sid))
            self._refresh_sites()
        self._dialog_buttons(w, save)

    def _site_do(self, verb, site=None):
        site = site or self._site_sel()
        if not site:
            return
        self._bg(lambda: getattr(self.engine, f"site_{verb}")(site), lambda x: self._refresh_sites(),
                 f"{verb.title()} {site['name']}")

    def _site_open(self):
        s = self._site_sel()
        if s:
            self._web(f"http://127.0.0.1:{s['port']}/")

    def _site_publish(self):
        s = self._site_sel()
        if not s:
            return
        if not self.db.get("tunnel.id"):
            messagebox.showinfo(APP_NAME, "Create a tunnel first (Tunnel page).")
            self.show("tunnel")
            return
        zone = self.engine.zone_name
        w = self._dialog("Put it online", 720, 280)
        v = tk.StringVar(value=s["hostname"] or (f"{s['name'].lower().replace(' ', '-')}.{zone}" if zone else ""))
        tk.Frame(w, bg=PANEL, height=self.S(12)).pack()
        self.entry_row(w, "Hostname", v, hint=f"must end with {zone}")
        self._note(w, f"I'll route this hostname through your tunnel to http://localhost:{s['port']} and add a proxied "
                      "DNS record for it (after saving a DNS backup).", width=640).pack(anchor="w", padx=self.S(14))

        def go():
            host = v.get().strip().lower()
            if zone and not (host == zone or host.endswith("." + zone)):
                messagebox.showinfo(APP_NAME, f"The hostname must be {zone} or end with .{zone}", parent=w)
                return
            if not self.confirm(f"Route https://{host} to {s['name']} (port {s['port']})?\n\nThis changes your tunnel "
                                "config and DNS."):
                return
            w.destroy()

            def work():
                self.engine.tunnel_route(host, f"http://localhost:{s['port']}")
                s2 = dict(s, hostname=host)
                self.db.save_site(s2)
            self._bg(work, lambda x: (self._refresh_sites(), self.status(f"https://{host} is routed. Start the tunnel "
                                                                         "if it isn't running.", GOOD)),
                     "Routing the hostname")
        self._dialog_buttons(w, go, "Route it")

    def _site_backup(self):
        s = self._site_sel()
        if not s:
            return
        if not s["folder"]:
            messagebox.showinfo(APP_NAME, "This site has no folder to back up.")
            return
        self.r2_backup_dialog(s["folder"], s["name"])

    def _site_log(self):
        s = self._site_sel()
        if s:
            self.show("monitor")
            self._log_pick(f"Site: {s['name']}")

    def _site_remove(self):
        s = self._site_sel()
        if not s:
            return
        if not self.confirm(f"Remove '{s['name']}' from the panel?\n\nIt will be stopped. Your files are NOT deleted, "
                            "and the tunnel route and DNS record stay until you remove them.", danger=True):
            return
        self.engine.sites.forget(s["id"])
        self.db.delete_site(s["id"])
        self.db.log("sites", f"Removed site {s['name']}")
        self._refresh_sites()

    # ---------------------------------------------------------------- SQLite tool
    def _sqlite_tool(self):
        w = self._dialog("SQLite tool for your sites' databases", 1240, 760)
        top = tk.Frame(w, bg=PANEL)
        top.pack(fill="x", padx=self.S(12), pady=8)
        v_path = tk.StringVar()
        tk.Label(top, text="Database:", font=self.F(10), fg=MUTED, bg=PANEL).pack(side="left")
        ttk.Entry(top, textvariable=v_path, width=70).pack(side="left", padx=4, fill="x", expand=True)
        tables = ttk.Combobox(top, state="readonly", width=24)

        def load_tables():
            try:
                tables["values"] = sitedb.tables(v_path.get())
                if tables["values"]:
                    tables.current(0)
            except Exception as ex:
                messagebox.showinfo(APP_NAME, f"I couldn't open it:\n{ex}", parent=w)

        def pick():
            p = filedialog.askopenfilename(parent=w, filetypes=[("SQLite database", "*.db *.sqlite *.sqlite3"),
                                                                ("All files", "*.*")])
            if p:
                v_path.set(p)
                load_tables()

        def new():
            p = filedialog.asksaveasfilename(parent=w, defaultextension=".db", filetypes=[("SQLite database", "*.db")])
            if p:
                try:
                    sitedb.create(p)
                    v_path.set(p)
                    load_tables()
                except Exception as ex:
                    messagebox.showinfo(APP_NAME, str(ex), parent=w)
        ttk.Button(top, text="Open...", style="Small.TButton", command=pick).pack(side="left", padx=2)
        ttk.Button(top, text="New...", style="Small.TButton", command=new).pack(side="left", padx=2)
        tables.pack(side="left", padx=6)
        ttk.Button(top, text="Show table", style="Small.TButton", command=lambda: (
            sqlt.delete("1.0", "end"), sqlt.insert("1.0", f'SELECT * FROM "{tables.get()}" LIMIT 200;'), run())).pack(
            side="left")
        mid = tk.Frame(w, bg=PANEL)
        mid.pack(fill="x", padx=self.S(12))
        box, sqlt = self._text(mid, height=5)
        sqlt.configure(font=self.FM(11))
        box.pack(fill="x")
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(12), pady=4)
        allow = tk.BooleanVar(value=False)
        info = tk.Label(row, text="Read-only unless you tick 'allow changes'. Changes back up the file first.",
                        font=self.F(9), fg=MUTED, bg=PANEL)

        def run():
            sql, path = sqlt.get("1.0", "end").strip(), v_path.get()
            if not sql or not path:
                return
            try:
                if sitedb.is_read_only_sql(sql):
                    cols, rows = sitedb.query(path, sql)
                    out.delete(*out.get_children())
                    out["columns"] = [str(i) for i in range(len(cols))]
                    for i, cn in enumerate(cols):
                        out.heading(str(i), text=cn)
                        out.column(str(i), width=self.S(140))
                    for r in rows:
                        out.insert("", "end", values=[("" if x is None else str(x)[:200]) for x in r])
                    info.config(text=f"{len(rows)} row(s).", fg=GOOD)
                else:
                    if not allow.get():
                        info.config(text="That changes the database. Tick 'allow changes' first.", fg=WARN)
                        return
                    if not self.confirm(f"Run this change on {os.path.basename(path)}?\n\n{sql[:600]}\n\nI'll back up "
                                        "the file first.", danger=True):
                        return
                    n, bk = sitedb.execute(path, sql)
                    self.db.log("sites", f"SQLite change on {os.path.basename(path)}", f"{sql[:300]}\nbackup: {bk}")
                    info.config(text=f"Done. {n} change(s). Backup: {bk}", fg=GOOD)
                    load_tables()
            except Exception as ex:
                info.config(text=str(ex)[:200], fg=BAD)
        ttk.Button(row, text="Run", style="Accent.TButton", command=run).pack(side="left")
        ttk.Checkbutton(row, text="allow changes", variable=allow).pack(side="left", padx=10)
        info.pack(side="left", padx=8)
        box = tk.Frame(w, bg=PANEL)
        box.pack(fill="both", expand=True, padx=self.S(12), pady=(4, 12))
        sb = ttk.Scrollbar(box)
        sb.pack(side="right", fill="y")
        sbx = ttk.Scrollbar(box, orient="horizontal")
        sbx.pack(side="bottom", fill="x")
        out = ttk.Treeview(box, show="headings", yscrollcommand=sb.set, xscrollcommand=sbx.set)
        out.pack(fill="both", expand=True)
        sb.config(command=out.yview)
        sbx.config(command=out.xview)

    # ================================================================ tunnel
    def _build_tunnel_page(self):
        c, tools = self.page("tunnel", "Cloudflare Tunnel", "Your PC makes an outgoing connection to Cloudflare. "
                             "No router ports are opened and your home IP stays hidden.")
        self.btn(tools, "Refresh", self._refresh_tunnel, side="right")
        cols = tk.Frame(c, bg=BG)
        cols.pack(fill="both", expand=True)
        left, right = tk.Frame(cols, bg=BG), tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        cd = self.card(left, "1. cloudflared (Cloudflare's official tunnel program)", fill="x", pady=4)
        self.tn_cfd = tk.Label(cd, text="", font=self.F(11), fg=FG, bg=PANEL, justify="left")
        self.tn_cfd.pack(anchor="w", padx=self.S(14))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=(4, 10))
        self.btn(row, "Download / update (verified)", self._tn_download, "Accent.TButton")
        self.btn(row, "Check for updates", self._tn_check_update)
        self._note(cd, "Downloaded only from github.com/cloudflare/cloudflared. I check its SHA-256 and that it's "
                       "signed by Cloudflare before using it.", width=640).pack(anchor="w", padx=self.S(14), pady=(0, 10))

        cd = self.card(left, "2. Your tunnel", fill="x", pady=4)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        self.cb_tunnels = ttk.Combobox(row, state="readonly", width=40)
        self.cb_tunnels.pack(side="left")
        self.btn(row, "Use this tunnel", self._tn_use)
        self.btn(row, "Delete tunnel", self._tn_delete, "Danger.TButton")
        self.v_tn_name = tk.StringVar(value="home-server")
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="New tunnel name:", font=self.F(10), fg=MUTED, bg=PANEL).pack(side="left")
        ttk.Entry(row, textvariable=self.v_tn_name, width=24).pack(side="left", padx=6)
        self.btn(row, "Create tunnel", self._tn_create, "Accent.TButton")
        self.tn_status = tk.Label(cd, text="", font=self.F(11), fg=FG, bg=PANEL, justify="left")
        self.tn_status.pack(anchor="w", padx=self.S(14), pady=(4, 10))

        cd = self.card(left, "3. Run it", fill="x", pady=4)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=4)
        self.btn(row, "Start in the app (tray)", lambda: self._bg(self.engine.tunnel_start,
                                                                   lambda x: self._refresh_tunnel(), "Starting the tunnel"),
                 "Accent.TButton")
        self.btn(row, "Stop", lambda: self._bg(self.engine.tunnel_stop, lambda x: self._refresh_tunnel(),
                                               "Stopping the tunnel"))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=4)
        self.btn(row, "Install as a Windows service", self._tn_service_install)
        self.btn(row, "Remove the service", self._tn_service_remove, "Danger.TButton")
        self._note(cd, "In the app: runs while the panel runs (in the tray). As a service: runs all the time, even "
                       "before anyone signs in (best for a dedicated server). Windows will ask for admin rights. Use "
                       "one or the other, not both.", width=640).pack(anchor="w", padx=self.S(14), pady=(0, 10))

        cd = self.card(right, "4. Hostnames → local services", fill="both", expand=True, pady=4)
        box, self.tn_routes = self._tree(cd, [("host", "Hostname", 280), ("svc", "Goes to", 260)], height=6)
        box.pack(fill="both", expand=True, padx=self.S(10))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=4)
        self.v_rt_host, self.v_rt_svc = tk.StringVar(), tk.StringVar()
        ttk.Entry(row, textvariable=self.v_rt_host, width=26).pack(side="left")
        tk.Label(row, text="→", fg=MUTED, bg=PANEL).pack(side="left", padx=4)
        self.cb_rt_svc = ttk.Combobox(row, textvariable=self.v_rt_svc, width=26)
        self.cb_rt_svc.pack(side="left")
        self.btn(row, "Add route", self._tn_add_route, "Accent.TButton")
        self.btn(row, "Remove", self._tn_remove_route, "Danger.TButton")
        cd = self.card(right, "cloudflared log", fill="both", expand=True, pady=4)
        box, self.tn_log = self._text(cd, height=10)
        self.tn_log.configure(font=self.FM(9))
        box.pack(fill="both", expand=True, padx=self.S(10))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=(4, 10))
        self.btn(row, "Reload", self._tn_log_load)
        self.btn(row, "Ask the helper about these lines", lambda: self._ask_about_text(
            self.tn_log, "Read these cloudflared log lines. What's wrong, if anything, and how do I fix it?"))
        self._tunnels = []

    def _refresh_tunnel(self):
        v = cloudflared.version()
        self.tn_cfd.config(text=f"Installed: {v}" if v else ("Installed" if cloudflared.installed() else
                                                             "Not downloaded yet."))
        t = self.engine.tunnel_info()
        self.tn_routes.delete(*self.tn_routes.get_children())
        for r in t["routes"]:
            self.tn_routes.insert("", "end", iid=r["hostname"], values=(r["hostname"], r["service"]))
        self.cb_rt_svc["values"] = [f"http://localhost:{s['port']}" for s in self.db.sites()]
        self._tn_log_load()
        self.tn_status.config(text=f"Using: {t['name'] or 'none yet'}   ·   in app: "
                                   f"{'running' if self.engine.tunnel.running() else 'stopped'}")
        if not self.engine.account_id or not self.db.secret("cf_token"):
            return

        def work():
            return self.engine.cf().tunnels(), self.engine.tunnel_status()

        def done(r):
            tunnels, st = r
            self._tunnels = tunnels
            self.cb_tunnels["values"] = [f"{x['name']}  ({x.get('status', '')})" for x in tunnels]
            for i, x in enumerate(tunnels):
                if x["id"] == t["id"]:
                    self.cb_tunnels.current(i)
            self.tn_status.config(text=f"Using: {st['name'] or 'none yet'}   ·   Cloudflare says: {st['status'] or '-'}, "
                                       f"{st['connections'] or 0} connection(s)\nIn the app: "
                                       f"{'running' if st['running_here'] else 'stopped'}   ·   Windows service: "
                                       f"{st['service']}")
        self._bg(work, done, "Reading tunnels", quiet=True, key="tunnels")

    def _tn_log_load(self):
        self.tn_log.delete("1.0", "end")
        self.tn_log.insert("1.0", cloudflared.tail(cloudflared.log_path(), 300) or "(no log yet)")
        self.tn_log.see("end")

    def _tn_download(self):
        def work(progress):
            rel = cloudflared.latest_release()
            return rel

        def got(rel):
            cur = cloudflared.version()
            if cur and not cloudflared.newer(rel["version"], cur):
                messagebox.showinfo(APP_NAME, f"You already have the newest cloudflared ({cur}).")
                return
            if not self.confirm(f"Download cloudflared {rel['version']} from Cloudflare's official GitHub?\n\n"
                                f"{rel['url']}\n\nI'll verify its checksum and signature before using it. Your old copy "
                                "is kept."):
                return
            self._bg(lambda p: self.engine.update_cloudflared(p), lambda r: (
                self._refresh_tunnel(), messagebox.showinfo(APP_NAME, f"cloudflared {r['version']} is installed and "
                                                                      "verified.")), "Downloading cloudflared",
                key="cfd")
        self._bg(work, got, "Checking cloudflared releases")

    def _tn_check_update(self):
        self._bg(lambda: self.engine.check_updates(), lambda u: self._show_text("Updates", u["summary"]),
                 "Checking for updates")

    def _tn_create(self):
        name = self.v_tn_name.get().strip()
        if not name:
            return
        if not self.confirm(f"Create a new tunnel called '{name}' in your Cloudflare account?\n\nTunnels are free."):
            return
        self._bg(lambda: self.engine.tunnel_create(name), lambda t: self._refresh_tunnel(), "Creating the tunnel")

    def _tn_use(self):
        i = self.cb_tunnels.current()
        if i < 0:
            return
        t = self._tunnels[i]
        self._bg(lambda: self.engine.tunnel_use(t), lambda x: self._refresh_tunnel(), "Switching tunnel")

    def _tn_delete(self):
        i = self.cb_tunnels.current()
        if i < 0:
            return
        t = self._tunnels[i]
        if not self.confirm(f"DELETE the tunnel '{t['name']}' at Cloudflare?\n\nEvery hostname that uses it will stop "
                            "working. DNS records pointing at it are left in place (remove them on the DNS page).",
                            danger=True):
            return

        def work():
            if t["id"] == self.db.get("tunnel.id"):
                self.engine.tunnel_stop()
            self.engine.cf().tunnel_delete(t["id"])
            if t["id"] == self.db.get("tunnel.id"):
                self.db.set("tunnel.id", "")
                self.db.set("tunnel.name", "")
                self.db.set("tunnel.routes", [])
                self.db.set_secret("tunnel_token", "")
            self.db.log("tunnel", f"Deleted tunnel {t['name']}", t["id"])
        self._bg(work, lambda x: self._refresh_tunnel(), "Deleting the tunnel")

    def _tn_add_route(self):
        host, svc = self.v_rt_host.get().strip().lower(), self.v_rt_svc.get().strip()
        if not host or not svc:
            messagebox.showinfo(APP_NAME, "Type a hostname (like www.example.com) and a local service "
                                          "(like http://localhost:8080).")
            return
        if not self.confirm(f"Route https://{host} → {svc}?\n\nThis updates the tunnel and adds or updates a proxied "
                            "DNS record (I back up DNS first)."):
            return
        self._bg(lambda: self.engine.tunnel_route(host, svc), lambda x: self._refresh_tunnel(), "Adding the route")

    def _tn_remove_route(self):
        sel = self.tn_routes.selection()
        if not sel:
            return
        if not self.confirm(f"Stop sending {sel[0]} through the tunnel?\n\nThe DNS record is left in place.", danger=True):
            return
        self._bg(lambda: self.engine.tunnel_unroute(sel[0]), lambda x: self._refresh_tunnel(), "Removing the route")

    def _tn_service_install(self):
        tok = self.db.secret("tunnel_token")
        if not tok or not cloudflared.installed():
            messagebox.showinfo(APP_NAME, "Download cloudflared and create/pick a tunnel first.")
            return
        if self.engine.tunnel.running() and self.confirm("The tunnel is running in the app. Stop it so the service can "
                                                         "take over?"):
            self.engine.tunnel_stop()
        if not self.confirm("Install the tunnel as a Windows service?\n\nWindows will ask for admin rights. The service "
                            "starts with Windows and runs even when nobody is signed in."):
            return
        try:
            cloudflared.service_install(tok)
            self.db.log("tunnel", "Asked Windows to install the cloudflared service")
            self.status("Windows is installing the service. Refresh in a few seconds.", GOOD)
        except Exception as ex:
            messagebox.showinfo(APP_NAME, str(ex))

    def _tn_service_remove(self):
        if not self.confirm("Remove the cloudflared Windows service?\n\nYour sites go offline until you start the "
                            "tunnel in the app again.", danger=True):
            return
        try:
            cloudflared.service_uninstall()
            self.db.log("tunnel", "Asked Windows to remove the cloudflared service")
        except Exception as ex:
            messagebox.showinfo(APP_NAME, str(ex))

    def _ask_about_text(self, text_widget, prompt):
        try:
            picked = text_widget.get("sel.first", "sel.last")
        except tk.TclError:
            picked = "\n".join(text_widget.get("1.0", "end").strip().splitlines()[-60:])
        self.go_helper(prompt, picked, send=False)

    # ================================================================ monitor & logs
    def _build_monitor_page(self):
        c, tools = self.page("monitor", "Monitor & Logs", "This PC's health, uptime events and logs. All local.")
        self.btn(tools, "Run a health check", self._dash_health, "Accent.TButton", side="right")
        top = tk.Frame(c, bg=BG)
        top.pack(fill="both", expand=True)
        top.columnconfigure(0, weight=1)
        top.columnconfigure(1, weight=1)
        cd = self.card(top, "Right now")
        cd.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self.mon_cpu = self.meter(cd, "CPU")
        self.mon_ram = self.meter(cd, "Memory")
        self.mon_disk = self.meter(cd, "Disk (system drive)")
        self.mon_info = tk.Label(cd, text="", font=self.F(10), fg=MUTED, bg=PANEL, justify="left")
        self.mon_info.pack(anchor="w", padx=self.S(14), pady=(2, 8))
        cd = self.card(top, "Last hour: CPU (orange) and memory (blue) %")
        cd.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        self.mon_cv = tk.Canvas(cd, bg=PANEL, highlightthickness=0, height=self.S(170))
        self.mon_cv.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        cd = self.card(top, "Up / down events")
        cd.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)
        box, self.mon_events = self._tree(cd, [("at", "When", 150), ("target", "What", 200), ("st", "Status", 70),
                                               ("detail", "Detail", 300)], height=7)
        box.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        cd = self.card(top, "Logs")
        cd.grid(row=1, column=1, sticky="nsew", padx=4, pady=4)
        top.rowconfigure(1, weight=1)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=8)
        self.cb_log = ttk.Combobox(row, state="readonly", width=30)
        self.cb_log.pack(side="left")
        self.cb_log.bind("<<ComboboxSelected>>", lambda e: self._log_load())
        self.v_log_q = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.v_log_q, width=18)
        e.pack(side="left", padx=6)
        e.bind("<Return>", lambda ev: self._log_load())
        self.btn(row, "Filter", self._log_load)
        self.btn(row, "Ask the helper", lambda: self._ask_about_text(
            self.log_text, "Read these log lines from my server panel. What's going wrong and how do I fix it?"))
        box, self.log_text = self._text(cd, height=12)
        self.log_text.configure(font=self.FM(9), wrap="none")
        box.pack(fill="both", expand=True, padx=8, pady=(4, 8))

    def _log_sources(self):
        src = {"Panel (app.log)": file_in_data("app.log"), "cloudflared": cloudflared.log_path()}
        for s in self.db.sites():
            src[f"Site: {s['name']}"] = webserver.site_log(s["id"])
        return src

    def _log_pick(self, name):
        self._refresh_monitor()
        if name in self.cb_log["values"]:
            self.cb_log.set(name)
            self._log_load()

    def _log_load(self):
        p = self._log_sources().get(self.cb_log.get())
        txt = cloudflared.tail(p, 800) if p else ""
        q = self.v_log_q.get().strip().lower()
        if q:
            txt = "\n".join(l for l in txt.splitlines() if q in l.lower())
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", txt or "(empty)")
        self.log_text.see("end")

    def _refresh_monitor(self):
        names = list(self._log_sources())
        self.cb_log["values"] = names
        if not self.cb_log.get():
            self.cb_log.set(names[0])
        self._log_load()
        self.mon_events.delete(*self.mon_events.get_children())
        for h in self.db.health(100):
            self.mon_events.insert("", "end", values=(h["at"], h["target"], h["status"].upper(), h["detail"]))
        self._monitor_live(getattr(self, "_last_sample", None) or self.engine.monitor.sample())

    def _monitor_live(self, m):
        if not m or not m.get("ok"):
            self.mon_info.config(text="psutil isn't available, so I can't read this PC's numbers.")
            return
        self.mon_cpu(m["cpu"], f"{m['cpu']:.0f}%")
        self.mon_ram(m["ram"], f"{m['ram']:.0f}%  ({human_bytes(m['ram_used'])} of {human_bytes(m['ram_total'])})")
        self.mon_disk(m["disk"], f"{m['disk']:.0f}%  ({human_bytes(m['disk_free'])} free)")
        up = time.time() - m["boot"]
        self.mon_info.config(text=f"Network: ↑ {human_bytes(m['sent_rate'])}/s  ↓ {human_bytes(m['recv_rate'])}/s\n"
                                  f"PC up for {int(up // 86400)} d {int(up % 86400 // 3600)} h")
        rows = self.db.metrics(3600)
        self.chart(self.mon_cv, [[r["cpu"] for r in rows], [r["ram"] for r in rows]],
                   [datetime.fromtimestamp(r["at"]).strftime("%H:%M") for r in rows], fmt=lambda v: f"{v:.0f}%")

    # ================================================================ scheduler
    def _build_scheduler_page(self):
        c, tools = self.page("scheduler", "Scheduler", "Backups and checks that run by themselves while the panel runs.")
        self.btn(tools, "Ask the helper for a backup plan", lambda: self.go_helper(
            "Suggest a sensible free-tier backup and health-check schedule for my sites, and set it up as steps I "
            "can approve.", "", send=False), side="right")
        bar = tk.Frame(c, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.btn(bar, "Add job", lambda: self._job_dialog(None), "Accent.TButton")
        self.btn(bar, "Edit", lambda: self._job_dialog(self._job_sel()))
        self.btn(bar, "Pause / resume", self._job_toggle)
        self.btn(bar, "Run now", self._job_run)
        self.btn(bar, "Delete job", self._job_delete, "Danger.TButton")
        box, self.job_tree = self._tree(c, [("name", "Job", 260), ("kind", "Does", 330), ("when", "When", 170),
                                            ("next", "Next run", 160), ("on", "On", 60), ("last", "Last result", 420)],
                                        height=9)
        box.pack(fill="both", expand=True)
        self.job_tree.bind("<Double-1>", lambda e: self._job_dialog(self._job_sel()))
        cd = self.card(c, "Backup history (never overwritten)", fill="both", expand=True, pady=(8, 0))
        box, self.bk_tree = self._tree(cd, [("at", "When", 160), ("ok", "OK", 50), ("where", "Saved to", 520),
                                            ("files", "Files", 80), ("size", "Size", 100), ("from", "From", 400)],
                                       height=7)
        box.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _refresh_scheduler(self):
        self.job_tree.delete(*self.job_tree.get_children())
        for s in self.db.schedules():
            self.job_tree.insert("", "end", iid=str(s["id"]), values=(
                s["name"], scheduler.KINDS.get(s["kind"], s["kind"]), scheduler.describe(s),
                s["next_run"] or "-", "Yes" if s["enabled"] else "Paused", (s["last_result"] or "").replace("\n", " ")))
        self.bk_tree.delete(*self.bk_tree.get_children())
        for b in self.db.backups(200):
            self.bk_tree.insert("", "end", values=(b["at"], "✓" if b["ok"] else "✗",
                                                   f"{b['bucket']}/{b['prefix']}" if b["ok"] else b["note"],
                                                   b["files"], human_si(b["bytes"]), b["source"]))

    def _job_sel(self):
        sel = self.job_tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Pick a job first.")
            return None
        return next((s for s in self.db.schedules() if s["id"] == int(sel[0])), None)

    def _job_dialog(self, job, preset=None):
        if job is None and preset is None and self.job_tree.selection() and False:
            return
        j = dict(job or preset or {})
        w = self._dialog("Edit job" if job else "Add a scheduled job", 820, 560)
        kinds = list(scheduler.KINDS)
        v = {"name": tk.StringVar(value=j.get("name", "Nightly site backup")),
             "every": tk.StringVar(value=j.get("every", "daily")),
             "at_time": tk.StringVar(value=j.get("at_time", "03:00")),
             "hours": tk.StringVar(value=str(j.get("hours", 6))),
             "weekday": tk.StringVar(value=scheduler.WEEKDAYS[int(j.get("weekday", 6) or 0) % 7])}
        p = j.get("params") or {}
        pv = {k: tk.StringVar(value=str(p.get(k, ""))) for k in ("folder", "bucket", "name", "prefix")}
        if not pv["bucket"].get():
            pv["bucket"].set(self.db.get("r2.default_bucket", ""))
        tk.Frame(w, bg=PANEL, height=self.S(10)).pack()
        self.entry_row(w, "Job name", v["name"])
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="It does", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        cb = ttk.Combobox(row, state="readonly", width=60, values=[scheduler.KINDS[k] for k in kinds])
        cb.pack(side="left")
        cb.current(kinds.index(j.get("kind", "r2_backup")))
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Repeat", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        ttk.Combobox(row, state="readonly", width=10, values=scheduler.EVERY, textvariable=v["every"]).pack(side="left")
        tk.Label(row, text="at", fg=MUTED, bg=PANEL).pack(side="left", padx=4)
        ttk.Entry(row, textvariable=v["at_time"], width=7).pack(side="left")
        tk.Label(row, text="weekly on", fg=MUTED, bg=PANEL).pack(side="left", padx=4)
        ttk.Combobox(row, state="readonly", width=11, values=scheduler.WEEKDAYS, textvariable=v["weekday"]).pack(
            side="left")
        tk.Label(row, text="hourly: every", fg=MUTED, bg=PANEL).pack(side="left", padx=4)
        ttk.Spinbox(row, from_=1, to=24, width=4, textvariable=v["hours"]).pack(side="left")
        tk.Label(row, text="h", fg=MUTED, bg=PANEL).pack(side="left")
        tk.Label(w, text="For backups and sync:", font=self.F(10, True), fg=ACCENT_LIGHT, bg=PANEL).pack(
            anchor="w", padx=self.S(14), pady=(10, 0))
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Folder", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        ttk.Entry(row, textvariable=pv["folder"]).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", style="Small.TButton",
                   command=lambda: pv["folder"].set(filedialog.askdirectory(parent=w) or pv["folder"].get())).pack(
            side="left", padx=4)
        self.entry_row(w, "R2 bucket", pv["bucket"])
        self.entry_row(w, "Backup name", pv["name"], hint="used in the key: backups/<name>/<date>.zip")
        self.entry_row(w, "Sync prefix", pv["prefix"], hint="folder inside the bucket (sync only)")

        def save():
            kind = kinds[cb.current()]
            params = {k: x.get().strip() for k, x in pv.items() if x.get().strip()}
            if kind in ("r2_backup", "r2_sync") and not (params.get("folder") and params.get("bucket")):
                messagebox.showinfo(APP_NAME, "Backups and sync need a folder and a bucket.", parent=w)
                return
            if kind == "dns_backup":
                params = {"zone_id": self.engine.zone_id}
            s = {"name": v["name"].get().strip() or scheduler.KINDS[kind], "kind": kind, "every": v["every"].get(),
                 "at_time": v["at_time"].get().strip(), "hours": int(v["hours"].get() or 6),
                 "weekday": scheduler.WEEKDAYS.index(v["weekday"].get()), "params": params,
                 "enabled": j.get("enabled", 1) if job else 1}
            try:
                s["next_run"] = scheduler.next_run(s)
            except ValueError as ex:
                messagebox.showinfo(APP_NAME, str(ex), parent=w)
                return
            if job:
                s["id"] = job["id"]
                self.db.save_schedule(s)
                self.db.log("scheduler", f"Edited job {s['name']}", scheduler.describe(s))
            else:
                self.engine.add_schedule(s)
            w.destroy()
            self._refresh_scheduler()
        self._dialog_buttons(w, save)

    def _job_toggle(self):
        j = self._job_sel()
        if not j:
            return
        j["enabled"] = 0 if j["enabled"] else 1
        j["next_run"] = scheduler.next_run(j)
        self.db.save_schedule(j)
        self.db.log("scheduler", f"{'Resumed' if j['enabled'] else 'Paused'} {j['name']}")
        self._refresh_scheduler()

    def _job_run(self):
        j = self._job_sel()
        if not j:
            return

        def work():
            res = self.engine.run_job(j)
            self.db.mark_schedule_run(j["id"], res, j["next_run"] or scheduler.next_run(j))
            return res
        self._bg(work, lambda r: (self._refresh_scheduler(), self._show_text(j["name"], str(r))), f"Running {j['name']}")

    def _job_delete(self):
        j = self._job_sel()
        if not j:
            return
        if not self.confirm(f"Delete the job '{j['name']}'?\n\nBackups it already made stay in R2.", danger=True):
            return
        self.db.delete_schedule(j["id"])
        self.db.log("scheduler", f"Deleted job {j['name']}")
        self._refresh_scheduler()

    # ================================================================ activity log
    def _build_activity_page(self):
        c, tools = self.page("activity", "Activity Log", "Everything the panel did, who started it, and if it worked.")
        self.btn(tools, "Export CSV...", self._activity_export, side="right")
        self.btn(tools, "Summarize with the helper", lambda: self.go_helper(
            "Summarize this activity log in plain words and flag anything that failed.", self._activity_text(24),
            send=False), side="right")
        bar = tk.Frame(c, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        self.v_act_q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_act_q, width=30)
        e.pack(side="left")
        e.bind("<KeyRelease>", lambda ev: self._refresh_activity())
        self.cb_act_area = ttk.Combobox(bar, state="readonly", width=14,
                                        values=("all", "setup", "sites", "tunnel", "dns", "r2", "pages", "cache",
                                                "security", "health", "scheduler", "helper", "updates", "settings", "app"))
        self.cb_act_area.set("all")
        self.cb_act_area.pack(side="left", padx=6)
        self.cb_act_area.bind("<<ComboboxSelected>>", lambda ev: self._refresh_activity())
        box, self.act_tree = self._tree(c, [("at", "When", 150), ("area", "Area", 90), ("ok", "OK", 40),
                                            ("by", "By", 130), ("action", "What", 380), ("detail", "Detail", 600)],
                                        height=22)
        box.pack(fill="both", expand=True)
        self.act_tree.bind("<Double-1>", self._activity_open)

    def _refresh_activity(self):
        area = self.cb_act_area.get()
        rows = self.db.activity(1000, None if area == "all" else area, self.v_act_q.get().strip())
        self._act_rows = {str(r["id"]): r for r in rows}
        self.act_tree.delete(*self.act_tree.get_children())
        for r in rows:
            self.act_tree.insert("", "end", iid=str(r["id"]), values=(
                r["at"], r["area"], "✓" if r["ok"] else "✗", r["source"], r["action"],
                (r["detail"] or "").replace("\n", " ")[:200]))

    def _activity_open(self, e=None):
        sel = self.act_tree.selection()
        if sel:
            r = self._act_rows[sel[0]]
            self._show_text(r["action"], f"{r['at']}  [{r['area']}]  by {r['source']}  "
                                         f"{'OK' if r['ok'] else 'FAILED'}\n\n{r['action']}\n\n{r['detail']}")

    def _activity_export(self):
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="panel-activity.csv",
                                         filetypes=[("CSV", "*.csv")])
        if not p:
            return
        with open(p, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(["at", "area", "ok", "by", "action", "detail"])
            for r in self.db.activity(100000):
                wr.writerow([r["at"], r["area"], r["ok"], r["source"], r["action"], r["detail"]])
        self.status(f"Saved {p}", GOOD)
