import pytest

from cos.policy import Decision, decide, describe_action


@pytest.mark.parametrize(
    "tool",
    [
        "mcp__mail__list_unread",
        "mcp__mail__get_message",
        "mcp__mail__create_draft",
        "mcp__calendar__list_events",
        "mcp__calendar__find_free_slots",
        "mcp__odoo__list_waiting",
        "mcp__odoo__get_record",
    ],
)
def test_read_and_draft_tools_are_allowed(tool):
    assert decide(tool) is Decision.ALLOW


@pytest.mark.parametrize("tool", ["mcp__mail__send_draft", "mcp__calendar__book_meeting"])
def test_outbound_actions_need_human_approval(tool):
    assert decide(tool) is Decision.ASK


def test_odoo_writes_are_always_denied():
    assert decide("mcp__odoo__approve_request") is Decision.DENY


@pytest.mark.parametrize("tool", ["Bash", "Write", "WebFetch", "mcp__other__anything", ""])
def test_unknown_tools_are_denied(tool):
    assert decide(tool) is Decision.DENY


def test_describe_send_draft_shows_recipient_and_subject():
    text = describe_action(
        "mcp__mail__send_draft",
        {"draft_id": "d-1"},
        {"d-1": {"to": "tunde@kolanut-ventures.example", "subject": "Re: Fund III", "body": "Hi Tunde"}},
    )
    assert "tunde@kolanut-ventures.example" in text
    assert "Re: Fund III" in text
    assert "Hi Tunde" in text


def test_describe_send_unknown_draft_says_so():
    text = describe_action("mcp__mail__send_draft", {"draft_id": "nope"}, {})
    assert "unknown draft" in text.lower()


def test_describe_booking_shows_time_and_attendees():
    text = describe_action(
        "mcp__calendar__book_meeting",
        {"title": "Fund III side letter", "start": "2026-12-24T10:00:00Z", "duration_minutes": 30, "attendees": ["a@x.example"]},
        {},
    )
    assert "Fund III side letter" in text
    assert "2026-12-24T10:00:00Z" in text
    assert "a@x.example" in text
