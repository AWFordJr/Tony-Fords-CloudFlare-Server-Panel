import sys
import time

import pytest

from cfpanel import net, sitedb, webserver
from cfpanel.monitor import Monitor, human_bytes, human_si


@pytest.fixture
def real_local_http(monkeypatch):
    """Local-only HTTP (127.0.0.1) for the built-in server tests."""
    def transport(method, url, headers, data, timeout, stream_to=None):
        assert url.startswith("http://127.0.0.1:"), url
        return net._urllib_transport(method, url, headers, data, timeout, stream_to)
    monkeypatch.setattr(net, "transport", transport)


def _get(port, path):
    try:
        r = net.request("GET", f"http://127.0.0.1:{port}{path}", ok=tuple(range(100, 600)))
        return r.status, r.body
    except net.HttpError as ex:
        return ex.status, b""


def test_static_site_serves_and_blocks_private_files(tmp_path, real_local_http):
    root = tmp_path / "site"
    (root / "sub").mkdir(parents=True)
    (root / "index.html").write_text("<h1>Home</h1>")
    (root / ".env").write_text("SECRET=1")
    (root / "data.db").write_text("x")
    (root / "app.php").write_text("<?php echo 'src';")
    (root / "sub" / "x.txt").write_text("x")
    port = webserver.suggest_port(start=18080)
    s = {"id": 1, "name": "t", "kind": "static", "folder": str(root), "port": port, "health_path": "/"}
    m = webserver.SiteManager()
    m.start(s)
    try:
        assert _get(port, "/") == (200, b"<h1>Home</h1>")
        assert _get(port, "/.env")[0] == 404
        assert _get(port, "/data.db")[0] == 404
        assert _get(port, "/app.php")[0] == 404          # never leak PHP source when PHP isn't on
        assert _get(port, "/sub/")[0] == 403             # no folder listings
        assert _get(port, "/sub/x.txt")[0] == 200
        up, detail = m.runners[1].check()
        assert up and "HTTP 200" in detail
        with pytest.raises(OSError):                     # port busy
            webserver.SiteRunner(dict(s, id=2)).start()
        m.restart(s)
        assert _get(port, "/")[0] == 200
    finally:
        m.stop_all()
    assert not m.running(1)


def test_python_site_command(tmp_path, real_local_http):
    port = webserver.suggest_port(start=18180)
    s = {"id": 3, "name": "py", "kind": "python", "folder": str(tmp_path), "port": port, "health_path": "/",
         "command": f'"{sys.executable}" -m http.server {{port}} --bind 127.0.0.1'}
    (tmp_path / "index.html").write_text("py")
    m = webserver.SiteManager()
    m.start(s)
    try:
        for _ in range(50):
            if m.runners[3].check()[0]:
                break
            time.sleep(0.1)
        assert m.runners[3].check()[0]
    finally:
        m.stop_all()


def test_health_check_auto_restarts_crashed_site(engine, tmp_path, real_local_http):
    root = tmp_path / "s"
    root.mkdir()
    (root / "index.html").write_text("ok")
    port = webserver.suggest_port(start=18280)
    sid = engine.db.save_site({"name": "Blog", "kind": "static", "folder": str(root), "port": port,
                               "autostart": 1, "auto_restart": 1, "health_path": "/"})
    engine.site_start(engine.db.site(sid))
    r = engine.sites.runners[sid]
    r.server.shutdown()                                   # simulate a crash
    r.server.server_close()
    r.server = None
    text = engine.health_check()
    assert "restarted" in text and "UP" in text
    assert engine.sites.running(sid)
    assert engine.db.activity(search="Auto-restarted")


def test_monitor_and_units():
    m = Monitor()
    a = m.sample()
    b = m.sample()
    assert a["ok"] and 0 <= b["ram"] <= 100
    assert human_bytes(1536) == "1.5 KB" and human_si(10 * 1000 ** 3) == "10.00 GB"


def test_sqlite_tool(tmp_path):
    p = str(tmp_path / "site.db")
    sitedb.create(p)
    with pytest.raises(FileExistsError):
        sitedb.create(p)
    n, bk = sitedb.execute(p, "CREATE TABLE t (id INTEGER, name TEXT); INSERT INTO t VALUES (1, 'a');")
    assert bk and "backup" in bk
    assert sitedb.tables(p) == ["t"]
    cols, rows = sitedb.query(p, "SELECT * FROM t")
    assert cols == ["id", "name"] and rows == [(1, "a")]
    with pytest.raises(PermissionError):
        sitedb.query(p, "DELETE FROM t")
    with pytest.raises(Exception):
        sitedb.query(p, "WITH x AS (SELECT 1) DELETE FROM t")
