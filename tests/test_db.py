import json
import os


def test_settings_and_secrets(db):
    db.set("x", {"a": 1})
    assert db.get("x") == {"a": 1}
    db.set_secret("cf_token", "SECRET-TOKEN-123")
    assert db.secret("cf_token") == "SECRET-TOKEN-123"
    raw = db.rows("SELECT value FROM secrets")[0]["value"]
    assert "SECRET-TOKEN-123" not in raw              # never stored as readable text
    db.set_secret("cf_token", "")
    assert db.secret("cf_token") == ""


def test_export_never_has_secrets_and_import_pauses_jobs(db, tmp_path):
    db.set_secret("cf_token", "TOPSECRET")
    db.set_secret("tunnel_token", "TUNNELSECRET")
    db.set("cf.zone_name", "example.com")
    db.set("agreement.version", "x")
    db.save_site({"name": "Blog", "kind": "static", "folder": "C:/site", "port": 8080, "autostart": 1})
    db.save_schedule({"name": "Nightly", "kind": "r2_backup", "every": "daily", "at_time": "03:00",
                      "params": {"folder": "C:/site", "bucket": "b"}, "enabled": 1})
    data = db.export_settings()
    text = json.dumps(data)
    assert "TOPSECRET" not in text and "TUNNELSECRET" not in text and "agreement" not in text
    from cfpanel.db import DB
    other = DB(str(tmp_path / "other.db"))
    n = other.import_settings(data)
    assert n >= 3
    assert other.get("cf.zone_name") == "example.com"
    assert other.schedules()[0]["enabled"] == 0
    assert other.secret("cf_token") == ""
    other.close()


def test_backups_never_overwrite(db):
    a = db.backup("t")
    b = db.backup("t")
    assert a != b and os.path.exists(a) and os.path.exists(b)


def test_activity_chat_notes_usage_metrics(db):
    db.log("dns", "Added A www", "detail")
    db.log("r2", "Backup FAILED", "x", ok=False)
    assert db.activity(area="dns")[0]["action"] == "Added A www"
    assert db.activity(search="FAILED")[0]["ok"] == 0
    cid = db.add_chat("assistant", "hi", {"actions": [{"action": "health_check"}]})
    db.update_chat_meta(cid, {"actions": [{"action": "health_check", "status": "done"}]})
    assert db.chat()[0]["meta"]["actions"][0]["status"] == "done"
    db.add_note("My main site is the blog")
    assert db.notes()[0]["note"].startswith("My main")
    db.add_ai_usage(12.5)
    db.add_ai_usage(7.5)
    u = db.ai_usage()
    assert u["neurons"] == 20 and u["requests"] == 2
    db.add_metric(10, 20, 30, 1, 2)
    assert len(db.metrics()) == 1
