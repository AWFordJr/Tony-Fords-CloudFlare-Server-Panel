"""The window. Tkinter, DPI-aware, 1600x900 by default, dark theme with a Cloudflare-style orange accent."""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, APP_TITLE, CREDIT, GITHUB, VERSION, ai, system
from .agreement import AGREEMENT_IS_DRAFT, AGREEMENT_TEXT, AGREEMENT_TITLE, AGREEMENT_VERSION
from .db import DB, now_iso
from .engine import Engine
from .monitor import human_bytes
from .pages_ai import HelperMixin
from .pages_cf import CloudflarePagesMixin
from .pages_host import HostPagesMixin
from .pages_r2 import R2PagesMixin
from .paths import data_dir, resource_path
from .tray import Tray
from .ui_base import (ACCENT, ACCENT_LIGHT, BAD, BG, BLUE, FG, GOOD, LINE, MUTED, PANEL, PANEL2, WARN, UIBase,
                      log_error, make_dpi_aware, open_path)

NAV = (("dashboard", "Dashboard"), ("helper", "AI Helper"), ("setup", "Setup"), ("sites", "Local Sites"),
       ("tunnel", "Tunnel"), ("dns", "DNS"), ("r2", "R2 Storage"), ("pages", "Pages & Workers"),
       ("cache", "Cache & SSL"), ("security", "Security"), ("analytics", "Analytics"), ("monitor", "Monitor & Logs"),
       ("scheduler", "Scheduler"), ("email", "Email Routing"), ("activity", "Activity Log"),
       ("settings", "Settings"), ("about", "About"))


def _takes_arg(fn):
    import inspect
    try:
        return len(inspect.signature(fn).parameters) >= 1
    except (TypeError, ValueError):
        return False


class App(UIBase, HelperMixin, CloudflarePagesMixin, HostPagesMixin, R2PagesMixin, tk.Tk):
    def __init__(self, minimized=False):
        tk.Tk.__init__(self)
        self.withdraw()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.report_callback_exception = self._on_tk_error
        self.db = DB()
        self.q = queue.Queue()
        self.tray = None
        self.engine = Engine(self.db, notify=self.notify)
        self.helper = ai.Helper(self.db, self.engine)
        self._images = {}
        self._busy_jobs = set()
        fam = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
        self.F = lambda size, bold=False: (fam, size, "bold" if bold else "normal")
        self.FM = lambda size: ("Consolas" if sys.platform == "win32" else "DejaVu Sans Mono", size)
        self._setup_window()
        self._style()
        self._style_extra()
        try:
            self.iconbitmap(resource_path(os.path.join("assets", "app.ico")))
        except Exception:
            try:
                self.iconphoto(True, self._img("app_icon.png", 64))
            except Exception:
                pass
        self.header = tk.Frame(self, bg=PANEL)
        self.header.pack(fill="x")
        tk.Frame(self, bg=ACCENT, height=max(2, self.S(3))).pack(fill="x")
        self.statusbar = tk.Label(self, text="", anchor="w", font=self.F(10), fg=MUTED, bg=PANEL, padx=16, pady=4)
        self.statusbar.pack(side="bottom", fill="x")
        mid = tk.Frame(self, bg=BG)
        mid.pack(fill="both", expand=True)
        self.side = tk.Frame(mid, bg=PANEL, width=self.S(210))
        self.side.pack(side="left", fill="y")
        self.side.pack_propagate(False)
        self.body = tk.Frame(mid, bg=BG)
        self.body.pack(side="left", fill="both", expand=True)
        self.pages = {}
        self.current = None
        self._build_header()
        self._build_sidebar()
        for b in (self._build_agreement_page, self._build_dashboard_page, self._build_helper_page,
                  self._build_setup_page, self._build_sites_page, self._build_tunnel_page, self._build_dns_page,
                  self._build_r2_page, self._build_pages_page, self._build_cache_page, self._build_security_page,
                  self._build_analytics_page, self._build_monitor_page, self._build_scheduler_page,
                  self._build_email_page, self._build_activity_page, self._build_settings_page,
                  self._build_about_page):
            b()
        self.show("dashboard" if self.agreed() else "agreement", gated=not self.agreed())
        self.protocol("WM_DELETE_WINDOW", self._close_clicked)
        self._apply_mode(startup=True)
        if self.agreed():
            self.after(600, self._startup_tasks)
        if minimized and self.agreed() and self._start_tray():
            pass
        else:
            self.deiconify()
        self.after(150, self._pump)
        self.after(2000, self._tick)
        self.after(60_000, self._sched_tick)

    # ================================================================ basics
    def _style_extra(self):
        st = ttk.Style(self)
        st.configure("Treeview", rowheight=self.S(28), font=self.F(10))
        st.configure("Treeview.Heading", font=self.F(10, True), padding=self.S(5))
        st.configure("Soft.TButton", font=self.F(10), padding=(self.S(10), self.S(5)))
        st.configure("Danger.TButton", font=self.F(10), padding=(self.S(10), self.S(5)))
        st.configure("Accent.TButton", font=self.F(11, True), padding=(self.S(14), self.S(6)))
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(self.S(14), self.S(6)),
                     font=self.F(10, True))
        st.map("TNotebook.Tab", background=[("selected", PANEL2)], foreground=[("selected", ACCENT_LIGHT)])
        st.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL2, borderwidth=0)
        st.configure("Good.Horizontal.TProgressbar", background=GOOD, troughcolor=PANEL2, borderwidth=0)
        st.configure("Warn.Horizontal.TProgressbar", background=WARN, troughcolor=PANEL2, borderwidth=0)
        st.configure("Bad.Horizontal.TProgressbar", background=BAD, troughcolor=PANEL2, borderwidth=0)

    def _on_tk_error(self, *args):
        log_error("".join(traceback.format_exception(*args)))
        try:
            messagebox.showerror(APP_NAME, f"Something went wrong:\n{args[1]}\n\nDetails were saved to app.log "
                                           "in the app's folder (on this PC only).")
        except Exception:
            pass

    def agreed(self):
        return self.db.get("agreement.version") == AGREEMENT_VERSION

    def status(self, text, color=MUTED):
        self.statusbar.config(text=text, fg=color)

    def _bg(self, fn, on_done=None, what="That", on_error=None, quiet=False, key=None):
        """Run fn in a background thread; deliver the result on the UI thread. fn may take a progress callback."""
        if key and key in self._busy_jobs:
            self.status(f"{what} is already running...", WARN)
            return
        if key:
            self._busy_jobs.add(key)
        self.status(f"{what}...", BLUE)

        def progress(text):
            self.q.put(("progress", None, text))

        def run():
            try:
                res = fn(progress) if _takes_arg(fn) else fn()
                self.q.put(("ok", (on_done, what), res))
            except Exception as ex:
                log_error(f"{what}: {traceback.format_exc()}")
                self.q.put(("err", (what, on_error, quiet), ex))
            finally:
                if key:
                    self._busy_jobs.discard(key)
        threading.Thread(target=run, daemon=True).start()

    def _pump(self):
        try:
            while True:
                kind, cb, val = self.q.get_nowait()
                if kind == "ok":
                    on_done, what = cb
                    self.status(f"{what}: done.", GOOD)
                    if on_done:
                        on_done(val)
                elif kind == "progress":
                    self.status(str(val), BLUE)
                elif kind == "call":
                    cb(*val)
                elif kind == "err":
                    what, on_error, quiet = cb
                    if on_error:
                        on_error(val)
                    if not quiet:
                        self.status(f"{what}: {str(val).splitlines()[0][:200]}", BAD)
                        self._error_box(what, val)
        except queue.Empty:
            pass
        self.after(150, self._pump)

    def _error_box(self, what, ex):
        msg = f"{what} didn't work:\n\n{ex}"
        if self.helper.enabled():
            if messagebox.askyesno(APP_NAME, msg + "\n\nAsk the AI helper to explain this error? "
                                                  "(Only this error message is sent, with secrets hidden.)"):
                self.go_helper("Please explain this error in plain words and tell me how to fix it.",
                               f"{what} failed:\n{ex}")
        else:
            messagebox.showinfo(APP_NAME, msg)

    def confirm(self, text, title="Please confirm", danger=False):
        return messagebox.askyesno(title, text, icon="warning" if danger else "question", parent=self)

    def cost_ok(self, text):
        """Shown before anything that could cost money on Cloudflare."""
        return messagebox.askyesno("Could this cost money?", text + "\n\nI only use Cloudflare's free tier and I "
                                   "never turn on a paid plan. Keep an eye on your Cloudflare billing page.\n\n"
                                   "Continue?", icon="warning", parent=self)

    def notify(self, message, title=APP_NAME):
        """Windows notification (from any thread). Off if the person turned alerts off."""
        if not self.db.get("alerts.on", True):
            return
        if self.tray and self.tray.notify(message, title):
            return
        try:
            self.q.put(("call", lambda m=message: self.status(m, WARN), ()))
        except Exception:
            pass

    def _open(self, path):
        try:
            open_path(path)
        except Exception as ex:
            messagebox.showinfo(APP_NAME, f"I couldn't open it:\n{ex}")

    def _web(self, url):
        import webbrowser
        webbrowser.open(url)

    def _copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status("Copied.", GOOD)

    # ---------------------------------------------------------------- little layout helpers
    def page(self, key, title, subtitle=""):
        f = tk.Frame(self.body, bg=BG)
        self.pages[key] = f
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", padx=self.S(22), pady=(self.S(14), self.S(6)))
        tk.Label(top, text=title, font=self.F(18, True), fg=ACCENT_LIGHT, bg=BG).pack(side="left")
        tools = tk.Frame(top, bg=BG)
        tools.pack(side="right")
        if subtitle:
            sub = tk.Label(top, text=subtitle, font=self.F(10), fg=MUTED, bg=BG, justify="left", anchor="w")
            sub.pack(side="left", padx=self.S(16), fill="x", expand=True)
            self.autowrap(sub)
        content = tk.Frame(f, bg=BG)
        content.pack(fill="both", expand=True, padx=self.S(22), pady=(0, self.S(14)))
        return content, tools

    def card(self, parent, title=None, **pack):
        c = self._card(parent)
        if pack:
            c.pack(**pack)
        if title:
            tk.Label(c, text=title, font=self.F(12, True), fg=ACCENT_LIGHT, bg=PANEL).pack(
                anchor="w", padx=self.S(14), pady=(self.S(10), self.S(4)))
        return c

    def autowrap(self, label, pad=20):
        """Wrap a label's text to whatever width it gets."""
        label.bind("<Configure>", lambda e: label.config(wraplength=max(50, e.width - pad)), add="+")
        return label

    def btn(self, parent, text, cmd, style="Soft.TButton", side="left", **kw):
        b = ttk.Button(parent, text=text, style=style, command=cmd)
        b.pack(side=side, padx=kw.get("padx", 3), pady=kw.get("pady", 3))
        return b

    def entry_row(self, parent, label, var, width=40, show=None, bg=PANEL, hint=""):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", padx=self.S(14), pady=3)
        tk.Label(row, text=label, font=self.F(10), fg=MUTED, bg=bg, width=18, anchor="w").pack(side="left")
        e = ttk.Entry(row, textvariable=var, width=width, show=show or "")
        e.pack(side="left", fill="x", expand=True)
        if hint:
            tk.Label(row, text=hint, font=self.F(9), fg=MUTED, bg=bg).pack(side="left", padx=6)
        return e

    def meter(self, parent, label, bg=PANEL):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", padx=self.S(14), pady=4)
        tk.Label(row, text=label, font=self.F(10), fg=MUTED, bg=bg, width=22, anchor="w").pack(side="left")
        pb = ttk.Progressbar(row, maximum=100, length=self.S(300))
        pb.pack(side="left", fill="x", expand=True)
        txt = tk.Label(row, text="", font=self.F(10), fg=FG, bg=bg, width=34, anchor="w")
        txt.pack(side="left", padx=8)

        def set_(pct, text):
            pct = max(0.0, min(100.0, float(pct or 0)))
            pb.configure(value=pct, style=("Bad" if pct >= 90 else "Warn" if pct >= 70 else "Good")
                         + ".Horizontal.TProgressbar")
            txt.config(text=text)
        return set_

    def chart(self, cv, series, labels=(), colors=(ACCENT, BLUE, BAD), kind="line", fmt=lambda v: f"{v:,.0f}",
              names=()):
        """Draws a simple line/bar chart on a Tk canvas. series = [[values...], ...]."""
        cv.delete("all")
        cv.update_idletasks()
        w, h = max(cv.winfo_width(), 200), max(cv.winfo_height(), 120)
        pl, pr, pt, pb = self.S(64), self.S(14), self.S(14), self.S(26)
        vals = [v for s in series for v in s] or [0]
        top = max(vals) or 1
        cv.create_line(pl, h - pb, w - pr, h - pb, fill=LINE)
        for i in range(5):
            y = h - pb - (h - pt - pb) * i / 4
            cv.create_line(pl, y, w - pr, y, fill="#2b2742")
            cv.create_text(pl - 6, y, text=fmt(top * i / 4), anchor="e", fill=MUTED, font=self.F(8))
        n = max((len(s) for s in series), default=0)
        if n == 0:
            cv.create_text(w / 2, h / 2, text="No data yet", fill=MUTED, font=self.F(11))
            return
        step = (w - pl - pr) / max(1, n - (0 if kind == "bar" else 1))
        for si, s in enumerate(series):
            col = colors[si % len(colors)]
            if kind == "bar":
                bw = step / (len(series) + 1)
                for i, v in enumerate(s):
                    x = pl + i * step + si * bw + bw / 2
                    y = h - pb - (h - pt - pb) * v / top
                    cv.create_rectangle(x, y, x + bw * 0.9, h - pb, fill=col, outline="")
            else:
                pts = []
                for i, v in enumerate(s):
                    pts += [pl + i * step, h - pb - (h - pt - pb) * v / top]
                if len(pts) >= 4:
                    cv.create_line(*pts, fill=col, width=max(2, self.S(2)), smooth=False)
                elif pts:
                    cv.create_oval(pts[0] - 3, pts[1] - 3, pts[0] + 3, pts[1] + 3, fill=col, outline="")
        if labels:
            every = max(1, len(labels) // 8)
            for i, lab in enumerate(labels):
                if i % every == 0:
                    x = pl + i * step + (step / 2 if kind == "bar" else 0)
                    cv.create_text(x, h - pb + 12, text=lab, fill=MUTED, font=self.F(8))
        for i, nm in enumerate(names):
            cv.create_rectangle(pl + 10 + i * 140, pt, pl + 22 + i * 140, pt + 12, fill=colors[i % len(colors)],
                                outline="")
            cv.create_text(pl + 28 + i * 140, pt + 6, text=nm, anchor="w", fill=FG, font=self.F(9))

    # ================================================================ header / sidebar
    def _build_header(self):
        try:
            tk.Label(self.header, image=self._img("header_banner.png", height=124), bg=PANEL, bd=0).pack(
                side="left", padx=(self.S(12), self.S(8)), pady=self.S(6))
        except Exception:
            tk.Label(self.header, text=APP_TITLE, font=self.F(20, True), fg=FG, bg=PANEL).pack(side="left", padx=18)
        if AGREEMENT_IS_DRAFT:
            tk.Label(self.header, text="DRAFT", font=self.F(10, True), fg="#1a1530", bg=WARN, padx=8).pack(
                side="right", padx=(0, self.S(14)))
        chips = tk.Frame(self.header, bg=PANEL)
        chips.pack(side="right", padx=self.S(10))
        self.chip = {}
        for key, label in (("mode", "Mode"), ("tunnel", "Tunnel"), ("sites", "Sites"), ("ai", "AI today"),
                           ("pc", "This PC")):
            box = tk.Frame(chips, bg=PANEL2, padx=self.S(12), pady=self.S(6))
            box.pack(side="left", padx=4)
            tk.Label(box, text=label, font=self.F(9), fg=MUTED, bg=PANEL2).pack(anchor="w")
            v = tk.Label(box, text="...", font=self.F(11, True), fg=FG, bg=PANEL2)
            v.pack(anchor="w")
            self.chip[key] = v

    def _build_sidebar(self):
        self.nav_buttons = {}
        tk.Frame(self.side, bg=PANEL, height=self.S(8)).pack()
        for key, label in NAV:
            b = tk.Button(self.side, text=label, anchor="w", font=self.F(11, True), fg=MUTED, bg=PANEL, bd=0,
                          highlightthickness=0, disabledforeground="#5d587a",
                          activebackground=PANEL2, activeforeground=FG, relief="flat", padx=self.S(18),
                          pady=self.S(5), cursor="hand2", command=lambda k=key: self.show(k))
            b.pack(fill="x")
            self.nav_buttons[key] = b

    def show(self, key, gated=False):
        if not gated and not self.agreed():
            key, gated = "agreement", True
        for f in self.pages.values():
            f.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.current = key
        for k, b in self.nav_buttons.items():
            on = k == key
            b.configure(bg=PANEL2 if on else PANEL, fg=ACCENT_LIGHT if on else MUTED,
                        state=("disabled" if gated else "normal"))
        refresh = getattr(self, "_refresh_" + key, None)
        if refresh:
            try:
                refresh()
            except Exception as ex:
                log_error(f"refresh {key}: {traceback.format_exc()}")
                self.status(f"Couldn't refresh: {ex}", BAD)

    # ================================================================ timers
    def _tick(self):
        try:
            m = self.engine.monitor.sample()
            self._last_sample = m
            now = time.time()
            if now - getattr(self, "_last_metric", 0) >= 60 and m.get("ok"):
                self._last_metric = now
                self.db.add_metric(m["cpu"], m["ram"], m["disk"], m["sent_rate"], m["recv_rate"])
            self._refresh_chips(m)
            if self.current == "monitor":
                self._monitor_live(m)
            if self.current == "dashboard":
                self._dash_live(m)
        except Exception:
            log_error(traceback.format_exc())
        self.after(5000, self._tick)

    def _refresh_chips(self, m=None):
        mode = self.db.get("mode", "side")
        self.chip["mode"].config(text="Dedicated" if mode == "dedicated" else "Side service")
        t = self.engine.tunnel
        svc = getattr(self, "_svc_state", None)
        if t.running():
            self.chip["tunnel"].config(text="Running", fg=GOOD)
        elif svc == "running":
            self.chip["tunnel"].config(text="Service", fg=GOOD)
        elif self.db.get("tunnel.id"):
            self.chip["tunnel"].config(text="Stopped", fg=WARN)
        else:
            self.chip["tunnel"].config(text="Not set up", fg=MUTED)
        sites = self.db.sites()
        up = sum(1 for s in sites if self.engine.sites.running(s["id"]))
        self.chip["sites"].config(text=f"{up} of {len(sites)} up", fg=GOOD if up else MUTED)
        if self.helper.enabled():
            used = float(self.db.ai_usage()["neurons"])
            self.chip["ai"].config(text=f"{used:,.0f} / {self.helper.cap():,}",
                                   fg=BAD if used > 0.9 * self.helper.cap() else FG)
        else:
            self.chip["ai"].config(text="Off", fg=MUTED)
        if m and m.get("ok"):
            self.chip["pc"].config(text=f"CPU {m['cpu']:.0f}%  RAM {m['ram']:.0f}%")

    def _sched_tick(self):
        if self.agreed():
            def work():
                return self.engine.run_due()

            def done(ran):
                for name, ok, res in ran or []:
                    self.status(f"Scheduled job '{name}': {'done' if ok else 'FAILED'}", GOOD if ok else BAD)
                    if not ok:
                        self.notify(f"Scheduled job '{name}' failed: {str(res)[:150]}", "Scheduler")
                if self.current == "scheduler":
                    self._refresh_scheduler()
            self._bg(lambda: work(), done, "Scheduler", quiet=True, key="scheduler")
            every = int(self.db.get("health.every_min", 2) or 2)
            if time.time() - getattr(self, "_last_health", 0) >= every * 60:
                self._last_health = time.time()
                if any(s["autostart"] or self.engine.sites.running(s["id"]) for s in self.db.sites()) \
                        or self.engine.tunnel.want:
                    self._bg(lambda: self.engine.health_check(), None, "Health check", quiet=True, key="health")

                def svc():
                    from . import cloudflared
                    self._svc_state = cloudflared.service_state()
                threading.Thread(target=svc, daemon=True).start()
        self.after(60_000, self._sched_tick)

    def _startup_tasks(self):
        started = self.engine.autostart_sites()
        if started:
            self.status("Started: " + ", ".join(started), GOOD)
        if self.db.get("tunnel.autostart") and self.db.secret("tunnel_token"):
            try:
                self.engine.tunnel_start()
            except Exception as ex:
                self.status(f"Tunnel didn't start: {ex}", BAD)
        if self.db.get("tray.on", True):
            self._start_tray()
        self._refresh_chips()

    # ================================================================ tray / closing / modes
    def _start_tray(self):
        if self.tray is not None:
            return self.tray.ok
        if not self.db.get("tray.on", True):
            return False
        self.tray = Tray(resource_path(os.path.join("assets", "app.ico")), APP_TITLE,
                         on_open=lambda: self.q.put(("call", self._restore, ())),
                         on_quit=lambda: self.q.put(("call", self._quit, (True,))),
                         extra=[("Run a health check", lambda: self.q.put(("call", self._tray_health, ())))])
        return self.tray.ok

    def _tray_health(self):
        self._bg(lambda: self.engine.health_check(), lambda t: self.notify(t[:240], "Health check"), "Health check")

    def _restore(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass

    def _close_clicked(self):
        if self.agreed() and self.db.get("tray.close_to_tray", True) and self._start_tray():
            self.withdraw()
            if not self.db.get("tray.told", False):
                self.db.set("tray.told", True)
                self.notify("I'm still running in the tray, so your sites stay online. Right-click the icon to quit.")
            return
        self._quit()

    def _quit(self, from_tray=False):
        running = [s["name"] for s in self.db.sites() if self.engine.sites.running(s["id"])]
        if (running or self.engine.tunnel.running()) and not from_tray:
            if not self.confirm("Quitting stops your local sites" + (" and the tunnel" if self.engine.tunnel.running()
                                                                    else "") + ".\n\nQuit anyway?"):
                return
        try:
            self.engine.sites.stop_all()
            self.engine.tunnel.stop()
            system.keep_awake(False)
        except Exception:
            pass
        if self.tray:
            self.tray.stop()
        self.db.close()
        self.destroy()

    def _apply_mode(self, startup=False):
        mode = self.db.get("mode", "side")
        system.keep_awake(mode == "dedicated" and bool(self.db.get("dedicated.keep_awake", True)))
        system.quiet_priority(mode == "side" and bool(self.db.get("side.low_priority", True)))
        if not startup:
            self.db.log("settings", f"Mode: {mode}")
        self._refresh_chips()

    # ================================================================ agreement
    def _build_agreement_page(self):
        f = tk.Frame(self.body, bg=BG)
        self.pages["agreement"] = f
        wrap = self._card(f)
        wrap.pack(fill="both", expand=True, padx=self.S(40), pady=self.S(16))
        tk.Label(wrap, text=AGREEMENT_TITLE, font=self.F(20, True), fg=ACCENT_LIGHT, bg=PANEL).pack(
            anchor="w", padx=self.S(28), pady=(self.S(16), 4))
        if AGREEMENT_IS_DRAFT:
            tk.Label(wrap, text="DRAFT wording. Not final until I approve it.", font=self.F(12, True), fg="#1a1530",
                     bg=WARN, padx=12, pady=4).pack(anchor="w", padx=self.S(28), pady=(0, 8))
        btns = tk.Frame(wrap, bg=PANEL)
        btns.pack(side="bottom", fill="x", padx=self.S(28), pady=(8, self.S(16)))
        self.agree_accept = ttk.Button(btns, text="I Agree", style="Accent.TButton", command=self._accept)
        self.agree_accept.pack(side="right")
        self.agree_decline = ttk.Button(btns, text="Decline (close the app)", style="Soft.TButton",
                                        command=self.destroy)
        self.agree_decline.pack(side="right", padx=12)
        self.agree_note = tk.Label(btns, text="", font=self.F(11), fg=GOOD, bg=PANEL)
        self.agree_note.pack(side="left")
        box, t = self._text(wrap, spacing1=2, spacing3=4)
        box.pack(fill="both", expand=True, padx=self.S(28), pady=6)
        t.insert("1.0", AGREEMENT_TEXT)
        t.config(state="disabled")

    def _refresh_agreement(self):
        if self.agreed():
            self.agree_accept.pack_forget()
            self.agree_decline.pack_forget()
            self.agree_note.config(text="You agreed to this on " + str(self.db.get("agreement.at", "")) + ".")

    def _accept(self):
        self.db.set("agreement.version", AGREEMENT_VERSION)
        self.db.set("agreement.at", now_iso())
        self.db.log("app", "Agreed to the user agreement", AGREEMENT_VERSION)
        self.show("setup" if not self.db.secret("cf_token") else "dashboard")
        self.after(300, self._startup_tasks)

    # ================================================================ dashboard
    def _build_dashboard_page(self):
        c, tools = self.page("dashboard", "Dashboard", "Everything at a glance. Your sites run on this PC; "
                             "Cloudflare carries them to the internet with no open ports and your home IP hidden.")
        self.btn(tools, "Run a health check", self._dash_health, "Accent.TButton", side="right")
        self.btn(tools, "Ask the helper what to do next", lambda: self.go_helper(
            "Look at my panel summary and tell me the next 3 things I should set up or fix.", ""), side="right")
        grid = tk.Frame(c, bg=BG)
        grid.pack(fill="both", expand=True)
        for i in range(3):
            grid.columnconfigure(i, weight=1, uniform="d")
        grid.rowconfigure(0, weight=1)
        grid.rowconfigure(1, weight=1)
        self.dash = {}
        specs = [("start", "Getting started", 0, 0), ("hosting", "Hosting", 0, 1), ("pc", "This PC", 0, 2),
                 ("storage", "R2 storage & backups", 1, 0), ("ai", "AI helper (Workers AI free tier)", 1, 1),
                 ("recent", "Recent activity", 1, 2)]
        for key, title, r, col in specs:
            cd = self.card(grid, title)
            cd.grid(row=r, column=col, sticky="nsew", padx=5, pady=5)
            self.dash[key] = cd
        # getting started checklist
        self.dash_steps = tk.Frame(self.dash["start"], bg=PANEL)
        self.dash_steps.pack(fill="both", expand=True, padx=self.S(14))
        # hosting
        self.dash_host = tk.Label(self.dash["hosting"], text="", justify="left", anchor="nw", font=self.F(11),
                                  fg=FG, bg=PANEL, wraplength=self.S(400))
        self.dash_host.pack(fill="both", expand=True, padx=self.S(14))
        self.autowrap(self.dash_host)
        row = tk.Frame(self.dash["hosting"], bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=self.S(8))
        self.btn(row, "Sites", lambda: self.show("sites"))
        self.btn(row, "Tunnel", lambda: self.show("tunnel"))
        self.btn(row, "Start everything", self._dash_start_all, "Accent.TButton")
        # PC
        self.dash_cpu = self.meter(self.dash["pc"], "CPU")
        self.dash_ram = self.meter(self.dash["pc"], "Memory")
        self.dash_disk = self.meter(self.dash["pc"], "Disk (system drive)")
        self.dash_net = tk.Label(self.dash["pc"], text="", font=self.F(10), fg=MUTED, bg=PANEL)
        self.dash_net.pack(anchor="w", padx=self.S(14), pady=4)
        # storage
        self.dash_r2 = tk.Label(self.dash["storage"], text="", justify="left", anchor="nw", font=self.F(11), fg=FG,
                                bg=PANEL, wraplength=self.S(400))
        self.dash_r2.pack(fill="both", expand=True, padx=self.S(14))
        self.autowrap(self.dash_r2)
        row = tk.Frame(self.dash["storage"], bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=self.S(8))
        self.btn(row, "R2 Storage", lambda: self.show("r2"))
        self.btn(row, "Scheduler", lambda: self.show("scheduler"))
        # AI
        self.dash_ai = tk.Label(self.dash["ai"], text="", justify="left", anchor="nw", font=self.F(11), fg=FG, bg=PANEL,
                                wraplength=self.S(400))
        self.dash_ai.pack(fill="both", expand=True, padx=self.S(14))
        self.autowrap(self.dash_ai)
        row = tk.Frame(self.dash["ai"], bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=self.S(8))
        self.btn(row, "Open the helper", lambda: self.show("helper"), "Accent.TButton")
        self.btn(row, "Summarize the last 24 hours", lambda: self.go_helper(
            "Summarize what happened on my server in the last 24 hours, and flag anything I should fix.",
            self._activity_text(24), send=False))
        # recent
        self.dash_recent = tk.Text(self.dash["recent"], font=self.F(9), bg=PANEL, fg=FG, relief="flat", height=8,
                                   wrap="word", padx=self.S(12))
        self.dash_recent.pack(fill="both", expand=True, padx=4, pady=(0, 8))

    def _activity_text(self, hours=24):
        from datetime import datetime, timedelta
        since = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        rows = [r for r in self.db.activity(400) if r["at"] >= since]
        return "\n".join(f"{r['at']} [{r['area']}] {'FAILED ' if not r['ok'] else ''}{r['action']}"
                         + (f": {r['detail'][:160]}" if r["detail"] else "") for r in reversed(rows)) or "(nothing)"

    def _refresh_dashboard(self):
        for w in self.dash_steps.winfo_children():
            w.destroy()
        steps = [("Agree to the agreement", self.agreed(), "about"),
                 ("Add your Cloudflare token", bool(self.db.secret("cf_token")), "setup"),
                 ("Pick your account and website", bool(self.engine.account_id and self.engine.zone_id), "setup"),
                 ("Add a local site", bool(self.db.sites()), "sites"),
                 ("Download cloudflared", self._cfd_installed(), "tunnel"),
                 ("Create a tunnel and a hostname", bool(self.db.get("tunnel.routes")), "tunnel"),
                 ("Add R2 keys for storage", bool(self.db.secret("r2_access_key")), "setup"),
                 ("Schedule a backup", any(s["kind"] == "r2_backup" for s in self.db.schedules()), "scheduler")]
        for label, done, page in steps:
            r = tk.Frame(self.dash_steps, bg=PANEL)
            r.pack(fill="x", pady=1)
            tk.Label(r, text="✓" if done else "○", font=self.F(12, True), fg=GOOD if done else MUTED, bg=PANEL,
                     width=2).pack(side="left")
            lb = tk.Label(r, text=label, font=self.F(11), fg=FG if not done else MUTED, bg=PANEL, cursor="hand2")
            lb.pack(side="left")
            lb.bind("<Button-1>", lambda e, p=page: self.show(p))
        sites = self.db.sites()
        lines = []
        for s in sites:
            up = self.engine.sites.running(s["id"])
            lines.append(f"{'●' if up else '○'} {s['name']}  ({s['kind']}, 127.0.0.1:{s['port']})"
                         + (f"  →  {s['hostname']}" if s["hostname"] else ""))
        t = self.engine.tunnel_info()
        lines.append("")
        lines.append(f"Tunnel: {t['name'] or 'not set up'}" + ("  (running here)" if self.engine.tunnel.running() else ""))
        for r in t["routes"]:
            lines.append(f"   https://{r['hostname']}  →  {r['service']}")
        self.dash_host.config(text="\n".join(lines) if sites or t["name"] else
                              "No sites yet. Add one on the Local Sites page, then create a tunnel.")
        bk = self.db.backups(3)
        r2txt = [f"Default bucket: {self.db.get('r2.default_bucket') or 'not picked'}"]
        for b in bk:
            r2txt.append(f"{'✓' if b['ok'] else '✗'} {b['at']}  {b['prefix'] or b['note'][:40]}")
        jobs = [s for s in self.db.schedules() if s["kind"] == "r2_backup" and s["enabled"]]
        r2txt.append(f"Scheduled backups: {len(jobs)}" + (f" (next {min(j['next_run'] or '' for j in jobs)})" if jobs else ""))
        self.dash_r2.config(text="\n".join(r2txt))
        if self.helper.enabled():
            self.dash_ai.config(text=f"On, using {ai.MODELS[self.helper.model()][2]}.\n"
                                     f"{float(self.db.ai_usage()['neurons']):,.0f} of {self.helper.cap():,} neurons used "
                                     f"today (free: 10,000 a day, resets 00:00 UTC). I stop before your cap.\n\n"
                                     "Ask questions, explain errors, read logs, draft firewall rules or set up "
                                     "backups. Every change waits for your one-click OK.")
        else:
            self.dash_ai.config(text="The helper is off. Turn it on in Settings.")
        self.dash_recent.config(state="normal")
        self.dash_recent.delete("1.0", "end")
        for r in self.db.activity(30):
            self.dash_recent.insert("end", f"{r['at'][5:16]}  {'✗ ' if not r['ok'] else ''}{r['action']}\n")
        self.dash_recent.config(state="disabled")
        self._dash_live(getattr(self, "_last_sample", None) or self.engine.monitor.sample())

    def _dash_live(self, m):
        if not m or not m.get("ok"):
            return
        self.dash_cpu(m["cpu"], f"{m['cpu']:.0f}%")
        self.dash_ram(m["ram"], f"{m['ram']:.0f}%  ({human_bytes(m['ram_used'])} of {human_bytes(m['ram_total'])})")
        self.dash_disk(m["disk"], f"{m['disk']:.0f}%  ({human_bytes(m['disk_free'])} free)")
        self.dash_net.config(text=f"Network: ↑ {human_bytes(m['sent_rate'])}/s   ↓ {human_bytes(m['recv_rate'])}/s")

    def _cfd_installed(self):
        from . import cloudflared
        return cloudflared.installed()

    def _dash_health(self):
        self._bg(lambda: self.engine.health_check(), lambda t: (self._show_text("Health check", t),
                                                                self._refresh_dashboard()), "Health check")

    def _dash_start_all(self):
        def work():
            msgs = []
            for s in self.db.sites():
                if not self.engine.sites.running(s["id"]):
                    try:
                        self.engine.site_start(s)
                        msgs.append(f"Started {s['name']}")
                    except Exception as ex:
                        msgs.append(f"{s['name']}: {ex}")
            if self.db.secret("tunnel_token") and not self.engine.tunnel.running() and self._cfd_installed():
                try:
                    self.engine.tunnel_start()
                    msgs.append("Started the tunnel")
                except Exception as ex:
                    msgs.append(f"Tunnel: {ex}")
            return "\n".join(msgs) or "Everything was already running."
        self._bg(work, lambda t: (self.status(t.replace("\n", " · "), GOOD), self._refresh_dashboard()),
                 "Starting everything")

    # ================================================================ settings
    def _build_settings_page(self):
        c, tools = self.page("settings", "Settings", "How the panel runs on this PC, the AI helper, and your settings file.")
        outer, inner, _ = self._scrollable(c)
        outer.pack(fill="both", expand=True)
        cols = tk.Frame(inner, bg=BG)
        cols.pack(fill="both", expand=True)
        left, right = tk.Frame(cols, bg=BG), tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        cd = self.card(left, "How should it run?", fill="x", pady=5)
        self.v_mode = tk.StringVar(value=self.db.get("mode", "side"))
        for val, text, note in (("side", "Quiet side service",
                                 "Runs in the tray at low priority, so your PC still feels like yours. Great for a "
                                 "personal site or a few files."),
                                ("dedicated", "Dedicated server",
                                 "For a PC that's mainly a server: keeps Windows awake, starts everything with Windows, "
                                 "and the tunnel can run as a Windows service even when nobody is signed in.")):
            ttk.Radiobutton(cd, text=text, value=val, variable=self.v_mode, command=self._mode_changed).pack(
                anchor="w", padx=self.S(14), pady=(6, 0))
            self._note(cd, note, width=620).pack(anchor="w", padx=self.S(40))
        self.v_set = {}
        for key, label, default in (("dedicated.keep_awake", "Dedicated mode: keep Windows awake", True),
                                    ("side.low_priority", "Side mode: run at low priority", True),
                                    ("tray.on", "Show a tray icon (with Windows notifications)", True),
                                    ("tray.close_to_tray", "Closing the window keeps sites running in the tray", True),
                                    ("alerts.on", "Notify me when a site or the tunnel goes down or comes back", True),
                                    ("tunnel.autostart", "Start the tunnel when the panel starts", False),
                                    ("tunnel.auto_restart", "Restart the tunnel if it stops by itself", True)):
            v = tk.BooleanVar(value=bool(self.db.get(key, default)))
            self.v_set[key] = v
            ttk.Checkbutton(cd, text=label, variable=v, command=lambda k=key: self._toggle_setting(k)).pack(
                anchor="w", padx=self.S(14), pady=2)
        self.v_startup = tk.BooleanVar(value=system.startup_enabled())
        ttk.Checkbutton(cd, text="Start with Windows (minimized to the tray). Off until you turn it on.",
                        variable=self.v_startup, command=self._toggle_startup).pack(anchor="w", padx=self.S(14), pady=2)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=(4, 12))
        tk.Label(row, text="Health check every (minutes):", font=self.F(10), fg=MUTED, bg=PANEL).pack(side="left")
        self.v_health_every = tk.StringVar(value=str(self.db.get("health.every_min", 2)))
        sp = ttk.Spinbox(row, from_=1, to=60, width=5, textvariable=self.v_health_every,
                         command=lambda: self.db.set("health.every_min", int(self.v_health_every.get() or 2)))
        sp.pack(side="left", padx=6)

        cd = self.card(left, "Your settings file (no secrets)", fill="x", pady=5)
        self._note(cd, "Export saves settings, sites and schedules to a .json file. Your token, R2 keys and tunnel "
                       "token are NEVER included. Imported schedules start paused.", width=620).pack(
            anchor="w", padx=self.S(14))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=self.S(10))
        self.btn(row, "Export settings...", self._export_settings)
        self.btn(row, "Import settings...", self._import_settings)
        self.btn(row, "Back up the panel database", lambda: (self.status("Saved " + self.db.backup("manual"), GOOD)))
        self.btn(row, "Open the app's folder", lambda: self._open(data_dir()))

        cd = self.card(right, "AI helper (Cloudflare Workers AI, free tier)", fill="x", pady=5)
        self.v_ai_on = tk.BooleanVar(value=self.helper.enabled())
        ttk.Checkbutton(cd, text="Turn on the AI helper", variable=self.v_ai_on, command=self._ai_settings).pack(
            anchor="w", padx=self.S(14), pady=2)
        self.v_ai_summary = tk.BooleanVar(value=self.helper.include_summary())
        ttk.Checkbutton(cd, text="Include a short panel summary (names, ports, statuses; never secrets)",
                        variable=self.v_ai_summary, command=self._ai_settings).pack(anchor="w", padx=self.S(14), pady=2)
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=4)
        tk.Label(row, text="Model:", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(side="left")
        self.v_ai_model = tk.StringVar(value=ai.MODELS[self.helper.model()][2])
        cb = ttk.Combobox(row, state="readonly", width=46, textvariable=self.v_ai_model,
                          values=[v[2] for v in ai.MODELS.values()])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._ai_settings())
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(14), pady=4)
        tk.Label(row, text="Daily cap (neurons):", font=self.F(10), fg=MUTED, bg=PANEL, width=18, anchor="w").pack(
            side="left")
        self.v_ai_cap = tk.StringVar(value=str(self.helper.cap()))
        ttk.Spinbox(row, from_=100, to=10000, increment=500, width=8, textvariable=self.v_ai_cap,
                    command=self._ai_settings).pack(side="left")
        tk.Label(row, text="max 10,000 (the free daily allowance). I stop before this.", font=self.F(9), fg=MUTED,
                 bg=PANEL).pack(side="left", padx=8)
        self._note(cd, "The helper uses your own token and account (it needs the 'Workers AI: Read' permission). It "
                       "sends only your messages and what you pick. Tokens, keys and IP addresses are hidden first. "
                       "It never changes anything without your click.", width=620).pack(anchor="w", padx=self.S(14),
                                                                                          pady=(4, 12))

        cd = self.card(right, "Privacy", fill="x", pady=5)
        self._note(cd, "No stats, no crash reports, nothing sent to me. The app talks only to Cloudflare (your token), "
                       "R2 (your keys), Cloudflare's official GitHub for cloudflared, and my GitHub when you check for "
                       "updates. Secrets are encrypted with Windows DPAPI for your Windows user.\n\nSaved secrets: ",
                   width=620).pack(anchor="w", padx=self.S(14))
        self.set_secrets_lbl = tk.Label(cd, text="", font=self.F(10), fg=FG, bg=PANEL, justify="left")
        self.set_secrets_lbl.pack(anchor="w", padx=self.S(14))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(10), pady=self.S(10))
        self.btn(row, "Forget all secrets on this PC", self._forget_secrets, "Danger.TButton")

    def _refresh_settings(self):
        names = self.db.secret_names()
        from .secretstore import is_protected
        rows = self.db.rows("SELECT name, value FROM secrets")
        prot = all(is_protected(r["value"]) for r in rows) if rows else True
        self.set_secrets_lbl.config(text=(", ".join(names) or "none") +
                                    ("" if prot or not rows else "\n(Not on Windows: stored without DPAPI on this dev box.)"))

    def _mode_changed(self):
        mode = self.v_mode.get()
        self.db.set("mode", mode)
        if mode == "dedicated" and sys.platform == "win32" and not system.startup_enabled():
            if self.confirm("Dedicated server mode works best when the panel starts with Windows.\n\nTurn on "
                            "'Start with Windows' now?"):
                self.v_startup.set(True)
                self._toggle_startup()
        self._apply_mode()

    def _toggle_setting(self, key):
        self.db.set(key, bool(self.v_set[key].get()))
        if key in ("dedicated.keep_awake", "side.low_priority"):
            self._apply_mode()
        if key == "tray.on" and self.v_set[key].get():
            self._start_tray()

    def _toggle_startup(self):
        try:
            system.set_startup(self.v_startup.get())
            self.db.log("settings", "Start with Windows: " + ("on" if self.v_startup.get() else "off"))
        except Exception as ex:
            self.v_startup.set(False)
            messagebox.showinfo(APP_NAME, str(ex))

    def _ai_settings(self):
        self.db.set("ai.enabled", bool(self.v_ai_on.get()))
        self.db.set("ai.include_summary", bool(self.v_ai_summary.get()))
        for k, v in ai.MODELS.items():
            if v[2] == self.v_ai_model.get():
                self.db.set("ai.model", k)
        try:
            self.db.set("ai.daily_cap", max(100, min(10000, int(self.v_ai_cap.get()))))
        except ValueError:
            pass
        self._refresh_chips()

    def _export_settings(self):
        p = filedialog.asksaveasfilename(title="Export settings", defaultextension=".json",
                                         initialfile=f"cloudflare-server-panel-settings-{time.strftime('%Y%m%d')}.json",
                                         filetypes=[("Settings file", "*.json")])
        if not p:
            return
        with open(p, "w", encoding="utf-8") as f:
            json.dump(self.db.export_settings(), f, indent=2)
        self.db.log("settings", "Exported settings (no secrets)", p)
        self.status(f"Saved {p}", GOOD)

    def _import_settings(self):
        p = filedialog.askopenfilename(title="Import settings", filetypes=[("Settings file", "*.json")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            if not self.confirm("Import these settings? I'll back up the panel database first. Sites and schedules "
                                "with the same names are kept; imported schedules start paused."):
                return
            n = self.db.import_settings(data)
            messagebox.showinfo(APP_NAME, f"Imported {n} items.")
            self.show(self.current)
        except Exception as ex:
            messagebox.showinfo(APP_NAME, f"I couldn't import that file:\n{ex}")

    def _forget_secrets(self):
        if not self.confirm("Forget your Cloudflare token, R2 keys and tunnel token on this PC?\n\nThis doesn't "
                            "delete anything at Cloudflare. You can paste them again in Setup.", danger=True):
            return
        for n in self.db.secret_names():
            self.db.set_secret(n, "")
        self.db.log("settings", "Forgot all saved secrets")
        self._refresh_settings()

    # ================================================================ about / credits
    def _build_about_page(self):
        c, tools = self.page("about", "About")
        self.btn(tools, "Agreement", lambda: self.show("agreement", gated=not self.agreed()), side="right")
        self.btn(tools, "Credits & licenses", self._show_credits, side="right")
        wrap = tk.Frame(c, bg=BG)
        wrap.pack(fill="both", expand=True)
        try:
            tk.Label(wrap, image=self._img("brand_card.png", height=560), bg=BG).pack(side="left", padx=self.S(10))
        except Exception:
            pass
        info = self.card(wrap)
        info.pack(side="left", fill="both", expand=True, padx=self.S(16))
        tk.Label(info, text=APP_TITLE, font=self.F(20, True), fg=ACCENT_LIGHT, bg=PANEL).pack(
            anchor="w", padx=self.S(20), pady=(self.S(18), 2))
        tk.Label(info, text=f"Version {VERSION}" + ("  (DRAFT preview)" if AGREEMENT_IS_DRAFT else ""),
                 font=self.F(11), fg=MUTED, bg=PANEL).pack(anchor="w", padx=self.S(20))
        tk.Label(info, text=CREDIT, font=self.F(13, True), fg=FG, bg=PANEL).pack(anchor="w", padx=self.S(20),
                                                                                pady=(10, 6))
        self._note(info, "I made this free app so you can host websites, apps and files from your own Windows PC, "
                         "with Cloudflare as the base of operations: no open router ports, your home IP stays hidden, "
                         "and R2 holds your files and backups. It sticks to Cloudflare's free tiers and warns you "
                         "before anything that could cost money.\n\n"
                         "Free to use and free to share, exactly as it is, including at a business. No modifications, "
                         "no profit, not for paid content. Not open source.\n\n"
                         "I'm not connected to or endorsed by Cloudflare. Cloudflare is a trademark of its owner.\n\n"
                         "No stats, no tracking, nothing sent to me.", width=760, size=11, color=FG).pack(
            anchor="w", padx=self.S(20))
        row = tk.Frame(info, bg=PANEL)
        row.pack(anchor="w", padx=self.S(16), pady=self.S(16))
        self.btn(row, "My GitHub", lambda: self._web(GITHUB))
        self.btn(row, "Check for updates", lambda: self._bg(lambda: self.engine.check_updates(),
                                                            lambda u: self._show_text("Updates", u["summary"]),
                                                            "Checking for updates"))

    def _show_credits(self):
        try:
            with open(resource_path("CREDITS.txt"), encoding="utf-8") as f:
                txt = f.read()
            with open(resource_path("LICENSE.txt"), encoding="utf-8") as f:
                txt += "\n\n" + f.read()
        except OSError:
            txt = "CREDITS.txt is missing."
        self._show_text("Credits & licenses", txt)


def main():
    make_dpi_aware()
    from . import winquiet
    winquiet.install()
    minimized = "--minimized" in sys.argv
    app = App(minimized=minimized)
    app.mainloop()
