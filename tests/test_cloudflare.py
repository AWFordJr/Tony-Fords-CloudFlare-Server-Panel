import json
import os

import pytest

from cfpanel import cfapi, pagesdeploy, wafrules
from cfpanel.blake3py import blake3


def test_token_check_accounts_zones_permissions(engine, fake):
    cf = engine.cf()
    assert cf.verify_token()["status"] == "active"
    assert cf.accounts()[0]["name"] == "Example Account"
    assert cf.zones()[0]["name"] == "example.com"
    fake.denied.add("/access/apps")
    perms = dict((n, ok) for n, ok, _ in cf.check_permissions(engine.zone_id))
    assert perms["DNS"] and perms["Tunnels"] and perms["R2 storage"] and perms["Workers AI"]
    assert perms["Zero Trust Access"] is False
    # nothing was changed by the check
    assert all(m == "GET" or p.endswith("/graphql") for m, _, p, _ in fake.calls)


def test_bad_token_message(db, fake):
    cf = cfapi.CF("wrong", "")
    with pytest.raises(cfapi.CFError) as e:
        cf.verify_token()
    assert "refused" in str(e.value)


def test_dns_changes_always_back_up_first(engine, fake):
    engine.dns_add({"type": "A", "name": "www.example.com", "content": "192.0.2.10", "proxied": True})
    rid = next(iter(fake.dns))
    engine.dns_update(rid, {"type": "A", "name": "www.example.com", "content": "192.0.2.11", "proxied": False})
    assert fake.dns[rid]["content"] == "192.0.2.11" and fake.dns[rid]["proxied"] is False
    engine.dns_delete(rid, "A www")
    assert fake.dns == {}
    folder = os.path.join(os.environ["CFP_DATA_DIR"], "backups", "dns")
    files = sorted(os.listdir(folder))
    assert len(files) == 3 and any("before-delete" in f for f in files)
    with open(os.path.join(folder, [f for f in files if "before-delete" in f][0])) as f:
        assert json.load(f)["records"][0]["content"] == "192.0.2.11"


def test_tunnel_create_route_and_status(engine, fake):
    t = engine.tunnel_create("home-server")
    assert engine.db.secret("tunnel_token").startswith("eyJ")
    engine.tunnel_route("blog.example.com", "localhost:8080")
    cfg = fake.tunnel_configs[t["id"]]["ingress"]
    assert cfg[0] == {"hostname": "blog.example.com", "service": "http://localhost:8080", "originRequest": {}}
    assert cfg[-1] == {"service": "http_status:404"}
    rec = list(fake.dns.values())[0]
    assert rec["type"] == "CNAME" and rec["content"] == f"{t['id']}.cfargotunnel.com" and rec["proxied"]
    engine.tunnel_route("blog.example.com", "http://localhost:8081")     # re-route keeps one DNS record
    assert len(fake.dns) == 1
    assert engine.tunnel_status()["status"] == "inactive"
    engine.tunnel_unroute("blog.example.com")
    assert fake.tunnel_configs[t["id"]]["ingress"] == [{"service": "http_status:404"}]


def test_firewall_templates_and_free_limits(engine, fake):
    cf = engine.cf()
    r = wafrules.build("block_countries", countries="cn, ru")
    assert r["rule"]["expression"] == '(ip.src.country in {"CN" "RU"})'
    cf.add_phase_rule(engine.zone_id, r["phase"], r["rule"])            # creates the entrypoint (PUT)
    b = wafrules.build("block_bad_bots")
    cf.add_phase_rule(engine.zone_id, b["phase"], b["rule"])            # adds to it (POST)
    rid, rules = cf.phase_rules(engine.zone_id, "http_request_firewall_custom")
    assert len(rules) == 2 and "not cf.client.bot" in rules[1]["expression"]
    rl = wafrules.build("rate_limit_login", path="wp-login.php", requests=5)
    assert rl["rule"]["ratelimit"]["period"] == 10 and rl["rule"]["ratelimit"]["mitigation_timeout"] == 10
    with pytest.raises(ValueError):
        wafrules.build("block_countries", countries="Canada")
    cf.delete_phase_rule(engine.zone_id, rid, rules[0]["id"])
    assert len(cf.phase_rules(engine.zone_id, "http_request_firewall_custom")[1]) == 1


def test_settings_cache_access_turnstile(engine, fake):
    cf = engine.cf()
    assert cf.setting(engine.zone_id, "ssl") == "full"
    cf.set_setting(engine.zone_id, "always_use_https", "on")
    assert fake.settings["always_use_https"] == "on"
    cf.purge_urls(engine.zone_id, [f"https://example.com/{i}" for i in range(65)])
    assert len(fake.purged) == 3                         # 30 per call
    app = cf.access_protect("example.com/admin", ["me@example.com"])
    assert app["type"] == "self_hosted" and fake.idps[0]["type"] == "onetimepin"
    assert app["policies"][0]["include"] == [{"email": {"email": "me@example.com"}}]
    w = cf.turnstile_create("Form", ["example.com"])
    assert w["sitekey"].startswith("0x4")


def test_analytics_and_r2_usage(engine, fake):
    rows = engine.cf().zone_analytics(engine.zone_id, 7)
    assert len(rows) == 7 and rows[0]["requests"] == 1000 and rows[-1]["uniques"] == 350
    u = engine.r2_usage()
    assert u["storage_bytes"] == 2_000_001_000           # newest sample per bucket only
    assert u["class_a"] == 1500 and u["class_b"] == 5000
    ok, msg = engine.r2_room_for(9_000_000_000)
    assert not ok and "over the free" in msg
    ok, msg = engine.r2_room_for(1000)
    assert ok and msg == ""


def test_blake3_known_values():
    assert blake3(b"").hex() == "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262"
    assert blake3(b"abc").hex() == "6437b3ac38465133ffb63b75273a8db548c558465d79db03fd359c6cd5bd9d85"
    data = bytes(i % 251 for i in range(3072))
    assert len(blake3(data)) == 32


def test_pages_direct_upload(engine, fake, tmp_path):
    site = tmp_path / "pub"
    site.mkdir()
    (site / "index.html").write_text("<h1>Hello</h1>")
    (site / "about.html").write_text("<p>About</p>")
    (site / "_headers").write_text("/*\n  X-Frame-Options: DENY\n")
    (site / ".git").mkdir()
    (site / ".git" / "config").write_text("secret")
    r = pagesdeploy.deploy(engine.cf(), "my-site", str(site))
    assert r["files"] == 2 and r["uploaded"] == 2 and r["problems"] == []
    man = fake.manifests[-1]
    assert set(man) == {"/index.html", "/about.html"} and all(len(h) == 32 for h in man.values())
    r2 = pagesdeploy.deploy(engine.cf(), "my-site", str(site))     # same files: nothing uploaded again
    assert r2["uploaded"] == 0
    assert engine.cf().pages_deployments("my-site")[0]["url"].startswith("https://new.")
    assert engine.cf().pages_rollback("my-site", "dep1")["rolled_back"]


def test_email_routing_view(engine, fake):
    o = engine.cf().email_routing(engine.zone_id)
    assert o["settings"]["enabled"] and o["rules"][0]["name"] == "Hello" and o["addresses"]
