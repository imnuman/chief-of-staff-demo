"""Approve / Reject buttons in Telegram, bridged to the agent's permission callback."""

from __future__ import annotations

import asyncio
import itertools
import logging
from typing import Protocol

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

log = logging.getLogger(__name__)
CALLBACK_PREFIX = "appr"


class MessageSender(Protocol):
    async def send_message(self, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> object: ...


def keyboard(request_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Approve", callback_data=f"{CALLBACK_PREFIX}:{request_id}:yes"),
                InlineKeyboardButton("❌ Reject", callback_data=f"{CALLBACK_PREFIX}:{request_id}:no"),
            ]
        ]
    )


def parse_callback(data: str) -> tuple[str, bool] | None:
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != CALLBACK_PREFIX or parts[2] not in {"yes", "no"}:
        return None
    return parts[1], parts[2] == "yes"


class TelegramApprover:
    """Posts each pending action to the owner's chat and waits for a tap."""

    def __init__(self, sender: MessageSender, chat_id: int, timeout_s: float) -> None:
        self._sender = sender
        self._chat_id = chat_id
        self._timeout_s = timeout_s
        self._pending: dict[str, asyncio.Future[bool]] = {}
        self._ids = itertools.count(1)

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    async def __call__(self, summary: str) -> bool:
        request_id = str(next(self._ids))
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self._sender.send_message(self._chat_id, f"Approval needed\n\n{summary}", reply_markup=keyboard(request_id))
            return await asyncio.wait_for(future, timeout=self._timeout_s)
        except asyncio.TimeoutError:
            log.info("approval %s timed out", request_id)
            await self._sender.send_message(self._chat_id, "⏱ No answer, so I did not do it.")
            return False
        finally:
            self._pending.pop(request_id, None)

    def resolve(self, request_id: str, approved: bool) -> bool:
        """Record the owner's answer. Returns False if the request is unknown or already answered."""
        future = self._pending.get(request_id)
        if future is None or future.done():
            return False
        future.set_result(approved)
        return True
