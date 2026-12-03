"""Pages that talk to Cloudflare: Setup, DNS, Cache & SSL, Security, Analytics, Email Routing."""
import os
import tkinter as tk
from tkinter import messagebox, ttk

from . import APP_NAME, wafrules
from .cfapi import SUGGESTED_PERMISSIONS
from .monitor import human_bytes
from .paths import sub_dir
from .ui_base import ACCENT, ACCENT_LIGHT, BAD, BLUE, FG, GOOD, MUTED, PANEL, PANEL2, WARN

TOKEN_PAGE = "https://dash.cloudflare.com/profile/api-tokens"
DNS_TYPES = ("A", "AAAA", "CNAME", "TXT", "MX", "CAA", "SRV", "NS")


class CloudflarePagesMixin:
    # ================================================================ setup
    def _build_setup_page(self):
        c, tools = self.page("setup", "Setup", "Connect your own Cloudflare account. Your token stays on this PC, "
                             "encrypted by Windows.")
        self.btn(tools, "Ask the helper to walk me through it", lambda: self.go_helper(
            "Walk me through setting up this panel step by step: API token, account and website, R2 keys, a local "
            "site and a tunnel. Keep it simple.", "", send=False), side="right")
        cols = tk.Frame(c, bg=BG_())
        cols.pack(fill="both", expand=True)
        left, right = tk.Frame(cols, bg=BG_()), tk.Frame(cols, bg=BG_())
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        cd = self.card(left, "1. Your Cloudflare API token", fill="x", pady=4)
        self._note(cd, "In Cloudflare: My Profile > API Tokens > Create Token > Create Custom Token. Add the "
                       "permissions below (only the ones you want to use), then paste the token here. Treat it like "
                       "a password.", width=680).pack(anchor="w", padx=self.S(14))
        self.v_token = tk.StringVar()
        self.entry_row(cd, "API token", self.v_token, show="•")
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=(4, 10))
        self.btn(row, "Save & check", self._setup_check, "Accent.TButton")
        self.btn(row, "Open Cloudflare's token page", lambda: self._web(TOKEN_PAGE))
        self.btn(row, "Suggested permissions", self._show_perms)
        self.setup_token_lbl = tk.Label(cd, text="", font=self.F(10), fg=MUTED, bg=PANEL)
        self.setup_token_lbl.pack(anchor="w", padx=self.S(14), pady=(0, 8))

        cd = self.card(left, "2. Your account and website", fill="x", pady=4)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Account", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        self.v_account = tk.StringVar()
        self.cb_account = ttk.Combobox(row, state="readonly", textvariable=self.v_account, width=50)
        self.cb_account.pack(side="left", fill="x", expand=True)
        self.cb_account.bind("<<ComboboxSelected>>", lambda e: self._setup_account_picked())
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Website (zone)", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        self.v_zone = tk.StringVar()
        self.cb_zone = ttk.Combobox(row, state="readonly", textvariable=self.v_zone, width=50)
        self.cb_zone.pack(side="left", fill="x", expand=True)
        self.cb_zone.bind("<<ComboboxSelected>>", lambda e: self._setup_zone_picked())
        self._note(cd, "No website yet? Add your domain in the Cloudflare dashboard (the Free plan is fine), then "
                       "click Save & check again.", width=680).pack(anchor="w", padx=self.S(14), pady=(2, 10))

        cd = self.card(left, "3. R2 keys (for storage and backups)", fill="x", pady=4)
        self._note(cd, "In Cloudflare: R2 > Manage API tokens > Create API token (Object Read & Write). Copy the "
                       "Access Key ID and Secret Access Key. R2's free tier is 10 GB, 1 million writes and 10 million "
                       "reads a month; Cloudflare may ask for a payment method to turn R2 on.", width=680).pack(
            anchor="w", padx=self.S(14))
        self.v_r2_ak, self.v_r2_sk = tk.StringVar(), tk.StringVar()
        self.entry_row(cd, "Access Key ID", self.v_r2_ak, show="•")
        self.entry_row(cd, "Secret Access Key", self.v_r2_sk, show="•")
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=(4, 10))
        self.btn(row, "Save R2 keys", self._setup_r2_save, "Accent.TButton")
        self.btn(row, "Test", self._setup_r2_test)
        self.setup_r2_lbl = tk.Label(row, text="", font=self.F(10), fg=MUTED, bg=PANEL)
        self.setup_r2_lbl.pack(side="left", padx=8)

        cd = self.card(right, "What your token can do", fill="both", expand=True, pady=4)
        box, self.perm_tree = self._tree(cd, [("area", "Feature", 220), ("ok", "Allowed", 90), ("note", "Note", 300)],
                                         height=14)
        box.pack(fill="both", expand=True, padx=self.S(10), pady=(0, 10))
        self._note(cd, "I only READ to check this. Nothing is changed. Features without permission are simply "
                       "greyed out in their pages.", width=560).pack(anchor="w", padx=self.S(14), pady=(0, 10))
        self._accounts, self._zones = [], []

    def _refresh_setup(self):
        tok = self.db.secret("cf_token")
        from .secretstore import mask
        self.setup_token_lbl.config(text=f"Saved token: {mask(tok)}" if tok else "No token saved yet.",
                                    fg=GOOD if tok else MUTED)
        if self.engine.zone_name:
            self.v_zone.set(self.engine.zone_name)
        if self.db.get("cf.account_name"):
            self.v_account.set(self.db.get("cf.account_name"))
        ak = self.db.secret("r2_access_key")
        self.setup_r2_lbl.config(text=f"Saved: {mask(ak)}" if ak else "")

    def _show_perms(self):
        lines = ["Permissions I suggest for your token (pick only what you'll use):", ""]
        for scope, name, level in SUGGESTED_PERMISSIONS:
            lines.append(f"  {scope:8}  {name}  ->  {level}")
        lines += ["", "Zone resources: Include > Specific zone > your website (or All zones).",
                  "Account resources: Include > your account.",
                  "", "Workers AI: Read is what the AI helper needs. Account Analytics: Read lets the helper see "
                      "Cloudflare's own count of today's free neurons."]
        self._show_text("Suggested token permissions", "\n".join(lines))

    def _setup_check(self):
        tok = self.v_token.get().strip()
        if tok:
            self.db.set_secret("cf_token", tok)
            self.v_token.set("")
            self.db.log("setup", "Saved a Cloudflare API token (encrypted)")
        if not self.db.secret("cf_token"):
            messagebox.showinfo(APP_NAME, "Paste your API token first.")
            return

        def work(progress):
            cf = self.engine.cf()
            progress("Checking the token")
            v = cf.verify_token()
            progress("Listing accounts")
            accts = cf.accounts()
            if not cf.account_id and len(accts) == 1:
                cf.account_id = accts[0]["id"]
            progress("Listing websites")
            zones = cf.zones()
            progress("Checking permissions (read-only)")
            perms = cf.check_permissions(self.engine.zone_id or (zones[0]["id"] if len(zones) == 1 else None))
            return v, accts, zones, perms

        def done(res):
            v, accts, zones, perms = res
            self._accounts, self._zones = accts, zones
            self.cb_account["values"] = [f"{a['name']}" for a in accts]
            self.cb_zone["values"] = [f"{z['name']}  ({z.get('plan', {}).get('name', '')})" for z in zones]
            if len(accts) == 1:
                self.v_account.set(accts[0]["name"])
                self._setup_account_picked(quiet=True)
            if len(zones) == 1 and not self.engine.zone_id:
                self.cb_zone.current(0)
                self._setup_zone_picked()
            self.perm_tree.delete(*self.perm_tree.get_children())
            for area, ok, note in perms:
                self.perm_tree.insert("", "end", values=(area, "Yes" if ok else "No", note))
            self.setup_token_lbl.config(text=f"Token is {v.get('status', 'ok')}. {len(accts)} account(s), "
                                             f"{len(zones)} website(s).", fg=GOOD)
            self.db.log("setup", "Checked the token", f"{len(accts)} accounts, {len(zones)} zones")
            self._refresh_setup()
        self._bg(work, done, "Checking your token", key="setup")

    def _setup_account_picked(self, quiet=False):
        i = self.cb_account.current()
        if i < 0:
            return
        a = self._accounts[i]
        self.db.set("cf.account_id", a["id"])
        self.db.set("cf.account_name", a["name"])
        if not quiet:
            self.db.log("setup", f"Account: {a['name']}")

    def _setup_zone_picked(self):
        i = self.cb_zone.current()
        if i < 0:
            return
        z = self._zones[i]
        self.db.set("cf.zone_id", z["id"])
        self.db.set("cf.zone_name", z["name"])
        if not self.engine.account_id and z.get("account"):
            self.db.set("cf.account_id", z["account"]["id"])
            self.db.set("cf.account_name", z["account"].get("name", ""))
        self.db.log("setup", f"Website: {z['name']}")
        self.status(f"Using {z['name']}.", GOOD)

    def _setup_r2_save(self):
        ak, sk = self.v_r2_ak.get().strip(), self.v_r2_sk.get().strip()
        if not (ak and sk):
            messagebox.showinfo(APP_NAME, "Paste both the Access Key ID and the Secret Access Key.")
            return
        self.db.set_secret("r2_access_key", ak)
        self.db.set_secret("r2_secret_key", sk)
        self.v_r2_ak.set("")
        self.v_r2_sk.set("")
        self.db.log("setup", "Saved R2 keys (encrypted)")
        self._refresh_setup()
        self._setup_r2_test()

    def _setup_r2_test(self):
        self._bg(lambda: self.engine.r2().list_buckets(),
                 lambda b: self.setup_r2_lbl.config(text=f"Works. Buckets: {', '.join(b) or 'none yet'}", fg=GOOD),
                 "Testing R2 keys")

    # ================================================================ DNS
    def _build_dns_page(self):
        c, tools = self.page("dns", "DNS", "Your website's DNS records. I save a backup (JSON) before every change.")
        self.btn(tools, "Explain my DNS", self._dns_explain, side="right")
        self.btn(tools, "Open DNS backups", lambda: self._open(sub_dir(os.path.join("backups", "dns"))), side="right")
        self.btn(tools, "Back up now", lambda: self._bg(lambda: self.engine.dns_backup(), lambda p: self.status(
            f"Saved {p}", GOOD), "Saving DNS backup"), side="right")
        bar = tk.Frame(c, bg=BG_())
        bar.pack(fill="x", pady=(0, 6))
        self.btn(bar, "Refresh", self._refresh_dns)
        self.btn(bar, "Add record", lambda: self._dns_dialog(None), "Accent.TButton")
        self.btn(bar, "Edit", self._dns_edit)
        self.btn(bar, "Proxied on/off", self._dns_toggle_proxy)
        self.btn(bar, "Delete", self._dns_delete, "Danger.TButton")
        self.v_dns_filter = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_dns_filter, width=30)
        e.pack(side="right")
        e.bind("<KeyRelease>", lambda ev: self._dns_fill())
        tk.Label(bar, text="Search:", bg=BG_(), fg=MUTED, font=self.F(10)).pack(side="right", padx=4)
        box, self.dns_tree = self._tree(c, [("type", "Type", 70), ("name", "Name", 300), ("content", "Content", 420),
                                            ("proxied", "Proxied", 80), ("ttl", "TTL", 70), ("comment", "Comment", 260)],
                                        height=20)
        box.pack(fill="both", expand=True)
        self.dns_tree.bind("<Double-1>", lambda e: self._dns_edit())
        self._dns = []

    def _refresh_dns(self):
        if not self.engine.zone_id:
            self.status("Pick your website in Setup first.", WARN)
            return
        self._bg(lambda: self.engine.cf().dns_list(self.engine.zone_id),
                 lambda recs: (setattr(self, "_dns", recs), self._dns_fill()), "Loading DNS", key="dns")

    def _dns_fill(self):
        q = self.v_dns_filter.get().lower().strip()
        self.dns_tree.delete(*self.dns_tree.get_children())
        for r in sorted(self._dns, key=lambda r: (r["name"], r["type"])):
            if q and q not in (r["name"] + r["type"] + r["content"]).lower():
                continue
            self.dns_tree.insert("", "end", iid=r["id"], values=(
                r["type"], r["name"], r["content"], ("Yes" if r.get("proxied") else "No") if r.get("proxiable") else "-",
                "Auto" if r.get("ttl") == 1 else r.get("ttl"), r.get("comment") or ""))

    def _dns_selected(self):
        sel = self.dns_tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Pick a record first.")
            return None
        return next((r for r in self._dns if r["id"] == sel[0]), None)

    def _dns_edit(self):
        r = self._dns_selected()
        if r:
            self._dns_dialog(r)

    def _dns_dialog(self, rec):
        if not self.engine.zone_id:
            messagebox.showinfo(APP_NAME, "Pick your website in Setup first.")
            return
        w = self._dialog("Edit DNS record" if rec else "Add DNS record", 760, 420)
        v = {k: tk.StringVar(value=str((rec or {}).get(k, "") or "")) for k in ("type", "name", "content", "ttl",
                                                                                  "priority", "comment")}
        if not rec:
            v["type"].set("A")
            v["ttl"].set("1")
        proxied = tk.BooleanVar(value=bool((rec or {}).get("proxied", True)))
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=(self.S(14), 3))
        tk.Label(row, text="Type", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        ttk.Combobox(row, values=DNS_TYPES, textvariable=v["type"], state="readonly", width=10).pack(side="left")
        self.entry_row(w, "Name", v["name"], hint=f"e.g. www or @ ({self.engine.zone_name})")
        self.entry_row(w, "Content", v["content"], hint="IP, hostname or text")
        self.entry_row(w, "TTL (1 = auto)", v["ttl"], width=10)
        self.entry_row(w, "Priority (MX)", v["priority"], width=10)
        self.entry_row(w, "Comment", v["comment"])
        ttk.Checkbutton(w, text="Proxied through Cloudflare (orange cloud: hides your IP, adds caching and security)",
                        variable=proxied).pack(anchor="w", padx=self.S(14), pady=6)

        def save():
            data = {k: x.get().strip() for k, x in v.items()}
            if not data["name"] or not data["content"]:
                messagebox.showinfo(APP_NAME, "Name and content are needed.", parent=w)
                return
            if data["name"] == "@":
                data["name"] = self.engine.zone_name
            data["proxied"] = proxied.get()
            what = (f"{'Change' if rec else 'Add'} this DNS record?\n\n{data['type']}  {data['name']}  ->  "
                    f"{data['content']}  (proxied: {'yes' if data['proxied'] else 'no'})\n\nI'll save a DNS backup first.")
            if data["type"] in ("A", "AAAA") and not data["proxied"]:
                what += "\n\nNote: an UNPROXIED A/AAAA record shows that IP address to the whole internet."
            if not self.confirm(what):
                return
            w.destroy()
            fn = (lambda: self.engine.dns_update(rec["id"], data)) if rec else (lambda: self.engine.dns_add(data))
            self._bg(fn, lambda r: self._refresh_dns(), "Saving the DNS record")
        self._dialog_buttons(w, save)

    def _dns_toggle_proxy(self):
        r = self._dns_selected()
        if not r:
            return
        if not r.get("proxiable"):
            messagebox.showinfo(APP_NAME, "This kind of record can't be proxied.")
            return
        new = not r.get("proxied")
        if not self.confirm(f"Turn proxy {'ON' if new else 'OFF'} for {r['name']}?\n\n"
                            + ("" if new else "OFF shows the real IP address to everyone.\n\n")
                            + "I'll save a DNS backup first."):
            return
        data = {"type": r["type"], "name": r["name"], "content": r["content"], "ttl": r.get("ttl", 1),
                "proxied": new, "priority": r.get("priority"), "comment": r.get("comment")}
        self._bg(lambda: self.engine.dns_update(r["id"], data), lambda x: self._refresh_dns(), "Changing proxy")

    def _dns_delete(self):
        r = self._dns_selected()
        if not r:
            return
        if not self.confirm(f"DELETE this DNS record?\n\n{r['type']}  {r['name']}  ->  {r['content']}\n\n"
                            "Things using it may stop working. I'll save a DNS backup first.", "Delete record",
                            danger=True):
            return
        self._bg(lambda: self.engine.dns_delete(r["id"], f"{r['type']} {r['name']}"), lambda x: self._refresh_dns(),
                 "Deleting the record")

    def _dns_explain(self):
        rows = "\n".join(f"{r['type']} {r['name']} -> {r['content']} proxied={r.get('proxied')}" for r in self._dns[:80])
        self.go_helper("Explain my DNS records in plain words. Point out anything risky (like unproxied records that "
                       "show my IP) or missing (like email records).", rows or "(no records loaded)", send=False)

    # ================================================================ cache & SSL
    def _build_cache_page(self):
        c, tools = self.page("cache", "Cache & SSL", "Free-plan speed and HTTPS settings for your website.")
        self.btn(tools, "Refresh", self._refresh_cache, side="right")
        cols = tk.Frame(c, bg=BG_())
        cols.pack(fill="both", expand=True)
        left, right = tk.Frame(cols, bg=BG_()), tk.Frame(cols, bg=BG_())
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        cd = self.card(left, "SSL / TLS", fill="x", pady=4)
        self.cache_ssl = tk.Label(cd, text="SSL/TLS mode: ...", font=self.F(13, True), fg=FG, bg=PANEL)
        self.cache_ssl.pack(anchor="w", padx=self.S(14), pady=4)
        self._note(cd, "With a Cloudflare Tunnel, 'Full' or 'Full (strict)' is right for most sites. (View only: "
                       "change it in the dashboard if you need to.)", width=640).pack(anchor="w", padx=self.S(14))
        self.v_https = tk.BooleanVar()
        ttk.Checkbutton(cd, text="Always Use HTTPS (send http:// visitors to https://)", variable=self.v_https,
                        command=lambda: self._zone_toggle("always_use_https", self.v_https)).pack(
            anchor="w", padx=self.S(14), pady=(8, 12))
        cd = self.card(left, "Development mode", fill="x", pady=4)
        self._note(cd, "Turns the cache off for 3 hours so you see changes right away. It turns itself off after.",
                   width=640).pack(anchor="w", padx=self.S(14))
        self.v_devmode = tk.BooleanVar()
        ttk.Checkbutton(cd, text="Development mode", variable=self.v_devmode,
                        command=lambda: self._zone_toggle("development_mode", self.v_devmode)).pack(
            anchor="w", padx=self.S(14), pady=(6, 12))
        cd = self.card(right, "Purge the cache", fill="both", expand=True, pady=4)
        self._note(cd, "Makes Cloudflare fetch fresh copies from your PC. Purge only the pages you changed when you "
                       "can (one URL per line).", width=640).pack(anchor="w", padx=self.S(14))
        box, self.purge_text = self._text(cd, height=8)
        box.pack(fill="both", expand=True, padx=self.S(14), pady=6)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=(0, 12))
        self.btn(row, "Purge these URLs", self._purge_urls, "Accent.TButton")
        self.btn(row, "Purge everything", self._purge_all, "Danger.TButton")

    def _refresh_cache(self):
        if not self.engine.zone_id:
            return

        def work():
            cf = self.engine.cf()
            return {k: cf.setting(self.engine.zone_id, k) for k in ("ssl", "always_use_https", "development_mode")}

        def done(s):
            names = {"off": "Off", "flexible": "Flexible", "full": "Full", "strict": "Full (strict)"}
            self.cache_ssl.config(text=f"SSL/TLS mode: {names.get(s['ssl'], s['ssl'])}")
            self.v_https.set(s["always_use_https"] == "on")
            self.v_devmode.set(s["development_mode"] == "on")
        self._bg(work, done, "Reading website settings", quiet=True, key="cache")

    def _zone_toggle(self, name, var):
        val = "on" if var.get() else "off"
        if not self.engine.zone_id:
            var.set(not var.get())
            messagebox.showinfo(APP_NAME, "Pick your website in Setup first.")
            return
        if not self.confirm(f"Turn {name.replace('_', ' ')} {val.upper()} for {self.engine.zone_name}?"):
            var.set(not var.get())
            return

        def work():
            self.engine.cf().set_setting(self.engine.zone_id, name, val)
            self.db.log("cache", f"{name} = {val}")
        self._bg(work, None, f"Setting {name}", on_error=lambda e: var.set(not var.get()))

    def _purge_urls(self):
        urls = [u.strip() for u in self.purge_text.get("1.0", "end").splitlines() if u.strip()]
        if not urls:
            messagebox.showinfo(APP_NAME, "Type at least one full URL, like https://example.com/page.html")
            return
        if not self.confirm(f"Purge {len(urls)} URL(s) from Cloudflare's cache?"):
            return

        def work():
            self.engine.cf().purge_urls(self.engine.need_zone(), urls)
            self.db.log("cache", "Purged URLs", "\n".join(urls))
        self._bg(work, None, "Purging URLs")

    def _purge_all(self):
        if not self.confirm(f"Purge EVERYTHING from the cache for {self.engine.zone_name}?\n\nYour PC will get more "
                            "traffic for a while as Cloudflare refills it.", danger=True):
            return

        def work():
            self.engine.cf().purge_everything(self.engine.need_zone())
            self.db.log("cache", "Purged everything")
        self._bg(work, None, "Purging the cache")

    # ================================================================ security
    def _build_security_page(self):
        c, tools = self.page("security", "Security", "Free-plan protection. Every rule is shown to you before it's added.")
        self.btn(tools, "Refresh", self._refresh_security, side="right")
        nb = ttk.Notebook(c)
        nb.pack(fill="both", expand=True)
        # --- firewall
        fw = tk.Frame(nb, bg=PANEL)
        nb.add(fw, text="Firewall rules")
        top = tk.Frame(fw, bg=PANEL)
        top.pack(fill="x", padx=self.S(10), pady=8)
        tk.Label(top, text="Under Attack mode:", font=self.F(11, True), fg=FG, bg=PANEL).pack(side="left")
        self.sec_level = tk.Label(top, text="...", font=self.F(11), fg=MUTED, bg=PANEL)
        self.sec_level.pack(side="left", padx=8)
        self.btn(top, "Turn ON", lambda: self._under_attack(True), "Danger.TButton")
        self.btn(top, "Turn OFF", lambda: self._under_attack(False))
        self._note(top, "  Shows visitors a short check page. Use it only during an attack.", width=500).pack(side="left")
        tpl = tk.Frame(fw, bg=PANEL)
        tpl.pack(fill="x", padx=self.S(10), pady=4)
        tk.Label(tpl, text="Add from a template:", font=self.F(10), fg=MUTED, bg=PANEL).pack(side="left")
        self.v_tpl = tk.StringVar()
        self._tpl_keys = list(wafrules.TEMPLATES)
        cb = ttk.Combobox(tpl, state="readonly", width=40, textvariable=self.v_tpl,
                          values=[wafrules.TEMPLATES[k][0] for k in self._tpl_keys])
        cb.pack(side="left", padx=6)
        cb.current(0)
        tk.Label(tpl, text="Countries / path:", font=self.F(10), fg=MUTED, bg=PANEL).pack(side="left", padx=(10, 2))
        self.v_tpl_param = tk.StringVar(value="")
        ttk.Entry(tpl, textvariable=self.v_tpl_param, width=24).pack(side="left")
        self.btn(tpl, "Preview & add", self._fw_add, "Accent.TButton")
        self.btn(tpl, "Draft a rule with the helper", lambda: self.go_helper(
            "Help me write a Cloudflare free-plan firewall rule. Here's what I want to block or protect: ", "",
            send=False))
        box, self.fw_tree = self._tree(fw, [("phase", "Kind", 130), ("desc", "Description", 380),
                                            ("action", "Action", 130), ("on", "On", 50), ("expr", "Expression", 520)],
                                       height=12)
        box.pack(fill="both", expand=True, padx=self.S(10), pady=6)
        row = tk.Frame(fw, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=(0, 8))
        self.btn(row, "Delete rule", self._fw_delete, "Danger.TButton")
        self.fw_count = tk.Label(row, text="", font=self.F(10), fg=MUTED, bg=PANEL)
        self.fw_count.pack(side="left", padx=10)
        # --- access
        ac = tk.Frame(nb, bg=PANEL)
        nb.add(ac, text="Protect admin pages (Zero Trust)")
        self._note(ac, "Put an email one-time PIN in front of a path, like admin.example.com or example.com/admin. "
                       "Only the emails you list can get in. Zero Trust is free for up to 50 users, but Cloudflare may "
                       "ask you to pick the Free plan and add a payment method the first time.", width=1100).pack(
            anchor="w", padx=self.S(14), pady=8)
        self.v_ac_path, self.v_ac_emails = tk.StringVar(), tk.StringVar()
        self.entry_row(ac, "Host / path", self.v_ac_path, hint="e.g. mysite.com/admin")
        self.entry_row(ac, "Allowed emails", self.v_ac_emails, hint="comma separated")
        row = tk.Frame(ac, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=4)
        self.btn(row, "Protect it", self._access_protect, "Accent.TButton")
        self.btn(row, "Remove protection", self._access_remove, "Danger.TButton")
        box, self.ac_tree = self._tree(ac, [("name", "Name", 300), ("domain", "Protects", 420), ("type", "Type", 120)],
                                       height=10)
        box.pack(fill="both", expand=True, padx=self.S(10), pady=6)
        # --- turnstile
        ts = tk.Frame(nb, bg=PANEL)
        nb.add(ts, text="Turnstile (free bot check for forms)")
        self._note(ts, "Turnstile is Cloudflare's free, private alternative to CAPTCHAs. Make a widget, then put the "
                       "site key in your form and check the answer on your server with the secret key.",
                   width=1100).pack(anchor="w", padx=self.S(14), pady=8)
        self.v_ts_name, self.v_ts_domains = tk.StringVar(value="My site form"), tk.StringVar()
        self.entry_row(ts, "Widget name", self.v_ts_name)
        self.entry_row(ts, "Domains", self.v_ts_domains, hint="comma separated, e.g. mysite.com")
        row = tk.Frame(ts, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=4)
        self.btn(row, "Create widget", self._ts_create, "Accent.TButton")
        self.btn(row, "Copy site key", self._ts_copy)
        self.btn(row, "Show HTML snippet", self._ts_snippet)
        box, self.ts_tree = self._tree(ts, [("name", "Name", 260), ("sitekey", "Site key", 300), ("mode", "Mode", 120),
                                            ("domains", "Domains", 400)], height=10)
        box.pack(fill="both", expand=True, padx=self.S(10), pady=6)
        self._fw_rules, self._ts = [], []

    def _refresh_security(self):
        if not self.engine.zone_id:
            return

        def work():
            cf, z = self.engine.cf(), self.engine.zone_id
            out = {"level": None, "rules": [], "apps": [], "ts": [], "errors": []}
            try:
                out["level"] = cf.setting(z, "security_level")
            except Exception as ex:
                out["errors"].append(str(ex))
            for phase in ("http_request_firewall_custom", "http_ratelimit"):
                try:
                    rid, rules = cf.phase_rules(z, phase)
                    out["rules"] += [dict(r, _phase=phase, _rs=rid) for r in rules]
                except Exception as ex:
                    out["errors"].append(str(ex))
            for key, fn in (("apps", cf.access_apps), ("ts", cf.turnstile_list)):
                try:
                    out[key] = fn()
                except Exception:
                    pass
            return out

        def done(o):
            lvl = o["level"]
            self.sec_level.config(text=("ON" if lvl == "under_attack" else f"off (security level: {lvl})") if lvl
                                  else "unknown", fg=BAD if lvl == "under_attack" else GOOD)
            self._fw_rules = o["rules"]
            self.fw_tree.delete(*self.fw_tree.get_children())
            for i, r in enumerate(o["rules"]):
                self.fw_tree.insert("", "end", iid=str(i), values=(
                    "Rate limit" if r["_phase"] == "http_ratelimit" else "Custom rule", r.get("description", ""),
                    r.get("action"), "Yes" if r.get("enabled", True) else "No", r.get("expression", "")))
            n_custom = sum(1 for r in o["rules"] if r["_phase"] == "http_request_firewall_custom")
            n_rl = len(o["rules"]) - n_custom
            self.fw_count.config(text=f"Free plan: {n_custom} of 5 custom rules, {n_rl} of 1 rate-limit rule used.")
            self.ac_tree.delete(*self.ac_tree.get_children())
            for a in o["apps"]:
                self.ac_tree.insert("", "end", iid=a.get("id") or a.get("uid"), values=(a.get("name"), a.get("domain"),
                                                                                        a.get("type")))
            self._ts = o["ts"]
            self.ts_tree.delete(*self.ts_tree.get_children())
            for t in o["ts"]:
                self.ts_tree.insert("", "end", iid=t["sitekey"], values=(t.get("name"), t["sitekey"], t.get("mode"),
                                                                         ", ".join(t.get("domains") or [])))
        self._bg(work, done, "Reading security settings", key="security")

    def _under_attack(self, on):
        if not self.engine.zone_id:
            return
        val = "under_attack" if on else self.db.get("security.prev_level", "medium")
        if not self.confirm(f"Turn Under Attack mode {'ON' if on else 'OFF'} for {self.engine.zone_name}?"
                            + ("\n\nEvery visitor sees a short browser check first." if on else "")):
            return

        def work():
            cf = self.engine.cf()
            if on:
                cur = cf.setting(self.engine.zone_id, "security_level")
                if cur and cur != "under_attack":
                    self.db.set("security.prev_level", cur)
            cf.set_setting(self.engine.zone_id, "security_level", val)
            self.db.log("security", f"Under Attack mode {'ON' if on else 'OFF'}")
        self._bg(work, lambda x: self._refresh_security(), "Changing Under Attack mode")

    def _fw_add(self):
        key = self._tpl_keys[max(0, [wafrules.TEMPLATES[k][0] for k in self._tpl_keys].index(self.v_tpl.get())
                                 if self.v_tpl.get() else 0)]
        p = self.v_tpl_param.get().strip()
        params = {"countries": p} if key == "block_countries" else ({"path": p} if p else {})
        try:
            built = wafrules.build(key, **params)
        except ValueError as ex:
            messagebox.showinfo(APP_NAME, str(ex))
            return
        limit = wafrules.FREE_LIMITS[built["phase"]]
        used = sum(1 for r in self._fw_rules if r["_phase"] == built["phase"])
        if used >= limit:
            messagebox.showinfo(APP_NAME, f"The free plan allows {limit} rule(s) of this kind and you've used them. "
                                          "Delete one first. (I won't turn on a paid plan.)")
            return
        r = built["rule"]
        if not self.confirm(f"Add this firewall rule to {self.engine.zone_name}?\n\n{r['description']}\n\n"
                            f"When: {r['expression']}\nThen: {r['action']}"):
            return

        def work():
            self.engine.cf().add_phase_rule(self.engine.need_zone(), built["phase"], r)
            self.db.log("security", f"Added firewall rule: {r['description']}", r["expression"])
        self._bg(work, lambda x: self._refresh_security(), "Adding the rule")

    def _fw_delete(self):
        sel = self.fw_tree.selection()
        if not sel:
            return
        r = self._fw_rules[int(sel[0])]
        if not self.confirm(f"Delete this rule?\n\n{r.get('description')}\n{r.get('expression')}", danger=True):
            return

        def work():
            self.engine.cf().delete_phase_rule(self.engine.need_zone(), r["_rs"], r["id"])
            self.db.log("security", f"Deleted firewall rule: {r.get('description')}")
        self._bg(work, lambda x: self._refresh_security(), "Deleting the rule")

    def _access_protect(self):
        path, emails = self.v_ac_path.get().strip(), [e for e in self.v_ac_emails.get().split(",") if e.strip()]
        if not path or not emails:
            messagebox.showinfo(APP_NAME, "Type the host/path and at least one email.")
            return
        if not self.cost_ok("Zero Trust Access is free for up to 50 users. If your account hasn't set up Zero Trust "
                            "yet, Cloudflare will ask you to pick a team name and the Free plan (it may ask for a "
                            "payment method)."):
            return
        if not self.confirm(f"Protect {path} with an email one-time PIN?\n\nAllowed: {', '.join(emails)}"):
            return

        def work():
            r = self.engine.cf().access_protect(path, emails)
            self.db.log("security", f"Protected {path} with Zero Trust Access", ", ".join(emails))
            return r
        self._bg(work, lambda x: self._refresh_security(), "Protecting the path")

    def _access_remove(self):
        sel = self.ac_tree.selection()
        if not sel:
            return
        vals = self.ac_tree.item(sel[0], "values")
        if not self.confirm(f"Remove the protection on {vals[1]}?\n\nAnyone could reach it again.", danger=True):
            return

        def work():
            self.engine.cf().access_delete(sel[0])
            self.db.log("security", f"Removed Access protection: {vals[1]}")
        self._bg(work, lambda x: self._refresh_security(), "Removing protection")

    def _ts_create(self):
        doms = [d.strip() for d in self.v_ts_domains.get().split(",") if d.strip()]
        if not doms:
            messagebox.showinfo(APP_NAME, "Add at least one domain.")
            return

        def work():
            r = self.engine.cf().turnstile_create(self.v_ts_name.get().strip() or "My site form", doms)
            self.db.log("security", f"Created Turnstile widget {r.get('name')}", r.get("sitekey"))
            return r

        def done(r):
            self._refresh_security()
            self._show_text("Your Turnstile keys", f"Site key (public, goes in your page):\n{r.get('sitekey')}\n\n"
                            f"Secret key (PRIVATE, goes on your server only, shown once here):\n{r.get('secret')}\n\n"
                            "Keep the secret key private.")
        self._bg(work, done, "Creating the widget")

    def _ts_copy(self):
        sel = self.ts_tree.selection()
        if sel:
            self._copy(sel[0])

    def _ts_snippet(self):
        sel = self.ts_tree.selection()
        key = sel[0] if sel else "YOUR-SITE-KEY"
        self._show_text("Turnstile HTML snippet", f'''<!-- In your page's <head> -->
<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>

<!-- Inside your <form> -->
<div class="cf-turnstile" data-sitekey="{key}"></div>

<!-- On your server: POST the form's "cf-turnstile-response" value and your SECRET key to
https://challenges.cloudflare.com/turnstile/v0/siteverify and only accept the form if "success" is true. -->''')

    # ================================================================ analytics
    def _build_analytics_page(self):
        c, tools = self.page("analytics", "Analytics", "From Cloudflare's free GraphQL Analytics API.")
        self.v_days = tk.StringVar(value="7 days")
        cb = ttk.Combobox(tools, state="readonly", values=("1 day", "7 days", "30 days"), textvariable=self.v_days,
                          width=10)
        cb.pack(side="right", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_analytics())
        self.btn(tools, "Refresh", self._refresh_analytics, side="right")
        self.an_totals = tk.Label(c, text="", font=self.F(12, True), fg=FG, bg=BG_(), anchor="w")
        self.an_totals.pack(fill="x", pady=(0, 6))
        grid = tk.Frame(c, bg=BG_())
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)
        grid.rowconfigure(0, weight=1)
        grid.rowconfigure(1, weight=1)
        self.an_cv = {}
        for key, title, r, col in (("req", "Requests (all vs cached)", 0, 0), ("bw", "Bandwidth", 0, 1),
                                   ("threats", "Threats stopped", 1, 0), ("uniq", "Unique visitors", 1, 1)):
            cd = self.card(grid, title)
            cd.grid(row=r, column=col, sticky="nsew", padx=5, pady=5)
            cv = tk.Canvas(cd, bg=PANEL, highlightthickness=0, height=self.S(220))
            cv.pack(fill="both", expand=True, padx=8, pady=(0, 8))
            self.an_cv[key] = cv
        self._an_rows = []

    def _refresh_analytics(self):
        if not self.engine.zone_id:
            return
        days = int(self.v_days.get().split()[0])
        self._bg(lambda: self.engine.cf().zone_analytics(self.engine.zone_id, days), self._an_draw,
                 "Loading analytics", key="analytics")

    def _an_draw(self, rows):
        self._an_rows = rows
        labels = [r["date"][5:] for r in rows]
        tot = lambda k: sum(r.get(k) or 0 for r in rows)  # noqa: E731
        cached_pct = (100 * tot("cachedRequests") / tot("requests")) if tot("requests") else 0
        self.an_totals.config(text=f"{tot('requests'):,} requests   ·   {human_bytes(tot('bytes'))} served   ·   "
                                   f"{cached_pct:.0f}% from cache   ·   {tot('threats'):,} threats stopped   ·   "
                                   f"{tot('pageViews'):,} page views")
        self.chart(self.an_cv["req"], [[r["requests"] for r in rows], [r["cachedRequests"] for r in rows]], labels,
                   kind="bar", names=("All", "Cached"))
        self.chart(self.an_cv["bw"], [[r["bytes"] for r in rows], [r["cachedBytes"] for r in rows]], labels,
                   fmt=human_bytes, names=("All", "Cached"))
        self.chart(self.an_cv["threats"], [[r["threats"] for r in rows]], labels, kind="bar", colors=(BAD,))
        self.chart(self.an_cv["uniq"], [[r.get("uniques") or 0 for r in rows]], labels, colors=(GOOD,))

    # ================================================================ email routing (view only)
    def _build_email_page(self):
        c, tools = self.page("email", "Email Routing", "View only. Cloudflare's free email forwarding for your domain.")
        self.btn(tools, "Refresh", self._refresh_email, side="right")
        self.btn(tools, "Open in Cloudflare", lambda: self._web("https://dash.cloudflare.com/"), side="right")
        self.em_status = tk.Label(c, text="", font=self.F(12, True), fg=FG, bg=BG_(), anchor="w", justify="left")
        self.em_status.pack(fill="x", pady=(0, 6))
        cd = self.card(c, "Forwarding rules", fill="both", expand=True, pady=4)
        box, self.em_rules = self._tree(cd, [("name", "Name", 220), ("match", "When mail is sent to", 380),
                                             ("action", "It goes to", 420), ("on", "On", 60)], height=8)
        box.pack(fill="both", expand=True, padx=self.S(10), pady=(0, 10))
        cd = self.card(c, "Destination addresses", fill="both", expand=True, pady=4)
        box, self.em_addr = self._tree(cd, [("email", "Email", 420), ("verified", "Verified", 300)], height=5)
        box.pack(fill="both", expand=True, padx=self.S(10), pady=(0, 10))

    def _refresh_email(self):
        if not self.engine.zone_id:
            return

        def done(o):
            s = o.get("settings") or {}
            self.em_status.config(text=f"Email Routing: {'ON' if s.get('enabled') else 'off'}"
                                       f"   ·   status: {s.get('status', 'unknown')}")
            self.em_rules.delete(*self.em_rules.get_children())
            for r in o["rules"]:
                m = ", ".join(x.get("value", x.get("type", "")) for x in r.get("matchers") or [])
                a = ", ".join(", ".join(x.get("value") or [x.get("type", "")]) for x in r.get("actions") or [])
                self.em_rules.insert("", "end", values=(r.get("name") or "", m, a, "Yes" if r.get("enabled") else "No"))
            self.em_addr.delete(*self.em_addr.get_children())
            for a in o["addresses"]:
                self.em_addr.insert("", "end", values=(a.get("email"), a.get("verified") or "not yet"))
        self._bg(lambda: self.engine.cf().email_routing(self.engine.zone_id), done, "Reading Email Routing",
                 key="email")


def BG_():
    from .ui_base import BG
    return BG
