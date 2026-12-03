"""R2 Storage (main storage) and Pages & Workers."""
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, pagesdeploy, sync
from .cfapi import R2_FREE
from .monitor import human_si
from .ui_base import ACCENT_LIGHT, BAD, BG, FG, GOOD, MUTED, PANEL, WARN

BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")


class R2PagesMixin:
    # ================================================================ R2
    def _build_r2_page(self):
        c, tools = self.page("r2", "R2 Storage", "Your main storage: files, folder sync and backups in your own R2 "
                             "buckets. Sync only uploads; it never deletes in R2 unless you say so.")
        self.btn(tools, "Refresh", self._refresh_r2, side="right")
        cd = self.card(c, "Free tier this month", fill="x", pady=(0, 6))
        self.r2_m_store = self.meter(cd, "Storage (10 GB free)")
        self.r2_m_a = self.meter(cd, "Writes / Class A (1M free)")
        self.r2_m_b = self.meter(cd, "Reads / Class B (10M free)")
        self.r2_note = tk.Label(cd, text="", font=self.F(9), fg=MUTED, bg=PANEL, anchor="w", justify="left")
        self.r2_note.pack(fill="x", padx=self.S(14), pady=(0, 8))
        cols = tk.Frame(c, bg=BG)
        cols.pack(fill="both", expand=True)
        left, right = tk.Frame(cols, bg=BG, width=self.S(380)), tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 6))
        left.pack_propagate(False)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        cd = self.card(left, "Buckets", fill="both", expand=True)
        box, self.r2_buckets = self._tree(cd, [("name", "Bucket", 220), ("def", "Default", 70)], height=8)
        box.pack(fill="both", expand=True, padx=8)
        self.r2_buckets.bind("<<TreeviewSelect>>", lambda e: self._r2_bucket_picked())
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=8, pady=4)
        self.btn(row, "New bucket", self._r2_new_bucket, "Accent.TButton")
        self.btn(row, "Make default", self._r2_make_default)
        self.r2_public = tk.Label(cd, text="", font=self.F(9), fg=MUTED, bg=PANEL, justify="left",
                                  wraplength=self.S(350), anchor="w")
        self.r2_public.pack(fill="x", padx=self.S(10), pady=(0, 8))
        cd = self.card(right, None, fill="both", expand=True)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=8, pady=(8, 4))
        self.r2_path = tk.Label(row, text="Pick a bucket", font=self.F(11, True), fg=ACCENT_LIGHT, bg=PANEL)
        self.r2_path.pack(side="left", padx=4)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=8, pady=2)
        self.btn(row, "Up", self._r2_up)
        self.btn(row, "Upload files...", self._r2_upload_files, "Accent.TButton")
        self.btn(row, "Upload a folder (sync)...", self._r2_sync_dialog)
        self.btn(row, "Back up a folder...", lambda: self.r2_backup_dialog("", ""))
        self.btn(row, "Download", self._r2_download)
        self.btn(row, "Copy key", self._r2_copy_key)
        self.btn(row, "Delete", self._r2_delete, "Danger.TButton")
        box, self.r2_files = self._tree(cd, [("name", "Name", 520), ("size", "Size", 110), ("mod", "Modified", 200)],
                                        height=14)
        box.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.r2_files.bind("<Double-1>", lambda e: self._r2_open())
        self._r2_bucket, self._r2_prefix, self._r2_items = None, "", {}

    def _refresh_r2(self):
        if not (self.engine.account_id and self.db.secret("cf_token")):
            self.r2_note.config(text="Add your token and pick your account in Setup first.")
            return

        def work():
            return self.engine.cf().r2_buckets(), self.engine.r2_usage()

        def done(r):
            buckets, u = r
            self.r2_buckets.delete(*self.r2_buckets.get_children())
            d = self.db.get("r2.default_bucket")
            for b in buckets:
                self.r2_buckets.insert("", "end", iid=b["name"], values=(b["name"], "★" if b["name"] == d else ""))
            self._r2_usage_show(u)
            if self._r2_bucket in [b["name"] for b in buckets]:
                self.r2_buckets.selection_set(self._r2_bucket)
        self._bg(work, done, "Loading R2", key="r2")

    def _r2_usage_show(self, u):
        lim = R2_FREE
        if u.get("storage_bytes") is None:
            for m in (self.r2_m_store, self.r2_m_a, self.r2_m_b):
                m(0, "unknown")
            self.r2_note.config(text="I couldn't read R2 usage from Cloudflare's analytics (the token needs 'Account "
                                     "Analytics: Read'). " + (u.get("error") or ""))
            return
        self.r2_m_store(100 * u["storage_bytes"] / lim["storage_bytes"],
                        f"{human_si(u['storage_bytes'])} of {human_si(lim['storage_bytes'])}")
        self.r2_m_a(100 * u["class_a"] / lim["class_a"], f"{u['class_a']:,} of {lim['class_a']:,}")
        self.r2_m_b(100 * u["class_b"] / lim["class_b"], f"{u['class_b']:,} of {lim['class_b']:,}")
        self.r2_note.config(text="Downloads from R2 (egress) are free. Going past these numbers is billed by Cloudflare, "
                                 "so I warn you before uploads that would. Analytics can lag a little.")

    def _r2_bucket_picked(self):
        sel = self.r2_buckets.selection()
        if not sel:
            return
        self._r2_bucket, self._r2_prefix = sel[0], ""
        self._r2_list()
        b = sel[0]

        def done(d):
            lines = []
            m = d.get("managed") or {}
            if m.get("enabled"):
                lines.append(f"Public r2.dev URL: https://{m.get('domain')}/ (rate-limited, for testing)")
            else:
                lines.append("Private bucket (no public r2.dev URL).")
            for cd in d.get("custom") or []:
                lines.append(f"Custom domain: https://{cd.get('domain')}/  ({cd.get('status', {}).get('ssl', '')})")
            if not d.get("custom"):
                lines.append("To share files publicly, connect a custom domain in the Cloudflare dashboard "
                             "(R2 > bucket > Settings). I keep buckets private by default.")
            self.r2_public.config(text="\n".join(lines))
        self._bg(lambda: self.engine.cf().r2_domains(b), done, "Reading bucket settings", quiet=True)

    def _r2_list(self):
        b, p = self._r2_bucket, self._r2_prefix
        if not b:
            return
        self.r2_path.config(text=f"{b} / {p}")

        def done(r):
            folders, objects = r
            self._r2_items = {}
            self.r2_files.delete(*self.r2_files.get_children())
            for f in folders:
                iid = "D:" + f
                self._r2_items[iid] = {"key": f, "dir": True}
                self.r2_files.insert("", "end", iid=iid, values=("📁 " + f[len(p):], "", ""))
            for o in objects:
                if o["key"] == p:
                    continue
                iid = "F:" + o["key"]
                self._r2_items[iid] = dict(o, dir=False)
                self.r2_files.insert("", "end", iid=iid, values=(o["key"][len(p):], human_si(o["size"]),
                                                                 o["modified"][:19].replace("T", " ")))
        self._bg(lambda: self.engine.r2().list(b, p), done, "Listing files", key="r2list")

    def _r2_open(self):
        sel = self.r2_files.selection()
        if sel and self._r2_items.get(sel[0], {}).get("dir"):
            self._r2_prefix = self._r2_items[sel[0]]["key"]
            self._r2_list()

    def _r2_up(self):
        if self._r2_prefix:
            parts = self._r2_prefix.rstrip("/").split("/")[:-1]
            self._r2_prefix = "/".join(parts) + "/" if parts else ""
            self._r2_list()

    def _r2_new_bucket(self):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP_NAME, "New bucket name (3-63 lowercase letters, numbers, dashes):",
                                      parent=self)
        if not name:
            return
        name = name.strip().lower()
        if not BUCKET_RE.match(name):
            messagebox.showinfo(APP_NAME, "Bucket names use 3-63 lowercase letters, numbers and dashes.")
            return
        if not self.cost_ok("R2 is free up to 10 GB, 1 million writes and 10 million reads a month. Cloudflare asks "
                            "for a payment method to turn R2 on, and bills only past the free tier."):
            return

        def work():
            self.engine.cf().r2_create_bucket(name)
            self.db.log("r2", f"Created bucket {name}")
            if not self.db.get("r2.default_bucket"):
                self.db.set("r2.default_bucket", name)
        self._bg(work, lambda x: self._refresh_r2(), "Creating the bucket")

    def _r2_make_default(self):
        sel = self.r2_buckets.selection()
        if sel:
            self.db.set("r2.default_bucket", sel[0])
            self.db.log("r2", f"Default bucket: {sel[0]}")
            self._refresh_r2()

    def _r2_need_bucket(self):
        if not self._r2_bucket:
            messagebox.showinfo(APP_NAME, "Pick a bucket first.")
            return False
        return True

    def _r2_upload_files(self):
        if not self._r2_need_bucket():
            return
        paths = filedialog.askopenfilenames(title="Upload files to R2")
        if not paths:
            return
        b, p = self._r2_bucket, self._r2_prefix
        total = sum(os.path.getsize(x) for x in paths)

        def work(progress):
            r2 = self.engine.r2()
            ok, warn = self.engine.r2_room_for(total)
            existing = [os.path.basename(x) for x in paths if r2.head(b, p + os.path.basename(x)) is not None]
            return ok, warn, existing

        def checked(r):
            ok, warn, existing = r
            msg = f"Upload {len(paths)} file(s), {human_si(total)}, to {b}/{p}?"
            if existing:
                msg += ("\n\nThese already exist in R2 and would be REPLACED:\n" + "\n".join(existing[:15]))
            if warn:
                msg += "\n\n" + warn
            if not ok and not self.cost_ok(warn):
                return
            if not self.confirm(msg, danger=bool(existing)):
                return

            def up(progress):
                r2 = self.engine.r2()
                for i, x in enumerate(paths):
                    progress(f"Uploading {i + 1}/{len(paths)}: {os.path.basename(x)}")
                    r2.put_file(b, p + os.path.basename(x), x, mtime=os.path.getmtime(x))
                self.db.log("r2", f"Uploaded {len(paths)} file(s) to {b}/{p}", "\n".join(paths)[:2000])
            self._bg(up, lambda x: self._r2_list(), "Uploading")
        self._bg(work, checked, "Checking R2")

    def _r2_sel_files(self):
        out = [self._r2_items[i] for i in self.r2_files.selection() if not self._r2_items.get(i, {}).get("dir")]
        if not out:
            messagebox.showinfo(APP_NAME, "Pick one or more files (not folders).")
        return out

    def _r2_download(self):
        items = self._r2_sel_files()
        if not items:
            return
        dest = filedialog.askdirectory(title="Save to which folder?")
        if not dest:
            return
        b = self._r2_bucket

        def work(progress):
            r2, saved = self.engine.r2(), []
            for i, o in enumerate(items):
                name = os.path.basename(o["key"])
                target, n = os.path.join(dest, name), 1
                while os.path.exists(target):                        # never overwrite a local file
                    n += 1
                    base, ext = os.path.splitext(name)
                    target = os.path.join(dest, f"{base} ({n}){ext}")
                progress(f"Downloading {i + 1}/{len(items)}: {name}")
                saved.append(r2.download(b, o["key"], target))
            return saved
        self._bg(work, lambda s: self.status(f"Saved {len(s)} file(s) to {dest}", GOOD), "Downloading")

    def _r2_copy_key(self):
        sel = self.r2_files.selection()
        if sel:
            self._copy(self._r2_items[sel[0]]["key"])

    def _r2_delete(self):
        items = self._r2_sel_files()
        if not items:
            return
        b = self._r2_bucket
        names = "\n".join(o["key"] for o in items[:20]) + (f"\n...and {len(items) - 20} more" if len(items) > 20 else "")
        if not self.confirm(f"DELETE {len(items)} file(s) from R2 bucket '{b}'?\n\n{names}\n\nThis can't be undone.",
                            "Delete from R2", danger=True):
            return

        def work():
            r2 = self.engine.r2()
            for o in items:
                r2.delete(b, o["key"])
            self.db.log("r2", f"Deleted {len(items)} file(s) from {b}", names)
        self._bg(work, lambda x: self._r2_list(), "Deleting")

    def _r2_sync_dialog(self):
        if not self._r2_need_bucket():
            return
        folder = filedialog.askdirectory(title="Which folder should I upload (sync) to R2?")
        if not folder:
            return
        b = self._r2_bucket
        w = self._dialog("Upload a folder (one-way sync)", 760, 340)
        prefix = tk.StringVar(value=(self._r2_prefix or "") + os.path.basename(folder.rstrip("/\\")))
        dele = tk.BooleanVar(value=False)
        tk.Frame(w, bg=PANEL, height=self.S(10)).pack()
        self._note(w, f"From: {folder}\nTo: {b}/", width=700, color=FG).pack(anchor="w", padx=self.S(14))
        self.entry_row(w, "Folder in R2", prefix)
        ttk.Checkbutton(w, text="Also DELETE files in R2 that aren't in this folder (off = never deletes)",
                        variable=dele).pack(anchor="w", padx=self.S(14), pady=8)
        self._note(w, "Only new or changed files are uploaded. I show you the plan before anything happens.",
                   width=700).pack(anchor="w", padx=self.S(14))

        def plan():
            pfx, do_del = prefix.get().strip().strip("/"), dele.get()
            w.destroy()

            def work(progress):
                r2 = self.engine.r2()
                pl = sync.plan_sync(r2, b, folder, pfx, delete_remote=do_del)
                ok, warn = self.engine.r2_room_for(pl["upload_bytes"])
                return pl, ok, warn

            def show(r):
                pl, ok, warn = r
                msg = (f"Upload {len(pl['upload'])} new/changed file(s) ({human_si(pl['upload_bytes'])}) to "
                       f"{b}/{pl['prefix']}\n{pl['same']} file(s) are already up to date.")
                if pl["remote_only"] and not do_del:
                    msg += f"\n{pl['remote_only']} file(s) are only in R2 and will be left alone."
                if warn:
                    msg += "\n\n" + warn
                if not ok and not self.cost_ok(warn):
                    return
                if not pl["upload"] and not pl["delete"]:
                    messagebox.showinfo(APP_NAME, "Everything is already up to date.")
                    return
                if not self.confirm(msg):
                    return
                allow_del = False
                if pl["delete"]:
                    allow_del = self.confirm(f"You asked me to also DELETE {len(pl['delete'])} file(s) from R2 that "
                                             "aren't on your PC:\n\n" + "\n".join(pl["delete"][:25]) +
                                             ("\n..." if len(pl["delete"]) > 25 else "") + "\n\nDelete them?",
                                             "Delete from R2", danger=True)

                def run(progress):
                    res = sync.run_sync(self.engine.r2(), pl, progress, allow_delete=allow_del)
                    self.db.log("r2", f"Synced {folder}", f"{res['uploaded']} uploaded, {res['deleted']} deleted, "
                                f"{len(res['errors'])} errors -> {b}/{pl['prefix']}", ok=not res["errors"])
                    return res
                self._bg(run, lambda res: (self._r2_list(), self._show_text(
                    "Sync finished", f"Uploaded {res['uploaded']} file(s), deleted {res['deleted']}.\n\n" +
                    ("\n".join(res["errors"]) or "No errors."))), "Syncing", key="sync")
            self._bg(work, show, "Planning the sync")
        self._dialog_buttons(w, plan, "Show me the plan")

    def r2_backup_dialog(self, folder="", name=""):
        w = self._dialog("Back up a folder to R2", 780, 360)
        v_folder, v_name = tk.StringVar(value=folder), tk.StringVar(value=name)
        v_bucket = tk.StringVar(value=self._r2_bucket or self.db.get("r2.default_bucket", ""))
        tk.Frame(w, bg=PANEL, height=self.S(10)).pack()
        row = tk.Frame(w, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text="Folder", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        ttk.Entry(row, textvariable=v_folder).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", style="Small.TButton",
                   command=lambda: v_folder.set(filedialog.askdirectory(parent=w) or v_folder.get())).pack(side="left",
                                                                                                         padx=4)
        self.entry_row(w, "Backup name", v_name)
        self.entry_row(w, "R2 bucket", v_bucket)
        self._note(w, "I zip the folder and upload it as ONE file: backups/<name>/<date-time>.zip. It never "
                      "overwrites an older backup. (One file = one write, which is kind to the free tier.)",
                   width=720).pack(anchor="w", padx=self.S(14), pady=6)
        sched = tk.BooleanVar(value=False)
        ttk.Checkbutton(w, text="Also do this every night at 3:00", variable=sched).pack(anchor="w", padx=self.S(14))

        def go():
            f, n, b = v_folder.get().strip(), v_name.get().strip() or os.path.basename(v_folder.get().rstrip("/\\")), \
                v_bucket.get().strip()
            if not os.path.isdir(f) or not b:
                messagebox.showinfo(APP_NAME, "Pick a folder and a bucket.", parent=w)
                return
            w.destroy()
            if sched.get():
                self.engine.add_schedule({"name": f"Nightly backup: {n}", "kind": "r2_backup", "every": "daily",
                                          "at_time": "03:00", "params": {"folder": f, "bucket": b, "name": n}})

            def work(progress):
                size = sum(os.path.getsize(os.path.join(r, x)) for r, _, fs in os.walk(f) for x in fs)
                ok, warn = self.engine.r2_room_for(size)
                return ok, warn

            def checked(r):
                ok, warn = r
                if not ok and not self.cost_ok(warn):
                    return
                self._bg(lambda p: self.engine.run_backup(f, b, n, p), lambda r: (
                    self.status(f"Backed up to {r['bucket']}/{r['key']}", GOOD),
                    self._r2_list() if self._r2_bucket == b else None), "Backing up", key="backup")
            self._bg(work, checked, "Checking R2 space")
        self._dialog_buttons(w, go, "Back up now")

    # ================================================================ Pages & Workers
    def _build_pages_page(self):
        c, tools = self.page("pages", "Pages & Workers", "Put a static site on Cloudflare's edge with Pages (free: "
                             "500 deploys a month). Your PC doesn't even need to be on.")
        self.btn(tools, "Refresh", self._refresh_pages, side="right")
        cols = tk.Frame(c, bg=BG)
        cols.pack(fill="both", expand=True)
        left, right = tk.Frame(cols, bg=BG), tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        cd = self.card(left, "Pages projects", fill="both", expand=True)
        box, self.pg_tree = self._tree(cd, [("name", "Project", 220), ("url", "Address", 320)], height=8)
        box.pack(fill="both", expand=True, padx=8)
        self.pg_tree.bind("<<TreeviewSelect>>", lambda e: self._pg_deployments())
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=8, pady=6)
        self.btn(row, "New project", self._pg_new)
        self.btn(row, "Deploy a folder...", self._pg_deploy, "Accent.TButton")
        self.btn(row, "Open site", self._pg_open)
        cd = self.card(left, "Workers (view only)", fill="both", expand=True, pady=(8, 0))
        box, self.wk_tree = self._tree(cd, [("name", "Worker", 300), ("mod", "Changed", 200)], height=5)
        box.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        cd = self.card(right, "Deployments", fill="both", expand=True)
        box, self.dep_tree = self._tree(cd, [("when", "When", 170), ("env", "Env", 90), ("status", "Status", 100),
                                             ("url", "URL", 330)], height=14)
        box.pack(fill="both", expand=True, padx=8)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=8, pady=6)
        self.btn(row, "Roll back to this one", self._pg_rollback, "Danger.TButton")
        self._projects, self._deps = [], []

    def _refresh_pages(self):
        if not (self.engine.account_id and self.db.secret("cf_token")):
            return

        def work():
            cf = self.engine.cf()
            p = cf.pages_projects()
            try:
                w = cf.workers_scripts()
            except Exception:
                w = []
            return p, w

        def done(r):
            self._projects, workers = r
            self.pg_tree.delete(*self.pg_tree.get_children())
            for p in self._projects:
                self.pg_tree.insert("", "end", iid=p["name"], values=(p["name"], f"https://{p.get('subdomain', '')}"))
            self.wk_tree.delete(*self.wk_tree.get_children())
            for w in workers:
                self.wk_tree.insert("", "end", values=(w.get("id"), (w.get("modified_on") or "")[:19].replace("T", " ")))
        self._bg(work, done, "Loading Pages", key="pages")

    def _pg_sel(self):
        sel = self.pg_tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Pick a project first.")
            return None
        return sel[0]

    def _pg_deployments(self):
        sel = self.pg_tree.selection()
        if not sel:
            return
        name = sel[0]

        def done(deps):
            self._deps = deps
            self.dep_tree.delete(*self.dep_tree.get_children())
            for d in deps:
                st = (d.get("latest_stage") or {}).get("status", "")
                self.dep_tree.insert("", "end", iid=d["id"], values=((d.get("created_on") or "")[:19].replace("T", " "),
                                                                     d.get("environment"), st, d.get("url")))
        self._bg(lambda: self.engine.cf().pages_deployments(name), done, "Loading deployments", quiet=True)

    def _pg_new(self):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP_NAME, "Project name (lowercase letters, numbers, dashes). It becomes "
                                                "<name>.pages.dev:", parent=self)
        if not name:
            return
        name = name.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,56}[a-z0-9]", name):
            messagebox.showinfo(APP_NAME, "Use lowercase letters, numbers and dashes.")
            return

        def work():
            r = self.engine.cf().pages_create_project(name)
            self.db.log("pages", f"Created Pages project {name}")
            return r
        self._bg(work, lambda x: self._refresh_pages(), "Creating the project")

    def _pg_deploy(self):
        name = self._pg_sel()
        if not name:
            return
        folder = filedialog.askdirectory(title=f"Which folder should I deploy to {name}?")
        if not folder:
            return
        try:
            files, problems = pagesdeploy.scan(folder)
        except Exception as ex:
            messagebox.showinfo(APP_NAME, str(ex))
            return
        msg = f"Deploy {len(files)} file(s) from\n{folder}\nto the Pages project '{name}' (production)?"
        if problems:
            msg += "\n\nPlease note:\n" + "\n".join(problems[:8])
        msg += "\n\nPages' free plan includes 500 deploys a month."
        if not self.confirm(msg):
            return

        def work(progress):
            r = pagesdeploy.deploy(self.engine.cf(), name, folder, progress=progress)
            self.db.log("pages", f"Deployed {folder} to {name}", f"{r['files']} files, {r['uploaded']} uploaded")
            return r
        self._bg(work, lambda r: (self._pg_deployments(), self._show_text(
            "Deployed", f"Deployed {r['files']} files ({r['uploaded']} new).\n\n{(r['deployment'] or {}).get('url', '')}"
            + ("\n\n" + "\n".join(r["problems"]) if r["problems"] else ""))), "Deploying to Pages", key="deploy")

    def _pg_open(self):
        name = self._pg_sel()
        p = next((x for x in self._projects if x["name"] == name), None)
        if p and p.get("subdomain"):
            self._web(f"https://{p['subdomain']}")

    def _pg_rollback(self):
        name = self._pg_sel()
        sel = self.dep_tree.selection()
        if not name or not sel:
            return
        d = next((x for x in self._deps if x["id"] == sel[0]), None)
        if not self.confirm(f"Roll '{name}' back to the deployment from {(d or {}).get('created_on', '')[:19]}?\n\n"
                            "Visitors will see that version right away.", danger=True):
            return

        def work():
            self.engine.cf().pages_rollback(name, sel[0])
            self.db.log("pages", f"Rolled back {name}", sel[0])
        self._bg(work, lambda x: self._pg_deployments(), "Rolling back")
