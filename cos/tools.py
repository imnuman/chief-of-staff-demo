"""In-process MCP servers that expose the sandbox to the agents.

Three servers, one per system: mail, calendar, odoo. Tool names reach Claude as
``mcp__<server>__<tool>``, which is what ``cos.policy`` matches on.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig

from cos.sandbox_store import SandboxRepository

log = logging.getLogger(__name__)
Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def _ok(payload: Any) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, default=list, indent=1)}]}


def _error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": f"Error: {message}"}], "is_error": True}


def _safe(fn: Callable[[dict[str, Any]], Any]) -> Handler:
    """Run a tool body; turn bad input into a tool error instead of crashing the agent loop."""

    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        try:
            return _ok(fn(args))
        except (KeyError, ValueError, TypeError) as exc:
            log.info("tool input rejected: %s", exc)
            return _error(str(exc).strip("'\""))

    return handler


def _summary(message: Any) -> dict[str, Any]:
    return {k: message[k] for k in ("id", "from", "subject", "received")}


def build_mail_tools(repo: SandboxRepository) -> list[SdkMcpTool[Any]]:
    list_unread = tool("list_unread", "List unread emails (sender, subject, time), newest first.", {})(
        _safe(lambda _a: [_summary(m) for m in repo.list_unread()])
    )
    get_message = tool("get_message", "Read one email in full by id.", {"message_id": str})(
        _safe(lambda a: dict(repo.get_message(a["message_id"])))
    )
    create_draft = tool(
        "create_draft",
        "Save a reply as a DRAFT. Nothing is sent. Returns the draft id.",
        {"to": str, "subject": str, "body": str, "reply_to": str},
    )(_safe(lambda a: dict(repo.create_draft(a["to"], a["subject"], a["body"], a.get("reply_to") or None))))
    send_draft = tool(
        "send_draft",
        "Send a saved draft. The owner must approve in Telegram first; if refused, report that and stop.",
        {"draft_id": str},
    )(_safe(lambda a: dict(repo.send_draft(a["draft_id"]))))
    return [list_unread, get_message, create_draft, send_draft]


def build_calendar_tools(repo: SandboxRepository) -> list[SdkMcpTool[Any]]:
    list_events = tool("list_events", "List upcoming calendar events.", {})(_safe(lambda _a: [dict(e) for e in repo.list_events()]))
    find_free = tool(
        "find_free_slots",
        "Find free slots on a day (YYYY-MM-DD) between 09:00 and 18:00 UTC.",
        {"day": str, "duration_minutes": int},
    )(_safe(lambda a: repo.find_free_slots(a["day"], int(a["duration_minutes"]))))
    book = tool(
        "book_meeting",
        "Book a meeting. The owner must approve in Telegram first. start is ISO 8601 UTC, e.g. 2026-12-24T10:00:00Z.",
        {"title": str, "start": str, "duration_minutes": int, "attendees": list},
    )(_safe(lambda a: dict(repo.book_meeting(a["title"], a["start"], int(a["duration_minutes"]), list(a.get("attendees") or [])))))
    return [list_events, find_free, book]


def build_odoo_tools(repo: SandboxRepository) -> list[SdkMcpTool[Any]]:
    waiting = tool("list_waiting", "List Odoo approvals and tasks waiting on the owner, earliest due first.", {})(
        _safe(lambda _a: [dict(r) for r in repo.list_waiting()])
    )
    get_record = tool("get_record", "Read one Odoo record by id.", {"record_id": str})(_safe(lambda a: dict(repo.get_record(a["record_id"]))))
    approve = tool(
        "approve_request",
        "Approve an Odoo request. This connection is read-only, so the policy refuses it.",
        {"record_id": str},
    )(_safe(lambda a: {"refused": a["record_id"]}))
    return [waiting, get_record, approve]


def build_servers(repo: SandboxRepository) -> dict[str, McpSdkServerConfig]:
    return {
        "mail": create_sdk_mcp_server("mail", tools=build_mail_tools(repo)),
        "calendar": create_sdk_mcp_server("calendar", tools=build_calendar_tools(repo)),
        "odoo": create_sdk_mcp_server("odoo", tools=build_odoo_tools(repo)),
    }
