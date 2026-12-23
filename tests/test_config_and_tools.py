import json

import pytest

from cos.config import ConfigError, load_settings
from cos.sandbox_store import SandboxRepository, load_sandbox
from cos.tools import build_calendar_tools, build_mail_tools, build_odoo_tools, build_servers

ENV = {"ANTHROPIC_API_KEY": "sk-test", "TELEGRAM_BOT_TOKEN": "1234567890:test-token-not-real-0000000000000000", "TELEGRAM_ALLOWED_CHAT_ID": "42"}


def test_settings_load_with_defaults():
    s = load_settings(ENV)
    assert s.allowed_chat_id == 42 and s.model == "claude-opus-5-5" and s.brief_hour_utc == 7


def test_settings_repr_hides_secrets():
    text = repr(load_settings(ENV))
    assert "sk-test" not in text and "1234567890:" not in text


@pytest.mark.parametrize("missing", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_CHAT_ID"])
def test_settings_require_secrets_and_chat(missing):
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        load_settings(env)


@pytest.mark.parametrize("override", [{"BRIEF_HOUR_UTC": "25"}, {"BRIEF_HOUR_UTC": "x"}, {"MAX_BUDGET_USD": "lots"}])
def test_settings_reject_bad_values(override):
    with pytest.raises(ConfigError):
        load_settings({**ENV, **override})


def by_name(tools):
    return {t.name: t.handler for t in tools}


def payload(result):
    return json.loads(result["content"][0]["text"])


@pytest.fixture
def repo():
    return SandboxRepository(load_sandbox())


async def test_mail_tools_list_read_and_draft(repo):
    mail = by_name(build_mail_tools(repo))
    unread = payload(await mail["list_unread"]({}))
    assert unread[0]["id"] == "m-101" and "body" not in unread[0]
    assert "side-letter" in payload(await mail["get_message"]({"message_id": "m-101"}))["body"]
    draft = payload(await mail["create_draft"]({"to": "t@x.example", "subject": "Re", "body": "Hi", "reply_to": ""}))
    assert draft["status"] == "draft" and draft["reply_to"] is None
    assert payload(await mail["send_draft"]({"draft_id": draft["id"]}))["status"] == "sent"


async def test_tool_errors_are_reported_not_raised(repo):
    mail = by_name(build_mail_tools(repo))
    result = await mail["get_message"]({"message_id": "nope"})
    assert result["is_error"] is True and "unknown message" in result["content"][0]["text"]


async def test_calendar_and_odoo_tools(repo):
    cal = by_name(build_calendar_tools(repo))
    assert payload(await cal["list_events"]({}))[0]["id"] == "c-201"
    slots = payload(await cal["find_free_slots"]({"day": "2026-12-23", "duration_minutes": 30}))
    assert slots
    booked = payload(await cal["book_meeting"]({"title": "Call", "start": slots[0]["start"], "duration_minutes": 30, "attendees": ["a@x.example"]}))
    assert booked["title"] == "Call"
    odoo = by_name(build_odoo_tools(repo))
    assert [r["id"] for r in payload(await odoo["list_waiting"]({}))][0] == "od-301"
    assert payload(await odoo["get_record"]({"record_id": "od-302"}))["amount"] == "EUR 6,850"


def test_build_servers_names(repo):
    assert set(build_servers(repo)) == {"mail", "calendar", "odoo"}
