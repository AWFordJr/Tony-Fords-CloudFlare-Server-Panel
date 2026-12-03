"""A small SQLite tool for your hosted sites' own databases (for example a PHP or Python site's data.db).
Read-only by default. Changes need you to tick 'allow changes' and confirm, and I back the file up first."""
import os
import sqlite3
import urllib.parse
from datetime import datetime

READ_PREFIXES = ("select", "pragma table_info", "pragma index_list", "explain", "with")


def is_read_only_sql(sql):
    s = sql.strip().lower()
    return s.startswith(READ_PREFIXES) and ";" not in s.rstrip(";")


def _ro(path):
    return sqlite3.connect("file:" + urllib.parse.quote(os.path.abspath(path).replace("\\", "/")) + "?mode=ro",
                           uri=True, timeout=10)


def tables(path):
    with _ro(path) as c:
        return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                                        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def columns(path, table):
    with _ro(path) as c:
        return [r[1] for r in c.execute(f'PRAGMA table_info("{table.replace(chr(34), "")}")')]


def query(path, sql, limit=500):
    """Read-only query. Returns (columns, rows)."""
    if not is_read_only_sql(sql):
        raise PermissionError("This box runs read-only queries (SELECT). Tick 'allow changes' to run others.")
    c = _ro(path)
    try:
        cur = c.execute(sql)
        cols = [d[0] for d in cur.description or []]
        return cols, cur.fetchmany(limit)
    finally:
        c.close()


def backup(path):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base, ext = os.path.splitext(path)
    dst, n = f"{base}.backup-{stamp}{ext or '.db'}", 1
    while os.path.exists(dst):
        n += 1
        dst = f"{base}.backup-{stamp}-{n}{ext or '.db'}"
    src = sqlite3.connect(path)
    out = sqlite3.connect(dst)
    src.backup(out)
    out.close()
    src.close()
    return dst


def execute(path, sql):
    """Runs a change (INSERT/UPDATE/CREATE...). Always backs the file up first. Returns (rows changed, backup)."""
    bk = backup(path) if os.path.exists(path) else None
    c = sqlite3.connect(path, timeout=10)
    try:
        cur = c.executescript(sql) if sql.count(";") > 1 else c.execute(sql)
        c.commit()
        return c.total_changes, bk
    finally:
        c.close()


def create(path):
    if os.path.exists(path):
        raise FileExistsError("A file with that name is already there. I won't overwrite it.")
    sqlite3.connect(path).close()
    return path
