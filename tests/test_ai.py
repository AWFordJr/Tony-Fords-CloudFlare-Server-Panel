import json

import pytest

from cfpanel import ai


def test_redact_hides_secrets_and_ips():
    s = ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789ABCD token=supersecret "
         "eyJhIjoiYWJjIiwidCI6IjEyMyJ9 key 0123456789abcdef0123456789abcdef from 203.0.113.9 to 127.0.0.1:8080")
    r = ai.redact(s)
    assert "abcdefghijklmnopqrstuvwxyz" not in r and "supersecret" not in r and "eyJhIjoi" not in r
    assert "0123456789abcdef0123456789abcdef" not in r and "203.0.113.9" not in r
    assert "127.0.0.1:8080" in r


def test_parse_reply_keeps_only_known_actions():
    text = ('Do this:\n```actions\n[{"action":"health_check","why":"see"},{"action":"rm_rf","params":{}},'
            '{"action":"dns_delete","params":{"type":"A","name":"old"}}]\n```\nDone.')
    body, acts = ai.parse_reply(text)
    assert [a["action"] for a in acts] == ["health_check", "dns_delete"]
    assert acts[1]["risk"] == "danger" and "```" not in body and body.startswith("Do this")


def test_ask_sends_only_picked_text_and_never_runs_actions(engine, fake):
    engine.db.set("ai.include_summary", False)
    fake.ai_reply = ('Back up nightly.\n```actions\n[{"action":"schedule_job","params":{"kind":"r2_backup",'
                     '"name":"Nightly","every":"daily","at_time":"03:00","params":{"folder":"C:/site","bucket":'
                     '"site-backups"}}}]\n```')
    h = ai.Helper(engine.db, engine)
    r = h.ask("help me back up", attachment="log line with token=abc123secret from 198.51.100.7")
    assert r["actions"][0]["action"] == "schedule_job"
    assert engine.db.schedules() == []                   # proposing does nothing
    sent = json.dumps(fake.ai_calls[0]["body"])
    assert "abc123secret" not in sent and "198.51.100.7" not in sent and "help me back up" in sent
    assert "panel summary" not in sent
    assert fake.ai_calls[0]["model"] == ai.DEFAULT_MODEL
    # usage counted from Cloudflare's token usage
    expected = ai.neurons(ai.DEFAULT_MODEL, 500, 100)
    assert abs(engine.db.ai_usage()["neurons"] - expected) < 1e-6
    # the person approves: now it runs
    res = ai.run_action(engine, r["actions"][0])
    assert "Scheduled" in res and engine.db.schedules()[0]["kind"] == "r2_backup"
    assert engine.db.activity(area="helper")[0]["source"] == "you (approved)"


def test_budget_stops_before_cap(engine, fake):
    h = ai.Helper(engine.db, engine)
    engine.db.set("ai.daily_cap", 500)
    engine.db.add_ai_usage(499.9)
    with pytest.raises(ai.BudgetError):
        h.ask("hello")
    assert fake.ai_calls == []                           # nothing sent
    # Cloudflare's own count is respected too (account-wide usage)
    engine.db.set("ai.daily_cap", 9000)
    fake.ai_neurons_today = 8999.0
    h2 = ai.Helper(engine.db, engine)
    with pytest.raises(ai.BudgetError):
        h2.ask("hello")
    assert fake.ai_calls == []


def test_cap_never_above_free_allowance(engine):
    engine.db.set("ai.daily_cap", 50000)
    assert ai.Helper(engine.db, engine).cap() == 10000
    engine.db.set("ai.model", "@cf/some/paid-model")
    assert ai.Helper(engine.db, engine).model() == ai.DEFAULT_MODEL


def test_helper_off(engine, fake):
    engine.db.set("ai.enabled", False)
    with pytest.raises(ai.BudgetError):
        ai.Helper(engine.db, engine).ask("hi")


def test_summary_has_no_secrets(engine):
    engine.db.set_secret("tunnel_token", "eyJsecretTunnelTokenValue")
    engine.db.save_site({"name": "Blog", "kind": "static", "folder": "C:/blog", "port": 8080, "autostart": 1})
    s = engine.summary()
    assert "Blog" in s and "8080" in s
    assert "TTTT" not in s and "eyJsecret" not in s and "SKFAKE" not in s


def test_dns_delete_action_needs_exactly_one_match(engine, fake):
    engine.dns_add({"type": "A", "name": "old.example.com", "content": "192.0.2.1", "proxied": True})
    a = {"action": "dns_delete", "params": {"type": "TXT", "name": "old"}}
    with pytest.raises(ValueError):
        ai.run_action(engine, a)
    ai.run_action(engine, {"action": "dns_delete", "params": {"type": "A", "name": "old"}})
    assert fake.dns == {}


def test_setting_action_is_limited(engine, fake):
    with pytest.raises(ValueError):
        ai.run_action(engine, {"action": "zone_setting", "params": {"setting": "ssl", "value": "off"}})
    ai.run_action(engine, {"action": "zone_setting", "params": {"setting": "security_level", "value": "under_attack"}})
    assert fake.settings["security_level"] == "under_attack"


def test_firewall_and_backup_actions(engine, fake, tmp_path):
    ai.run_action(engine, {"action": "add_firewall_rule", "params": {"template": "block_probes"}})
    assert fake.rulesets["http_request_firewall_custom"]["rules"]
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a.txt").write_text("x")
    out = ai.run_action(engine, {"action": "run_backup", "params": {"folder": str(tmp_path / "s"),
                                                                     "bucket": "site-backups", "name": "s"}})
    assert "backups/s/" in out
