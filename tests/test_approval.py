import asyncio

import pytest
from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ToolPermissionContext

from cos.approval import make_permission_handler
from cos.telegram_approver import TelegramApprover, parse_callback

CTX = ToolPermissionContext(signal=None, suggestions=[])
DRAFTS = {"d-1": {"to": "t@x.example", "subject": "Re: Fund III", "body": "Hi"}}


def approver_returning(value=None, exc=None):
    seen: list[str] = []

    async def approver(summary: str) -> bool:
        seen.append(summary)
        if exc:
            raise exc
        return value

    return approver, seen


async def test_reads_are_allowed_without_asking():
    approver, seen = approver_returning(False)
    handler = make_permission_handler(approver, lambda: DRAFTS)
    assert isinstance(await handler("mcp__mail__list_unread", {}, CTX), PermissionResultAllow)
    assert seen == []


async def test_send_asks_owner_and_allows_on_yes():
    approver, seen = approver_returning(True)
    handler = make_permission_handler(approver, lambda: DRAFTS)
    result = await handler("mcp__mail__send_draft", {"draft_id": "d-1"}, CTX)
    assert isinstance(result, PermissionResultAllow)
    assert "Re: Fund III" in seen[0]


async def test_send_is_denied_when_owner_rejects():
    approver, _ = approver_returning(False)
    handler = make_permission_handler(approver, lambda: DRAFTS)
    result = await handler("mcp__mail__send_draft", {"draft_id": "d-1"}, CTX)
    assert isinstance(result, PermissionResultDeny)
    assert "did not approve" in result.message


async def test_timeout_counts_as_rejection():
    approver, _ = approver_returning(exc=asyncio.TimeoutError())
    handler = make_permission_handler(approver, lambda: DRAFTS)
    assert isinstance(await handler("mcp__calendar__book_meeting", {"title": "x"}, CTX), PermissionResultDeny)


async def test_odoo_write_and_unknown_tools_are_denied_without_asking():
    approver, seen = approver_returning(True)
    handler = make_permission_handler(approver, lambda: DRAFTS)
    odoo = await handler("mcp__odoo__approve_request", {"record_id": "od-301"}, CTX)
    bash = await handler("Bash", {"command": "ls"}, CTX)
    assert isinstance(odoo, PermissionResultDeny) and "read-only" in odoo.message
    assert isinstance(bash, PermissionResultDeny)
    assert seen == []


class FakeSender:
    def __init__(self):
        self.sent: list[tuple[int, str, object]] = []

    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text, reply_markup))


async def test_telegram_approver_resolves_on_button_tap():
    sender = FakeSender()
    approver = TelegramApprover(sender, chat_id=42, timeout_s=5)
    task = asyncio.create_task(approver("Send email to x"))
    await asyncio.sleep(0)
    assert approver.pending_count == 1
    chat_id, text, markup = sender.sent[0]
    assert chat_id == 42 and "Send email to x" in text
    request_id, _ = parse_callback(markup.inline_keyboard[0][0].callback_data)
    assert approver.resolve(request_id, True) is True
    assert await task is True
    assert approver.pending_count == 0
    assert approver.resolve(request_id, True) is False  # already answered


async def test_telegram_approver_times_out_to_false():
    sender = FakeSender()
    approver = TelegramApprover(sender, chat_id=42, timeout_s=0.01)
    assert await approver("Book meeting") is False
    assert "did not do it" in sender.sent[-1][1]


@pytest.mark.parametrize(
    "data,expected",
    [("appr:3:yes", ("3", True)), ("appr:3:no", ("3", False)), ("appr:3:maybe", None), ("other:3:yes", None), ("", None)],
)
def test_parse_callback(data, expected):
    assert parse_callback(data) == expected
