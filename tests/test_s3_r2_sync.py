import datetime
import os
import time

from cfpanel import s3r2, sync


def test_sigv4_matches_aws_example():
    """AWS's published example: GET /test.txt with a Range header (S3 SigV4 docs)."""
    when = datetime.datetime(2013, 5, 24, 0, 0, 0)
    headers = {"range": "bytes=0-9", "x-amz-content-sha256": s3r2.EMPTY_SHA, "x-amz-date": "20130524T000000Z"}
    auth = s3r2.sign("GET", "examplebucket.s3.amazonaws.com", "/test.txt", {}, headers, s3r2.EMPTY_SHA,
                     "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", when)
    assert auth.endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date" in auth


def _tree(tmp_path):
    root = tmp_path / "site"
    (root / "css").mkdir(parents=True)
    (root / "index.html").write_text("<h1>Hi</h1>")
    (root / "css" / "a.css").write_text("body{}")
    return root


def test_upload_list_download_delete(engine, fake, tmp_path):
    r2 = engine.r2()
    f = tmp_path / "hello world.txt"
    f.write_text("hello")
    r2.put_file("site-backups", "docs/hello world.txt", str(f))
    folders, objs = r2.list("site-backups", "")
    assert folders == ["docs/"]
    _, objs = r2.list("site-backups", "docs/")
    assert objs[0]["key"] == "docs/hello world.txt" and objs[0]["size"] == 5
    out = r2.download("site-backups", "docs/hello world.txt", str(tmp_path / "back.txt"))
    assert open(out).read() == "hello"
    r2.delete("site-backups", "docs/hello world.txt")
    assert r2.head("site-backups", "docs/hello world.txt") is None


def test_sync_is_one_way_and_never_deletes_unless_asked(engine, fake, tmp_path):
    root = _tree(tmp_path)
    r2 = engine.r2()
    fake.objects[("site-backups", "web/old.html")] = (b"old", {"modified": "2026-01-01T00:00:00.000Z"})
    plan = sync.plan_sync(r2, "site-backups", str(root), "web")
    assert {u[0] for u in plan["upload"]} == {"index.html", "css/a.css"}
    assert plan["delete"] == [] and plan["remote_only"] == 1
    res = sync.run_sync(r2, plan)
    assert res["uploaded"] == 2 and res["deleted"] == 0
    assert ("site-backups", "web/old.html") in fake.objects
    # second run: everything up to date (remote copies are newer than the local files)
    os.utime(root / "index.html", (time.time() - 10 ** 7, time.time() - 10 ** 7))
    os.utime(root / "css" / "a.css", (time.time() - 10 ** 7, time.time() - 10 ** 7))
    plan2 = sync.plan_sync(r2, "site-backups", str(root), "web")
    assert plan2["upload"] == []
    # opt-in delete lists the extra remote file, and still deletes nothing unless allowed
    plan3 = sync.plan_sync(r2, "site-backups", str(root), "web", delete_remote=True)
    assert plan3["delete"] == ["old.html"]
    sync.run_sync(r2, plan3, allow_delete=False)
    assert ("site-backups", "web/old.html") in fake.objects
    sync.run_sync(r2, plan3, allow_delete=True)
    assert ("site-backups", "web/old.html") not in fake.objects


def test_backups_are_dated_and_never_overwrite(engine, fake, tmp_path, monkeypatch):
    root = _tree(tmp_path)
    fixed = datetime.datetime(2026, 12, 3, 2, 0, 0)
    monkeypatch.setattr(sync, "backup_key", lambda name, when=None, ext=".zip":
                        f"backups/{sync.safe_name(name)}/{fixed.strftime('%Y-%m-%d_%H%M%S')}{ext}")
    a = engine.run_backup(str(root), "site-backups", "My Blog")
    b = engine.run_backup(str(root), "site-backups", "My Blog")
    assert a["key"] == "backups/My-Blog/2026-12-03_020000.zip"
    assert b["key"] == "backups/My-Blog/2026-12-03_020000-2.zip"
    assert a["files"] == 2
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(fake.objects[("site-backups", a["key"])][0]))
    assert sorted(z.namelist()) == ["css/a.css", "index.html"]
    assert len(engine.db.backups()) == 2


def test_backup_key_format():
    k = sync.backup_key("my site!", datetime.datetime(2026, 1, 2, 3, 4, 5))
    assert k == "backups/my-site/2026-01-02_030405.zip"
