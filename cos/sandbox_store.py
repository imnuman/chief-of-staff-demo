"""Sandbox stand-ins for Outlook mail/calendar and Odoo.

State is an immutable snapshot. Every change builds a new snapshot, and the
repository swaps its reference. A real deployment replaces this module with
Microsoft Graph and Odoo JSON-RPC adapters behind the same methods.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any

DATA_FILE = Path(__file__).parent / "sandbox" / "data.json"
WORKDAY_START_HOUR = 9
WORKDAY_END_HOUR = 18
SLOT_STEP_MINUTES = 30


def _freeze(record: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(dict(record))


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _fmt_ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Snapshot:
    owner: Mapping[str, Any]
    mail: tuple[Mapping[str, Any], ...]
    calendar: tuple[Mapping[str, Any], ...]
    odoo: tuple[Mapping[str, Any], ...]
    drafts: tuple[Mapping[str, Any], ...] = ()


def load_sandbox(path: Path = DATA_FILE) -> Snapshot:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Snapshot(
        owner=_freeze(raw["owner"]),
        mail=tuple(_freeze(m) for m in raw["mail"]),
        calendar=tuple(_freeze(c) for c in raw["calendar"]),
        odoo=tuple(_freeze(o) for o in raw["odoo"]),
    )


def _require_text(**fields: str) -> None:
    for name, value in fields.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"'{name}' must not be empty")


class SandboxRepository:
    """Mail, calendar and ERP operations over the current snapshot."""

    def __init__(self, snapshot: Snapshot) -> None:
        self._snapshot = snapshot

    @property
    def snapshot(self) -> Snapshot:
        return self._snapshot

    @property
    def owner(self) -> Mapping[str, Any]:
        return self._snapshot.owner

    # Mail
    def list_unread(self) -> list[Mapping[str, Any]]:
        unread = [m for m in self._snapshot.mail if m["unread"]]
        return sorted(unread, key=lambda m: m["received"], reverse=True)

    def get_message(self, message_id: str) -> Mapping[str, Any]:
        return self._find(self._snapshot.mail, message_id, "message")

    def drafts_by_id(self) -> dict[str, Mapping[str, Any]]:
        return {d["id"]: d for d in self._snapshot.drafts}

    def get_draft(self, draft_id: str) -> Mapping[str, Any]:
        return self._find(self._snapshot.drafts, draft_id, "draft")

    def create_draft(self, to: str, subject: str, body: str, reply_to: str | None = None) -> Mapping[str, Any]:
        _require_text(to=to, subject=subject, body=body)
        draft = _freeze(
            {
                "id": f"d-{len(self._snapshot.drafts) + 1:03d}",
                "to": to.strip(),
                "subject": subject.strip(),
                "body": body.strip(),
                "reply_to": reply_to,
                "status": "draft",
            }
        )
        self._snapshot = replace(self._snapshot, drafts=(*self._snapshot.drafts, draft))
        return draft

    def send_draft(self, draft_id: str) -> Mapping[str, Any]:
        draft = self.get_draft(draft_id)
        if draft["status"] != "draft":
            raise ValueError(f"draft {draft_id} was already {draft['status']}")
        sent = _freeze({**draft, "status": "sent"})
        drafts = tuple(sent if d["id"] == draft_id else d for d in self._snapshot.drafts)
        self._snapshot = replace(self._snapshot, drafts=drafts)
        return sent

    # Calendar
    def list_events(self) -> list[Mapping[str, Any]]:
        return sorted(self._snapshot.calendar, key=lambda e: e["start"])

    def find_free_slots(self, day: str, duration_minutes: int) -> list[dict[str, str]]:
        try:
            target = date.fromisoformat(day)
        except ValueError as exc:
            raise ValueError(f"'day' must be YYYY-MM-DD, got {day!r}") from exc
        if duration_minutes <= 0 or duration_minutes > 8 * 60:
            raise ValueError("'duration_minutes' must be between 1 and 480")

        length = timedelta(minutes=duration_minutes)
        cursor = datetime(target.year, target.month, target.day, WORKDAY_START_HOUR, tzinfo=timezone.utc)
        day_end = cursor.replace(hour=WORKDAY_END_HOUR)
        slots: list[dict[str, str]] = []
        while cursor + length <= day_end:
            if not self._overlaps(cursor, cursor + length):
                slots.append({"start": _fmt_ts(cursor), "end": _fmt_ts(cursor + length)})
            cursor += timedelta(minutes=SLOT_STEP_MINUTES)
        return slots

    def book_meeting(self, title: str, start: str, duration_minutes: int, attendees: Sequence[str]) -> Mapping[str, Any]:
        _require_text(title=title, start=start)
        begin = _parse_ts(start)
        end = begin + timedelta(minutes=duration_minutes)
        if duration_minutes <= 0:
            raise ValueError("'duration_minutes' must be positive")
        if self._overlaps(begin, end):
            raise ValueError(f"{start} overlaps an existing event")
        event = _freeze(
            {
                "id": f"c-{len(self._snapshot.calendar) + 201}",
                "title": title.strip(),
                "start": _fmt_ts(begin),
                "end": _fmt_ts(end),
                "attendees": tuple(attendees),
            }
        )
        self._snapshot = replace(self._snapshot, calendar=(*self._snapshot.calendar, event))
        return event

    # Odoo (read-only)
    def list_waiting(self) -> list[Mapping[str, Any]]:
        waiting = [r for r in self._snapshot.odoo if r["state"] == "waiting_on_you"]
        return sorted(waiting, key=lambda r: r["due"])

    def get_record(self, record_id: str) -> Mapping[str, Any]:
        return self._find(self._snapshot.odoo, record_id, "Odoo record")

    # Helpers
    def _overlaps(self, begin: datetime, end: datetime) -> bool:
        return any(_parse_ts(e["start"]) < end and begin < _parse_ts(e["end"]) for e in self._snapshot.calendar)

    @staticmethod
    def _find(items: Sequence[Mapping[str, Any]], item_id: str, kind: str) -> Mapping[str, Any]:
        for item in items:
            if item["id"] == item_id:
                return item
        raise KeyError(f"unknown {kind} '{item_id}'")
