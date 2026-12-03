import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _no_network(method, url, headers, data, timeout, stream_to=None):
    raise AssertionError(f"Tests must never touch the real network: {method} {url}")


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch, tmp_path):
    from cfpanel import net
    monkeypatch.setattr(net, "transport", _no_network)
    monkeypatch.setenv("CFP_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def fake(monkeypatch):
    from cfpanel import net
    from fakecf import FakeCloudflare
    f = FakeCloudflare()
    monkeypatch.setattr(net, "transport", f)
    return f


@pytest.fixture
def db():
    from cfpanel.db import DB
    d = DB()
    yield d
    d.close()


@pytest.fixture
def engine(db, fake):
    from fakecf import ACCOUNT, GOOD_TOKEN, ZONE
    from cfpanel.engine import Engine
    db.set_secret("cf_token", GOOD_TOKEN)
    db.set("cf.account_id", ACCOUNT)
    db.set("cf.zone_id", ZONE)
    db.set("cf.zone_name", "example.com")
    db.set_secret("r2_access_key", "AKFAKE")
    db.set_secret("r2_secret_key", "SKFAKE" * 6)
    e = Engine(db)
    yield e
    e.sites.stop_all()
    e.tunnel.stop()
