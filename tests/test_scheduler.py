from datetime import datetime

from cfpanel import scheduler


def test_next_run():
    t = datetime(2026, 12, 3, 2, 0)                 # a Thursday
    assert scheduler.next_run({"every": "daily", "at_time": "03:00"}, t) == "2026-12-03 03:00:00"
    assert scheduler.next_run({"every": "daily", "at_time": "01:00"}, t) == "2026-12-04 01:00:00"
    assert scheduler.next_run({"every": "weekly", "at_time": "03:00", "weekday": 6}, t) == "2026-12-06 03:00:00"
    assert scheduler.next_run({"every": "weekly", "at_time": "01:00", "weekday": 3}, t) == "2026-12-10 01:00:00"
    assert scheduler.next_run({"every": "hourly", "hours": 6}, t) == "2026-12-03 08:00:00"


def test_due_and_run_due(engine, fake, tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a.txt").write_text("x")
    sid = engine.add_schedule({"name": "Nightly", "kind": "r2_backup", "every": "daily", "at_time": "03:00",
                               "params": {"folder": str(tmp_path / "s"), "bucket": "site-backups", "name": "s"}})
    engine.add_schedule({"name": "DNS copy", "kind": "dns_backup", "every": "daily", "at_time": "04:00", "params": {}})
    engine.add_schedule({"name": "Paused", "kind": "health_check", "every": "hourly", "hours": 1, "enabled": 0})
    later = datetime(2099, 1, 1)
    assert {s["name"] for s in scheduler.due(engine.db.schedules(), later)} == {"Nightly", "DNS copy"}
    ran = engine.run_due(later)
    assert all(ok for _, ok, _ in ran), ran
    job = [s for s in engine.db.schedules() if s["id"] == sid][0]
    assert job["last_result"].startswith("Saved backups/s/") and job["next_run"] > job["last_run"][:10]
    assert any(k[1].startswith("backups/s/") for k in fake.objects)


def test_failed_job_is_logged(engine, fake):
    engine.add_schedule({"name": "Bad", "kind": "r2_backup", "every": "daily", "at_time": "03:00",
                         "params": {"folder": "/no/such/folder", "bucket": "site-backups"}})
    ran = engine.run_due(datetime(2099, 1, 1))
    assert ran[0][1] is False
    assert engine.db.activity(search="FAILED")
    assert engine.db.backups()[0]["ok"] == 0
