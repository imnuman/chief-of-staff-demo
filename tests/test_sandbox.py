from datetime import datetime, timezone

import pytest

from cos.sandbox_store import SandboxRepository, load_sandbox

NOW = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)


@pytest.fixture
def repo():
    return SandboxRepository(load_sandbox())


def test_unread_mail_excludes_read_messages(repo):
    ids = [m["id"] for m in repo.list_unread()]
    assert "m-105" not in ids
    assert ids[0] == "m-101"  # newest first


def test_get_message_unknown_raises(repo):
    with pytest.raises(KeyError):
        repo.get_message("m-999")


def test_create_draft_does_not_mutate_previous_snapshot(repo):
    before = repo.snapshot
    draft = repo.create_draft(to="t@x.example", subject="Re: hi", body="Hello", reply_to="m-101")
    assert draft["id"].startswith("d-")
    assert repo.snapshot is not before
    assert before.drafts == ()
    assert repo.get_draft(draft["id"])["status"] == "draft"


def test_create_draft_rejects_blank_fields(repo):
    with pytest.raises(ValueError):
        repo.create_draft(to=" ", subject="s", body="b")
    with pytest.raises(ValueError):
        repo.create_draft(to="t@x.example", subject="s", body="")


def test_send_draft_marks_sent_once(repo):
    draft = repo.create_draft(to="t@x.example", subject="s", body="b")
    sent = repo.send_draft(draft["id"])
    assert sent["status"] == "sent"
    with pytest.raises(ValueError):
        repo.send_draft(draft["id"])


def test_send_unknown_draft_raises(repo):
    with pytest.raises(KeyError):
        repo.send_draft("d-404")


def test_free_slots_skip_busy_times(repo):
    slots = repo.find_free_slots(day="2026-12-23", duration_minutes=60)
    starts = [s["start"] for s in slots]
    assert "2026-12-23T09:00:00Z" not in starts  # portfolio ops weekly
    assert "2026-12-23T10:00:00Z" in starts


def test_free_slots_validate_input(repo):
    with pytest.raises(ValueError):
        repo.find_free_slots(day="not-a-date", duration_minutes=30)
    with pytest.raises(ValueError):
        repo.find_free_slots(day="2026-12-23", duration_minutes=0)


def test_book_meeting_adds_event_and_blocks_slot(repo):
    event = repo.book_meeting(title="Side letter call", start="2026-12-23T10:00:00Z", duration_minutes=30, attendees=["t@x.example"])
    assert event["id"].startswith("c-")
    starts = [s["start"] for s in repo.find_free_slots(day="2026-12-23", duration_minutes=60)]
    assert "2026-12-23T10:00:00Z" not in starts


def test_book_meeting_rejects_overlap(repo):
    with pytest.raises(ValueError):
        repo.book_meeting(title="Clash", start="2026-12-23T09:30:00Z", duration_minutes=30, attendees=[])


def test_odoo_waiting_only_returns_items_waiting_on_owner(repo):
    items = repo.list_waiting()
    assert {i["id"] for i in items} == {"od-301", "od-302", "od-303"}
    assert items[0]["id"] == "od-301"  # earliest due first


def test_odoo_get_record(repo):
    assert repo.get_record("od-304")["state"] == "in_progress"
    with pytest.raises(KeyError):
        repo.get_record("od-999")
