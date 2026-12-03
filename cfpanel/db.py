"""Everything is saved in one SQLite file on this PC:
%AppData%\\Tony Ford's AI Team\\CloudFlare Server Panel\\panel.db

Tables: settings, secrets (DPAPI-protected only), activity (audit log), chat, ai_notes (the helper's
memory), ai_usage (neurons per UTC day), sites, schedules, backups, metrics and health events.
A backup of the database is made before imports and upgrades and never overwrites an older one."""
import json
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone

from . import APP_TITLE, VERSION, secretstore
from .paths import backups_dir, file_in_data

SCHEMA_VERSION = 1
EXPORT_TYPE = "tonyford-cfpanel-settings"
# Settings that must never leave the PC in an export (secrets live in their own table anyway).
PRIVATE_SETTING_PREFIXES = ("secret", "agreement.", "schema_version", "app_version", "tunnel.token")


def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def utc_day():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class DB:
    def __init__(self, path=None):
        self.path = path or file_in_data("panel.db")
        existed = os.path.exists(self.path) and os.path.getsize(self.path) > 0
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._create()
        self._upgrade(existed)

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    def _x(self, sql, args=(), commit=True):
        with self.lock:
            cur = self.conn.execute(sql, args)
            if commit:
                self.conn.commit()
            return cur

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    # ------------------------------------------------------------ schema
    def _create(self):
        with self.lock:
            self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, area TEXT,
                action TEXT, detail TEXT, ok INTEGER DEFAULT 1, source TEXT DEFAULT 'you');
            CREATE TABLE IF NOT EXISTS chat (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, role TEXT,
                content TEXT, meta TEXT);
            CREATE TABLE IF NOT EXISTS ai_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, note TEXT);
            CREATE TABLE IF NOT EXISTS ai_usage (day TEXT PRIMARY KEY, neurons REAL DEFAULT 0,
                requests INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sites (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                kind TEXT DEFAULT 'static', folder TEXT DEFAULT '', port INTEGER, command TEXT DEFAULT '',
                autostart INTEGER DEFAULT 0, auto_restart INTEGER DEFAULT 1, hostname TEXT DEFAULT '',
                health_path TEXT DEFAULT '/', created TEXT);
            CREATE TABLE IF NOT EXISTS schedules (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, kind TEXT,
                every TEXT DEFAULT 'daily', at_time TEXT DEFAULT '03:00', weekday INTEGER DEFAULT 0,
                hours INTEGER DEFAULT 6, params TEXT DEFAULT '{}', enabled INTEGER DEFAULT 1,
                last_run TEXT, next_run TEXT, last_result TEXT DEFAULT '', created TEXT);
            CREATE TABLE IF NOT EXISTS backups (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, bucket TEXT,
                prefix TEXT, source TEXT, files INTEGER, bytes INTEGER, ok INTEGER, note TEXT);
            CREATE TABLE IF NOT EXISTS metrics (at REAL, cpu REAL, ram REAL, disk REAL, sent REAL, recv REAL);
            CREATE INDEX IF NOT EXISTS metrics_at ON metrics(at);
            CREATE TABLE IF NOT EXISTS health (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, target TEXT,
                status TEXT, detail TEXT);
            """)
            self.conn.commit()

    def _upgrade(self, existed):
        v = int(self.get("schema_version", 0) or 0)
        if v < SCHEMA_VERSION:
            if existed and v > 0:
                self.backup("before-upgrade")
            self.set("schema_version", SCHEMA_VERSION)
        self.set("app_version", VERSION)

    # ------------------------------------------------------------ settings
    def get(self, key, default=None):
        r = self._x("SELECT value FROM settings WHERE key=?", (key,), commit=False).fetchone()
        if not r:
            return default
        try:
            return json.loads(r[0])
        except (ValueError, TypeError):
            return default

    def set(self, key, value):
        self._x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))

    # ------------------------------------------------------------ secrets (never plain text on Windows)
    def set_secret(self, name, value):
        if not value:
            self._x("DELETE FROM secrets WHERE name=?", (name,))
            return
        self._x("INSERT INTO secrets(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                (name, secretstore.protect(value)))

    def secret(self, name):
        r = self._x("SELECT value FROM secrets WHERE name=?", (name,), commit=False).fetchone()
        if not r:
            return ""
        try:
            return secretstore.unprotect(r[0])
        except Exception:
            return ""

    def secret_names(self):
        return [r["name"] for r in self.rows("SELECT name FROM secrets ORDER BY name")]

    # ------------------------------------------------------------ activity / audit log
    def log(self, area, action, detail="", ok=True, source="you"):
        self._x("INSERT INTO activity(at,area,action,detail,ok,source) VALUES(?,?,?,?,?,?)",
                (now_iso(), area, action, str(detail)[:4000], 1 if ok else 0, source))

    def activity(self, limit=500, area=None, search=""):
        sql, args = "SELECT * FROM activity WHERE 1=1", []
        if area:
            sql += " AND area=?"
            args.append(area)
        if search:
            sql += " AND (action LIKE ? OR detail LIKE ?)"
            args += [f"%{search}%"] * 2
        return self.rows(sql + " ORDER BY id DESC LIMIT ?", args + [limit])

    # ------------------------------------------------------------ chat + AI memory
    def add_chat(self, role, content, meta=None):
        return self._x("INSERT INTO chat(at,role,content,meta) VALUES(?,?,?,?)",
                       (now_iso(), role, content, json.dumps(meta or {}))).lastrowid

    def chat(self, limit=200):
        rs = self.rows("SELECT * FROM chat ORDER BY id DESC LIMIT ?", (limit,))
        for r in rs:
            r["meta"] = json.loads(r["meta"] or "{}")
        return list(reversed(rs))

    def update_chat_meta(self, cid, meta):
        self._x("UPDATE chat SET meta=? WHERE id=?", (json.dumps(meta), cid))

    def clear_chat(self):
        self._x("DELETE FROM chat")

    def add_note(self, note):
        note = str(note).strip()[:500]
        if note:
            self._x("INSERT INTO ai_notes(at,note) VALUES(?,?)", (now_iso(), note))

    def notes(self):
        return self.rows("SELECT * FROM ai_notes ORDER BY id")

    def delete_note(self, nid):
        self._x("DELETE FROM ai_notes WHERE id=?", (nid,))

    def add_ai_usage(self, neurons, day=None):
        day = day or utc_day()
        self._x("INSERT INTO ai_usage(day,neurons,requests) VALUES(?,?,1) ON CONFLICT(day) DO UPDATE SET "
                "neurons=neurons+excluded.neurons, requests=requests+1", (day, float(neurons)))

    def ai_usage(self, day=None):
        r = self.rows("SELECT * FROM ai_usage WHERE day=?", (day or utc_day(),))
        return r[0] if r else {"day": day or utc_day(), "neurons": 0.0, "requests": 0}

    # ------------------------------------------------------------ sites
    SITE_FIELDS = ("name", "kind", "folder", "port", "command", "autostart", "auto_restart", "hostname",
                   "health_path")

    def sites(self):
        return self.rows("SELECT * FROM sites ORDER BY name COLLATE NOCASE")

    def site(self, sid):
        r = self.rows("SELECT * FROM sites WHERE id=?", (sid,))
        return r[0] if r else None

    def save_site(self, s):
        vals = [s.get(k) for k in self.SITE_FIELDS]
        if s.get("id"):
            self._x("UPDATE sites SET " + ",".join(f"{k}=?" for k in self.SITE_FIELDS) + " WHERE id=?",
                    vals + [s["id"]])
            return s["id"]
        return self._x("INSERT INTO sites(" + ",".join(self.SITE_FIELDS) + ",created) VALUES(" +
                       ",".join("?" * len(self.SITE_FIELDS)) + ",?)", vals + [now_iso()]).lastrowid

    def delete_site(self, sid):
        self._x("DELETE FROM sites WHERE id=?", (sid,))

    def port_in_use_by_site(self, port, exclude_id=None):
        return any(int(s["port"] or 0) == int(port) and s["id"] != exclude_id for s in self.sites())

    # ------------------------------------------------------------ schedules
    SCHED_FIELDS = ("name", "kind", "every", "at_time", "weekday", "hours", "params", "enabled", "next_run")

    def schedules(self):
        rs = self.rows("SELECT * FROM schedules ORDER BY id")
        for r in rs:
            r["params"] = json.loads(r["params"] or "{}")
        return rs

    def save_schedule(self, s):
        s = dict(s)
        s["params"] = json.dumps(s.get("params") or {})
        vals = [s.get(k) for k in self.SCHED_FIELDS]
        if s.get("id"):
            self._x("UPDATE schedules SET " + ",".join(f"{k}=?" for k in self.SCHED_FIELDS) + " WHERE id=?",
                    vals + [s["id"]])
            return s["id"]
        return self._x("INSERT INTO schedules(" + ",".join(self.SCHED_FIELDS) + ",created) VALUES(" +
                       ",".join("?" * len(self.SCHED_FIELDS)) + ",?)", vals + [now_iso()]).lastrowid

    def mark_schedule_run(self, sid, result, next_run):
        self._x("UPDATE schedules SET last_run=?, last_result=?, next_run=? WHERE id=?",
                (now_iso(), str(result)[:500], next_run, sid))

    def delete_schedule(self, sid):
        self._x("DELETE FROM schedules WHERE id=?", (sid,))

    # ------------------------------------------------------------ backups, metrics, health
    def add_backup(self, bucket, prefix, source, files, nbytes, ok, note=""):
        self._x("INSERT INTO backups(at,bucket,prefix,source,files,bytes,ok,note) VALUES(?,?,?,?,?,?,?,?)",
                (now_iso(), bucket, prefix, source, files, nbytes, 1 if ok else 0, note))

    def backups(self, limit=200):
        return self.rows("SELECT * FROM backups ORDER BY id DESC LIMIT ?", (limit,))

    def add_metric(self, cpu, ram, disk, sent, recv, at=None):
        at = at or time.time()
        self._x("INSERT INTO metrics(at,cpu,ram,disk,sent,recv) VALUES(?,?,?,?,?,?)",
                (at, cpu, ram, disk, sent, recv), commit=False)
        self._x("DELETE FROM metrics WHERE at < ?", (at - 7 * 86400,))     # keep one week

    def metrics(self, since_seconds=3600):
        return self.rows("SELECT * FROM metrics WHERE at >= ? ORDER BY at", (time.time() - since_seconds,))

    def add_health(self, target, status, detail=""):
        self._x("INSERT INTO health(at,target,status,detail) VALUES(?,?,?,?)", (now_iso(), target, status, detail))
        self._x("DELETE FROM health WHERE id NOT IN (SELECT id FROM health ORDER BY id DESC LIMIT 5000)")

    def health(self, limit=200):
        return self.rows("SELECT * FROM health ORDER BY id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------ backup / export / import
    def backup(self, why="manual"):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = os.path.join(backups_dir(), f"panel-{stamp}-{why}")
        p, n = base + ".db", 1
        while os.path.exists(p):                     # never overwrite an older backup
            n += 1
            p = f"{base}-{n}.db"
        with self.lock:
            dst = sqlite3.connect(p)
            self.conn.backup(dst)
            dst.close()
        return p

    def export_settings(self):
        """Settings, sites and schedules. NEVER secrets (token, R2 keys) and never the tunnel token."""
        st = {}
        for r in self.rows("SELECT key, value FROM settings ORDER BY key"):
            if r["key"].startswith(PRIVATE_SETTING_PREFIXES):
                continue
            st[r["key"]] = json.loads(r["value"])
        sites = [{k: s[k] for k in self.SITE_FIELDS} for s in self.sites()]
        scheds = [{k: s[k] for k in self.SCHED_FIELDS if k != "next_run"} for s in self.schedules()]
        return {"type": EXPORT_TYPE, "app": APP_TITLE, "version": VERSION, "exported": now_iso(),
                "settings": st, "sites": sites, "schedules": scheds}

    def import_settings(self, data):
        if not isinstance(data, dict) or data.get("type") != EXPORT_TYPE:
            raise ValueError("This isn't a CloudFlare Server Panel settings file.")
        self.backup("before-import")
        n = 0
        for k, v in (data.get("settings") or {}).items():
            if str(k).startswith(PRIVATE_SETTING_PREFIXES):
                continue
            self.set(k, v)
            n += 1
        have = {(s["name"], s["port"]) for s in self.sites()}
        for s in data.get("sites") or []:
            if (s.get("name"), s.get("port")) not in have:
                self.save_site({k: s.get(k) for k in self.SITE_FIELDS})
                n += 1
        names = {s["name"] for s in self.schedules()}
        for s in data.get("schedules") or []:
            if s.get("name") not in names:
                s = dict(s)
                s["enabled"] = 0                  # imported jobs start paused, so nothing runs by surprise
                self.save_schedule(s)
                n += 1
        self.log("settings", "Imported settings", f"{n} items")
        return n


def copy_file_safely(src, dst_dir):
    """Copy without overwriting: adds -2, -3... if a file with that name is already there."""
    os.makedirs(dst_dir, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(src))
    p, n = os.path.join(dst_dir, base + ext), 1
    while os.path.exists(p):
        n += 1
        p = os.path.join(dst_dir, f"{base}-{n}{ext}")
    shutil.copy2(src, p)
    return p
