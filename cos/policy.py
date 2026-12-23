"""Tool permission policy: what agents may do on their own, what needs a human, what is never allowed.

Deny by default. Anything not listed here (built-in tools such as Bash or Write,
other MCP servers) is refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any


class Decision(Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


# Reads and drafts change nothing outside the sandbox, so agents run them freely.
AUTO_ALLOWED: frozenset[str] = frozenset(
    {
        "mcp__mail__list_unread",
        "mcp__mail__get_message",
        "mcp__mail__create_draft",
        "mcp__calendar__list_events",
        "mcp__calendar__find_free_slots",
        "mcp__odoo__list_waiting",
        "mcp__odoo__get_record",
    }
)

# Anything that leaves the building waits for the owner's tap in Telegram.
NEEDS_APPROVAL: frozenset[str] = frozenset({"mcp__mail__send_draft", "mcp__calendar__book_meeting"})

# The ERP connection is read-only. Writes are refused even with approval.
ALWAYS_DENIED: frozenset[str] = frozenset({"mcp__odoo__approve_request"})

DENY_MESSAGES: Mapping[str, str] = {
    "mcp__odoo__approve_request": "Odoo access is read-only. Approve it in Odoo yourself.",
}


def decide(tool_name: str) -> Decision:
    """Return the policy decision for one tool call."""
    if tool_name in AUTO_ALLOWED:
        return Decision.ALLOW
    if tool_name in NEEDS_APPROVAL:
        return Decision.ASK
    return Decision.DENY


def deny_message(tool_name: str) -> str:
    return DENY_MESSAGES.get(tool_name, f"Tool '{tool_name}' is not permitted for this assistant.")


def describe_action(tool_name: str, tool_input: Mapping[str, Any], drafts: Mapping[str, Mapping[str, Any]]) -> str:
    """Render a pending action as plain text for the approval prompt."""
    if tool_name == "mcp__mail__send_draft":
        draft = drafts.get(str(tool_input.get("draft_id", "")))
        if draft is None:
            return f"Send email: unknown draft '{tool_input.get('draft_id')}'"
        return f"📧 Send email\nTo: {draft['to']}\nSubject: {draft['subject']}\n\n{draft['body']}"
    if tool_name == "mcp__calendar__book_meeting":
        attendees = ", ".join(tool_input.get("attendees") or []) or "(none)"
        return (
            f"📅 Book meeting\nTitle: {tool_input.get('title')}\nStart: {tool_input.get('start')}"
            f"\nDuration: {tool_input.get('duration_minutes')} min\nAttendees: {attendees}"
        )
    return f"{tool_name}\n{dict(tool_input)}"
