"""The AI Helper page: chat with Cloudflare Workers AI (free tier). It can explain, read logs, draft rules and
PROPOSE steps. Each step runs only when you click Approve (deletes ask twice)."""
import tkinter as tk
from tkinter import messagebox, ttk

from . import APP_NAME, ai
from .ui_base import ACCENT, ACCENT_LIGHT, BAD, BG, BLUE, FG, GOOD, LINE, MUTED, PANEL, PANEL2, WARN

QUICK = (("What should I set up next?", "Look at my panel summary and tell me the next things to set up or fix.", ""),
         ("Health check + summary", "Run a health check and tell me what it means.", ""),
         ("Check for updates", "Check for cloudflared and app updates from the official releases.", ""),
         ("Plan my backups", "Suggest a free-tier backup plan for my sites to R2 and propose the scheduled jobs.", ""),
         ("Protect my admin page", "Help me protect my admin/login pages on the free plan. Propose the steps.", ""),
         ("Put a site online", "Help me put one of my local sites online through the tunnel. Propose the steps.", ""))


class HelperMixin:
    def _build_helper_page(self):
        c, tools = self.page("helper", "AI Helper", "Cloudflare Workers AI on your own account, free tier only. "
                             "It suggests; you approve every change with one click.")
        self.btn(tools, "Clear chat", self._chat_clear, side="right")
        self.btn(tools, "See what gets sent", self._chat_preview, side="right")
        cols = tk.Frame(c, bg=BG)
        cols.pack(fill="both", expand=True)
        left = tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right = tk.Frame(cols, bg=BG, width=self.S(440))
        right.pack(side="left", fill="y", padx=(6, 0))
        right.pack_propagate(False)

        self.ai_off_banner = tk.Label(left, text="The AI helper is off. Turn it on in Settings.", font=self.F(11, True),
                                      fg="#1a1530", bg=WARN, pady=4)
        card = self._card(left)
        card.pack(fill="both", expand=True)
        self._ai_card = card
        box, self.chat = self._text(card, height=10)
        self.chat.configure(font=self.F(11), state="disabled", cursor="arrow", spacing1=2, spacing3=4)
        self.chat.tag_configure("you", foreground=ACCENT_LIGHT, font=self.F(10, True), spacing1=10)
        self.chat.tag_configure("bot", foreground=BLUE, font=self.F(10, True), spacing1=10)
        self.chat.tag_configure("sys", foreground=MUTED, font=self.F(9))
        self.chat.tag_configure("body", foreground=FG, lmargin1=self.S(10), lmargin2=self.S(10))
        self.chat.tag_configure("code", foreground="#ffd9a8", font=self.FM(10), lmargin1=self.S(16), lmargin2=self.S(16))
        box.pack(fill="both", expand=True, padx=4, pady=4)

        self.ai_attach_row = tk.Frame(left, bg=PANEL2)
        self.ai_attach_lbl = tk.Label(self.ai_attach_row, text="", font=self.F(9), fg=FG, bg=PANEL2, anchor="w",
                                      justify="left", wraplength=self.S(900))
        self.ai_attach_lbl.pack(side="left", fill="x", expand=True, padx=8, pady=4)
        ttk.Button(self.ai_attach_row, text="See it", style="Small.TButton",
                   command=lambda: self._show_text("What I'll show the helper (secrets hidden)",
                                                   ai.redact(self._ai_attachment))).pack(side="left")
        ttk.Button(self.ai_attach_row, text="Don't send it", style="Small.TButton",
                   command=lambda: self._set_attachment("")).pack(side="left", padx=4)
        inp = tk.Frame(left, bg=BG)
        inp.pack(fill="x", pady=(6, 0))
        self.ai_input = tk.Text(inp, height=3, font=self.F(11), bg=PANEL2, fg=FG, insertbackground=ACCENT,
                                relief="flat", wrap="word", padx=10, pady=8)
        self.ai_input.pack(side="left", fill="x", expand=True)
        self.ai_input.bind("<Return>", self._chat_enter)
        self.ai_send_btn = ttk.Button(inp, text="Send", style="Accent.TButton", command=self._chat_send)
        self.ai_send_btn.pack(side="left", padx=(6, 0), fill="y")

        cd = self.card(right, "Free allowance today", fill="x")
        self.ai_pb = ttk.Progressbar(cd, maximum=100)
        self.ai_pb.pack(fill="x", padx=self.S(14), pady=(2, 2))
        self.ai_pb_txt = tk.Label(cd, text="", font=self.F(11, True), fg=FG, bg=PANEL, anchor="w")
        self.ai_pb_txt.pack(fill="x", padx=self.S(14))
        self.ai_budget_lbl = self.autowrap(self._note(cd, "", width=360))
        self.ai_budget_lbl.pack(fill="x", padx=self.S(14), pady=(0, 10))
        cd = self.card(right, "Ask about...", fill="x", pady=6)
        for label, prompt, att in QUICK:
            ttk.Button(cd, text=label, style="Soft.TButton",
                       command=lambda p=prompt: self.go_helper(p, "", send=True)).pack(fill="x", padx=self.S(10), pady=2)
        tk.Frame(cd, bg=PANEL, height=6).pack()
        cd = self.card(right, "Helper's notes (its memory)", fill="both", expand=True)
        self.ai_notes = tk.Listbox(cd, bg=PANEL2, fg=FG, relief="flat", font=self.F(9), height=5,
                                   selectbackground="#7a3d0c", highlightthickness=0)
        self.ai_notes.pack(fill="both", expand=True, padx=self.S(10))
        row = tk.Frame(cd, bg=PANEL)
        row.pack(fill="x", padx=self.S(8), pady=6)
        self.btn(row, "Add note", self._note_add)
        self.btn(row, "Delete note", self._note_del, "Danger.TButton")
        self._ai_attachment = ""
        self._ai_busy = False

    # ---------------------------------------------------------------- entry points used across the app
    def go_helper(self, prompt, attachment="", send=False):
        self.show("helper")
        self.ai_input.delete("1.0", "end")
        self.ai_input.insert("1.0", prompt)
        self._set_attachment(attachment)
        self.ai_input.focus_set()
        if send:
            self._chat_send()

    def _set_attachment(self, text):
        self._ai_attachment = text or ""
        if self._ai_attachment:
            lines = self._ai_attachment.strip().splitlines()
            self.ai_attach_lbl.config(text=f"Will also send what you picked: {len(lines)} line(s), secrets and IPs "
                                           f"hidden.  First line: {lines[0][:120] if lines else ''}")
            self.ai_attach_row.pack(fill="x", pady=(6, 0), before=self.ai_input.master)
        else:
            self.ai_attach_row.pack_forget()

    # ---------------------------------------------------------------- page refresh
    def _refresh_helper(self):
        if self.helper.enabled():
            self.ai_off_banner.pack_forget()
        else:
            self.ai_off_banner.pack(fill="x", pady=(0, 4), before=self._ai_card)
        self._ai_budget_show()
        self.ai_notes.delete(0, "end")
        self._notes = self.db.notes()
        for n in self._notes:
            self.ai_notes.insert("end", n["note"])
        self._chat_render()

    def _ai_budget_show(self, refresh=False):
        used = float(self.db.ai_usage()["neurons"])
        cap = self.helper.cap()
        pct = min(100.0, 100 * used / cap)
        self.ai_pb.configure(value=pct, style=("Bad" if pct >= 90 else "Warn" if pct >= 70 else "Good")
                             + ".Horizontal.TProgressbar")
        self.ai_pb_txt.config(text=f"{used:,.0f} of {cap:,} neurons used")
        self.ai_budget_lbl.config(text=f"Free: 10,000 neurons a day, resets 00:00 UTC. Your cap: {cap:,}. I stop "
                                       f"before it, so it never runs into paid usage.\nModel: "
                                       f"{ai.MODELS[self.helper.model()][2]}. A normal question uses about 10-40.")

    def _chat_render(self):
        t = self.chat
        t.config(state="normal")
        t.delete("1.0", "end")
        msgs = self.db.chat(80)
        if not msgs:
            t.insert("end", "Hi! I'm the panel's helper.\n", "bot")
            t.insert("end", "Ask me anything about hosting from your PC with Cloudflare, paste an error, or pick a log "
                            "and I'll read it. When something needs doing, I'll suggest steps you can approve with one "
                            "click. I never change anything on my own.\n", "body")
        for m in msgs:
            if m["role"] == "user":
                t.insert("end", f"You  ·  {m['at'][11:16]}\n", "you")
                t.insert("end", m["content"] + "\n", "body")
                if (m["meta"] or {}).get("attachment"):
                    t.insert("end", f"(+ {len(m['meta']['attachment'].splitlines())} line(s) you picked)\n", "sys")
            elif m["role"] == "assistant":
                t.insert("end", f"Helper  ·  {m['at'][11:16]}  ·  {m['meta'].get('neurons', 0):.0f} neurons\n", "bot")
                self._insert_md(m["content"])
                for i, a in enumerate(m["meta"].get("actions") or []):
                    self._action_card(m, i, a)
            else:
                t.insert("end", m["content"] + "\n", "sys")
        t.config(state="disabled")
        t.see("end")

    def _insert_md(self, text):
        code = False
        for line in (text or "").splitlines():
            if line.strip().startswith("```"):
                code = not code
                continue
            self.chat.insert("end", line.replace("**", "") + "\n", "code" if code else "body")

    def _action_card(self, msg, idx, a):
        t = self.chat
        status = a.get("status", "proposed")
        risk = a.get("risk", "change")
        color = {"look": BLUE, "change": ACCENT, "danger": BAD}.get(risk, ACCENT)
        f = tk.Frame(t, bg=PANEL2, highlightthickness=1, highlightbackground=color, padx=10, pady=6)
        tag = {"look": "Look only", "change": "Changes something", "danger": "DELETES"}.get(risk, "")
        tk.Label(f, text=f"Step {idx + 1}  ·  {tag}", font=self.F(9, True), fg=color, bg=PANEL2).pack(anchor="w")
        try:
            desc = ai.describe_action(a)
        except KeyError:
            desc = a.get("action")
        tk.Label(f, text=desc, font=self.F(10, True), fg=FG, bg=PANEL2, wraplength=self.S(760), justify="left").pack(
            anchor="w")
        if a.get("why"):
            tk.Label(f, text=a["why"], font=self.F(9), fg=MUTED, bg=PANEL2, wraplength=self.S(760),
                     justify="left").pack(anchor="w")
        row = tk.Frame(f, bg=PANEL2)
        row.pack(anchor="w", pady=(4, 0))
        if status == "proposed":
            ttk.Button(row, text="Approve & run", style="Accent.TButton" if risk != "danger" else "Danger.TButton",
                       command=lambda: self._approve(msg, idx)).pack(side="left")
            ttk.Button(row, text="Skip", style="Small.TButton", command=lambda: self._skip(msg, idx)).pack(
                side="left", padx=6)
        else:
            col = {"done": GOOD, "failed": BAD, "skipped": MUTED, "running": BLUE}.get(status, MUTED)
            tk.Label(row, text={"done": "✓ Done", "failed": "✗ Didn't work", "skipped": "Skipped",
                                "running": "Running..."}.get(status, status), font=self.F(9, True), fg=col,
                     bg=PANEL2).pack(side="left")
            if a.get("result"):
                tk.Label(f, text=str(a["result"])[:700], font=self.F(9), fg=FG, bg=PANEL2, wraplength=self.S(760),
                         justify="left").pack(anchor="w", pady=(2, 0))
                if status in ("done", "failed"):
                    ttk.Button(row, text="Ask the helper about this result", style="Small.TButton",
                               command=lambda r=a["result"]: self.go_helper(
                                   "Here's the result of the step I approved. What does it mean, and what next?",
                                   str(r), send=False)).pack(side="left", padx=8)
        t.window_create("end", window=f, padx=self.S(16), pady=4)
        t.insert("end", "\n")

    # ---------------------------------------------------------------- approve / skip
    def _set_action(self, msg, idx, **kw):
        meta = msg["meta"]
        meta["actions"][idx].update(kw)
        self.db.update_chat_meta(msg["id"], meta)

    def _approve(self, msg, idx):
        a = msg["meta"]["actions"][idx]
        if a["action"] not in ai.ACTIONS:
            return
        if a.get("risk") == "danger":
            if not self.confirm(f"This step DELETES something:\n\n{ai.describe_action(a)}\n\nAre you sure?",
                                "Delete?", danger=True):
                return
        if a["action"] == "purge_cache" and not (a.get("params") or {}).get("urls"):
            if not self.confirm("This purges your WHOLE cache. Continue?", danger=True):
                return
        self._set_action(msg, idx, status="running")
        self._chat_render()

        def done(res):
            self._set_action(msg, idx, status="done", result=str(res)[:2000])
            self._chat_render()

        def fail(ex):
            self._set_action(msg, idx, status="failed", result=str(ex)[:1000])
            self.db.log("helper", f"Approved step failed: {ai.describe_action(a)}", str(ex), ok=False)
            self._chat_render()
        self._bg(lambda: ai.run_action(self.engine, a), done, "Running the approved step", on_error=fail, quiet=True)

    def _skip(self, msg, idx):
        self._set_action(msg, idx, status="skipped")
        self._chat_render()

    # ---------------------------------------------------------------- send
    def _chat_enter(self, e):
        if e.state & 0x0001:            # Shift+Enter = new line
            return None
        self._chat_send()
        return "break"

    def _chat_send(self):
        text = self.ai_input.get("1.0", "end").strip()
        if not text or self._ai_busy:
            return
        if not self.helper.enabled():
            messagebox.showinfo(APP_NAME, "The AI helper is off. Turn it on in Settings.")
            return
        if not (self.db.secret("cf_token") and self.engine.account_id):
            messagebox.showinfo(APP_NAME, "The helper uses your own Cloudflare account. Add your token and pick your "
                                          "account in Setup first.")
            return
        history = [m for m in self.db.chat(16) if m["role"] in ("user", "assistant")]
        att = self._ai_attachment
        self.db.add_chat("user", text, {"attachment": att[:20000]} if att else {})
        self.ai_input.delete("1.0", "end")
        self._set_attachment("")
        self._ai_busy = True
        self.ai_send_btn.state(["disabled"])
        self._chat_render()
        self.chat.config(state="normal")
        self.chat.insert("end", "Helper is thinking...\n", "sys")
        self.chat.config(state="disabled")
        self.chat.see("end")

        def done(r):
            self._ai_busy = False
            self.ai_send_btn.state(["!disabled"])
            for a in r["actions"]:
                a["status"] = "proposed"
            self.db.add_chat("assistant", r["text"] or "(no text)", {"actions": r["actions"], "neurons": r["neurons"],
                                                                     "model": r["model"]})
            self.db.log("helper", "Asked the helper", text[:300])
            self._chat_render()
            self._ai_budget_show()
            self._refresh_chips()

        def fail(ex):
            self._ai_busy = False
            self.ai_send_btn.state(["!disabled"])
            self.db.add_chat("system", f"⚠ {ex}")
            self._chat_render()
        self._bg(lambda: self.helper.ask(text, history, att), done, "Asking the helper", on_error=fail, quiet=True,
                 key="ai")

    def _chat_preview(self):
        text = self.ai_input.get("1.0", "end").strip() or "(your message)"
        history = [m for m in self.db.chat(16) if m["role"] in ("user", "assistant")]
        msgs = self.helper.build_messages(text, history, self._ai_attachment)
        out = [f"Sent to Cloudflare Workers AI ({self.helper.model()}) on YOUR account. Secrets and IPs are hidden:\n"]
        for m in msgs:
            out.append(f"===== {m['role'].upper()} =====\n{m['content']}\n")
        self._show_text("Exactly what gets sent", "\n".join(out))

    def _chat_clear(self):
        if self.confirm("Clear the chat history on this PC? (The helper's notes stay.)"):
            self.db.clear_chat()
            self.db.log("helper", "Cleared chat history")
            self._chat_render()

    def _note_add(self):
        from tkinter import simpledialog
        n = simpledialog.askstring(APP_NAME, "Something the helper should remember (no passwords or keys):",
                                   parent=self)
        if n:
            self.db.add_note(ai.redact(n))
            self._refresh_helper()

    def _note_del(self):
        sel = self.ai_notes.curselection()
        if sel:
            self.db.delete_note(self._notes[sel[0]]["id"])
            self._refresh_helper()
