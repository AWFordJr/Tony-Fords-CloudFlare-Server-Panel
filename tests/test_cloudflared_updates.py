import hashlib
import os

import pytest

from cfpanel import cloudflared


def _release(fake, data, digest=True, url=None):
    h = hashlib.sha256(data).hexdigest()
    fake.release_bytes = data
    fake.release = {"tag_name": "2026.11.1", "html_url": "https://github.com/cloudflare/cloudflared/releases/tag/2026.11.1",
                    "body": f"SHA256 Checksums:\n```\ncloudflared-windows-amd64.exe: {h}\n```",
                    "assets": [{"name": "cloudflared-windows-amd64.exe", "size": len(data),
                                "digest": f"sha256:{h}" if digest else None,
                                "browser_download_url": url or "https://github.com/cloudflare/cloudflared/releases/"
                                                               "download/2026.11.1/cloudflared-windows-amd64.exe"}]}


def test_download_verifies_and_keeps_old_copy(engine, fake, monkeypatch):
    _release(fake, b"MZ fake cloudflared v2")
    monkeypatch.setattr(cloudflared, "version", lambda path=None: "2026.1.0" if os.path.exists(cloudflared.exe_path())
                        else None)
    with open(cloudflared.exe_path(), "wb") as f:
        f.write(b"old")
    r = cloudflared.download()
    assert r["version"] == "2026.11.1"
    assert open(cloudflared.exe_path(), "rb").read() == b"MZ fake cloudflared v2"
    olds = [n for n in os.listdir(cloudflared.bin_dir()) if n.endswith(".old")]
    assert olds == ["cloudflared-2026.1.0.exe.old"]


def test_bad_checksum_installs_nothing(engine, fake):
    _release(fake, b"good")
    fake.release_bytes = b"tampered"
    with pytest.raises(cloudflared.VerifyError):
        cloudflared.download()
    assert not cloudflared.installed()


def test_refuses_unofficial_url(engine, fake):
    _release(fake, b"x", url="https://evil.example.com/cloudflared.exe")
    with pytest.raises(cloudflared.VerifyError):
        cloudflared.latest_release()


def test_check_updates_only_reports(engine, fake, monkeypatch):
    _release(fake, b"x")
    monkeypatch.setattr(cloudflared, "version", lambda path=None: "2025.1.0")
    fake.app_release_tag = "v1.2.0"
    u = engine.check_updates()
    assert "2026.11.1 is available" in u["summary"] and "1.2.0" in u["summary"]
    assert not cloudflared.installed()                    # nothing was installed by the check
    assert cloudflared.newer("2026.11.1", "2026.9.0") and not cloudflared.newer("1.0.0", "1.0.0")
