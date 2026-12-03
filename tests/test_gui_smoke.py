"""Opens the real window (needs a display, e.g. xvfb-run) against the fake Cloudflare and clicks through."""
import os
import time

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("DISPLAY") and os.name != "nt", reason="needs a display")


def _settle(app, secs=1.5):
    end = time.time() + secs
    while time.time() < end:
        app.update()
        time.sleep(0.03)


def test_click_through(fake, monkeypatch, tmp_path):
    import tkinter.messagebox as mb
    shown = []
    monkeypatch.setattr(mb, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(mb, "showinfo", lambda *a, **k: shown.append(a))
    monkeypatch.setattr(mb, "showerror", lambda *a, **k: shown.append(a))
    from fakecf import ACCOUNT, GOOD_TOKEN, ZONE
    from cfpanel import gui
    app = gui.App()
    app.db.set("tray.on", False)
    try:
        assert app.current == "agreement"
        app._accept()
        # setup: paste the token, check it
        app.show("setup")
        app.v_token.set(GOOD_TOKEN)
        app._setup_check()
        _settle(app, 2)
        assert app.db.get("cf.zone_id") == ZONE and app.db.get("cf.account_id") == ACCOUNT
        assert app.db.secret("cf_token") == GOOD_TOKEN and app.v_token.get() == ""
        assert len(app.perm_tree.get_children()) >= 8
        app.db.set_secret("r2_access_key", "AKFAKE")
        app.db.set_secret("r2_secret_key", "SKFAKE" * 6)
        # a site
        site = tmp_path / "site"
        site.mkdir()
        (site / "index.html").write_text("hi")
        from cfpanel import webserver
        port = webserver.suggest_port(start=18480)
        sid = app.db.save_site({"name": "Blog", "kind": "static", "folder": str(site), "port": port, "autostart": 0,
                                "auto_restart": 1, "health_path": "/", "hostname": ""})
        for key, _ in gui.NAV:
            app.show(key)
            _settle(app, 0.4)
        assert not [s for s in shown if "didn't work" in str(s)], shown
        app.show("sites")
        app.site_tree.selection_set(str(sid))
        app._site_do("start")
        _settle(app, 1)
        assert app.engine.sites.running(sid)
        app.show("dns")
        _settle(app, 0.5)
        app.show("analytics")
        _settle(app, 1)
        assert "requests" in app.an_totals.cget("text")
        app.show("r2")
        _settle(app, 1)
        assert app.r2_buckets.get_children() == ("site-backups",)
        # AI helper: propose a step, then approve it with one click
        fake.ai_reply = ('Let me check.\n```actions\n[{"action":"health_check","why":"See what is up"}]\n```')
        app.go_helper("Is everything OK?", "line from my log", send=True)
        _settle(app, 1.5)
        msgs = app.db.chat()
        bot = [m for m in msgs if m["role"] == "assistant"][-1]
        assert bot["meta"]["actions"][0]["status"] == "proposed"
        app._approve(bot, 0)
        _settle(app, 2)
        bot = [m for m in app.db.chat() if m["role"] == "assistant"][-1]
        assert bot["meta"]["actions"][0]["status"] == "done", bot
        assert "Blog" in bot["meta"]["actions"][0]["result"]
        app.show("activity")
        assert len(app.act_tree.get_children()) > 3
        app.show("settings")
        data = app.db.export_settings()
        assert "TTTT" not in str(data)
    finally:
        app.engine.sites.stop_all()
        app.db.close()
        app.destroy()
