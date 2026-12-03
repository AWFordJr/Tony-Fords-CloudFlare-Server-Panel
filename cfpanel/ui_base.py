"""Shared look and small helpers for the window (Tkinter, DPI-aware, dark theme with a Cloudflare-style orange accent)."""
import os
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

from .db import now_iso
from .paths import file_in_data, resource_path

BG = "#13111f"
PANEL = "#1d1a2e"
PANEL2 = "#2a2640"
LINE = "#3d3858"
FG = "#f3f1fa"
MUTED = "#b0aac8"
ACCENT = "#f6821f"          # Cloudflare-style orange (Quick Launch is teal, Form Builder violet, downloader gold)
ACCENT_LIGHT = "#fdd9b5"
ACCENT_DARK = "#5a2a05"
SELECT = "#7a3d0c"
BLUE = "#60a5fa"
GOOD = "#34d399"
BAD = "#fb7185"
WARN = "#fbbf24"
PAPER = "#fbfaff"
PAPER_INK = "#1b1b2a"
PAPER_MUTED = "#6b6b85"

DEFAULT_W, DEFAULT_H = 1600, 900


def make_dpi_aware():
    if sys.platform != "win32":
        return
    import ctypes
    for fn in (lambda: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)),
               lambda: ctypes.windll.shcore.SetProcessDpiAwareness(2),
               lambda: ctypes.windll.user32.SetProcessDPIAware()):
        try:
            if fn() is not False:
                return
        except Exception:
            pass


def log_error(text: str):
    """Errors go to a log file on this PC only. Nothing is ever sent anywhere (no crash reports)."""
    try:
        with open(file_in_data("app.log"), "a", encoding="utf-8") as f:
            f.write(f"[{now_iso()}] {text}\n")
    except OSError:
        pass


def open_path(path, verb=None):
    """Opens a file or folder with whatever Windows uses for it (no console window)."""
    if sys.platform == "win32":
        if verb:
            os.startfile(path, verb)       # e.g. "print"
        else:
            os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class UIBase:
    def _setup_window(self):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.scale = max(float(self.tk.call("tk", "scaling")) / (96 / 72), 0.8)
        w, h = int(DEFAULT_W * self.scale), int(DEFAULT_H * self.scale)
        if w > sw * 0.98 or h > sh * 0.92:          # small screens: shrink to fit, keep 16:9
            f = min(sw * 0.98 / w, sh * 0.90 / h)
            w, h = int(w * f), int(h * f)
        x, y = max((sw - w) // 2, 0), max((sh - h) // 3, 0)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(self.S(1100), w), min(self.S(640), h))

    def S(self, px):
        return int(px * self.scale)

    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=BG, foreground=FG, fieldbackground=PANEL2, font=self.F(11),
                     bordercolor=LINE, lightcolor=PANEL2, darkcolor=PANEL2)
        st.configure("TFrame", background=BG)
        st.configure("TLabel", background=BG, foreground=FG)
        for w in ("TCheckbutton", "TRadiobutton"):
            st.configure(w, background=PANEL, foreground=FG, font=self.F(11), indicatorcolor=PANEL2)
            st.map(w, background=[("active", PANEL)], indicatorcolor=[("selected", ACCENT)])
        st.configure("Paper.TCheckbutton", background=PAPER, foreground=PAPER_INK, indicatorcolor="#ffffff")
        st.map("Paper.TCheckbutton", background=[("active", PAPER)], indicatorcolor=[("selected", "#5b3fd6")])
        st.configure("Paper.TRadiobutton", background=PAPER, foreground=PAPER_INK, indicatorcolor="#ffffff")
        st.map("Paper.TRadiobutton", background=[("active", PAPER)], indicatorcolor=[("selected", "#5b3fd6")])
        st.configure("TEntry", fieldbackground=PANEL2, foreground=FG, insertcolor=FG, padding=self.S(7))
        st.configure("Paper.TEntry", fieldbackground="#ffffff", foreground=PAPER_INK, insertcolor=PAPER_INK,
                     bordercolor="#c9c6dc", lightcolor="#ffffff", darkcolor="#ffffff", padding=self.S(6))
        st.configure("Bad.TEntry", fieldbackground="#fff1f3", foreground=PAPER_INK, bordercolor=BAD,
                     lightcolor=BAD, darkcolor=BAD, padding=self.S(6))
        st.configure("TCombobox", fieldbackground=PANEL2, foreground=FG, padding=self.S(5), arrowcolor=ACCENT)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", FG)])
        st.configure("Paper.TCombobox", fieldbackground="#ffffff", foreground=PAPER_INK, arrowcolor="#5b3fd6",
                     padding=self.S(5))
        st.map("Paper.TCombobox", fieldbackground=[("readonly", "#ffffff")], foreground=[("readonly", PAPER_INK)])
        self.option_add("*TCombobox*Listbox.background", PANEL2)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.font", self.F(11))
        st.configure("TSpinbox", fieldbackground=PANEL2, foreground=FG, arrowcolor=ACCENT, padding=self.S(5))
        st.configure("Accent.TButton", background=ACCENT, foreground="#1d0e00", font=self.F(12, True),
                     padding=(self.S(16), self.S(8)), borderwidth=0)
        st.map("Accent.TButton", background=[("active", ACCENT_LIGHT), ("disabled", "#3d3b55")],
               foreground=[("disabled", "#1c1a30")])
        st.configure("Soft.TButton", background=PANEL2, foreground=FG, font=self.F(11), width=-4,
                     padding=(self.S(12), self.S(7)), borderwidth=0)
        st.map("Soft.TButton", background=[("active", "#3d3760"), ("disabled", PANEL)],
               foreground=[("disabled", "#666395")])
        st.configure("Small.TButton", background=PANEL2, foreground=FG, font=self.F(10), width=-2,
                     padding=(self.S(8), self.S(4)), borderwidth=0)
        st.map("Small.TButton", background=[("active", "#3d3760")])
        st.configure("Danger.TButton", background="#4a1f33", foreground="#ffd0da", font=self.F(11), width=-4,
                     padding=(self.S(12), self.S(7)), borderwidth=0)
        st.map("Danger.TButton", background=[("active", "#6b2843")])
        st.configure("Nav.TButton", background=PANEL, foreground=MUTED, font=self.F(12, True),
                     padding=(self.S(14), self.S(10)), borderwidth=0, width=-4)
        st.map("Nav.TButton", background=[("active", PANEL2)], foreground=[("active", FG)])
        st.configure("NavOn.TButton", background=PANEL2, foreground=ACCENT_LIGHT, font=self.F(12, True), width=-4,
                     padding=(self.S(14), self.S(10)), borderwidth=0)
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                     rowheight=self.S(32), borderwidth=0, font=self.F(11))
        st.configure("Treeview.Heading", background=PANEL2, foreground=ACCENT_LIGHT, font=self.F(11, True),
                     padding=self.S(7))
        st.map("Treeview", background=[("selected", SELECT)])
        st.configure("Vertical.TScrollbar", background=PANEL2, troughcolor=PANEL, arrowcolor=MUTED, borderwidth=0)
        st.configure("Horizontal.TScrollbar", background=PANEL2, troughcolor=PANEL, arrowcolor=MUTED, borderwidth=0)

    def _img(self, name, size=None, height=None):
        from PIL import Image, ImageTk
        key = (name, size, height)
        if key not in self._images:
            im = Image.open(resource_path(os.path.join("assets", name))).convert("RGBA")
            if size:
                im = im.resize((self.S(size), self.S(size)), Image.LANCZOS)
            elif height:
                r = self.S(height) / im.height
                im = im.resize((max(1, int(im.width * r)), self.S(height)), Image.LANCZOS)
            self._images[key] = ImageTk.PhotoImage(im)
        return self._images[key]

    def _photo_from_bytes(self, data, max_w, max_h, key):
        """A Tk picture from PNG bytes (logo, signature, image field), cached by key."""
        import io

        from PIL import Image, ImageTk
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        im.thumbnail((max(1, self.S(max_w)), max(1, self.S(max_h))))
        self._images[key] = ImageTk.PhotoImage(im)
        return self._images[key]

    def _card(self, parent, **kw):
        return tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE, **kw)

    def _title(self, parent, text, bg=PANEL, size=16):
        return tk.Label(parent, text=text, font=self.F(size, True), fg=ACCENT_LIGHT, bg=bg)

    def _note(self, parent, text, bg=PANEL, width=560, size=10, color=MUTED):
        return tk.Label(parent, text=text, font=self.F(size), fg=color, bg=bg, wraplength=self.S(width),
                        justify="left")

    def _text(self, parent, height=10, **kw):
        box = tk.Frame(parent, bg=PANEL)
        sb = ttk.Scrollbar(box)
        sb.pack(side="right", fill="y")
        t = tk.Text(box, wrap="word", font=self.F(12), bg=PANEL2, fg=FG, relief="flat", padx=self.S(14),
                    pady=self.S(10), insertbackground=ACCENT, yscrollcommand=sb.set, height=height,
                    selectbackground=SELECT, undo=True, **kw)
        t.pack(side="left", fill="both", expand=True)
        sb.config(command=t.yview)
        return box, t

    def _tree(self, parent, cols, height=5):
        box = tk.Frame(parent, bg=PANEL)
        sb = ttk.Scrollbar(box)
        sb.pack(side="right", fill="y")
        tv = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", height=height, yscrollcommand=sb.set)
        for key, name, w in cols:
            tv.heading(key, text=name)
            tv.column(key, width=self.S(w), anchor="w", stretch=True)
        tv.pack(side="left", fill="both", expand=True)
        sb.config(command=tv.yview)
        return box, tv

    def _scrollable(self, parent, bg=BG):
        outer = tk.Frame(parent, bg=bg)
        cv = tk.Canvas(outer, bg=bg, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg=bg)
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._wheel_target(cv, (cv, inner))
        return outer, inner, cv

    def _wheel_target(self, cv, widgets):
        def wheel(e):
            if cv.winfo_ismapped():
                cv.yview_scroll(int(-e.delta / 120) if e.delta else (1 if e.num == 5 else -1), "units")
        for w in widgets:
            w.bind("<Enter>", lambda e: (cv.bind_all("<MouseWheel>", wheel), cv.bind_all("<Button-4>", wheel),
                                         cv.bind_all("<Button-5>", wheel)), add="+")
            w.bind("<Leave>", lambda e: (cv.unbind_all("<MouseWheel>"), cv.unbind_all("<Button-4>"),
                                         cv.unbind_all("<Button-5>")), add="+")

    def _dialog(self, title, wpx, hpx):
        w = tk.Toplevel(self)
        w.title(title)
        w.configure(bg=PANEL)
        w.transient(self)
        w.geometry(f"{self.S(wpx)}x{self.S(hpx)}+{self.winfo_rootx() + self.S(200)}+{self.winfo_rooty() + self.S(80)}")
        try:
            w.iconbitmap(resource_path(os.path.join("assets", "app.ico")))
        except Exception:
            pass
        w.after(50, lambda: w.winfo_exists() and w.grab_set())
        return w

    def _dialog_buttons(self, w, on_save, save_text="Save"):
        row = tk.Frame(w, bg=PANEL)
        kids = w.winfo_children()
        row.pack(side="bottom", fill="x", padx=self.S(22), pady=self.S(14), **({"before": kids[0]} if kids else {}))
        ttk.Button(row, text=save_text, style="Accent.TButton", command=on_save).pack(side="right")
        ttk.Button(row, text="Cancel", style="Soft.TButton", command=w.destroy).pack(side="right", padx=10)
        w.bind("<Escape>", lambda e: w.destroy())
        return row

    def _show_text(self, title, text):
        w = self._dialog(title, 980, 720)
        row = tk.Frame(w, bg=PANEL)
        row.pack(side="bottom", fill="x", padx=self.S(18), pady=(0, self.S(14)))
        box, t = self._text(w)
        box.pack(fill="both", expand=True, padx=self.S(18), pady=self.S(14))
        t.insert("1.0", text)
        t.config(state="disabled")

        def copy():
            self.clipboard_clear()
            self.clipboard_append(text)
        ttk.Button(row, text="Close", style="Accent.TButton", command=w.destroy).pack(side="right")
        ttk.Button(row, text="Copy text", style="Soft.TButton", command=copy).pack(side="right", padx=8)
