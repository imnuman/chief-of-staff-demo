"""One assistant per chat: its own sandbox copy, agent session and approval buttons."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from claude_agent_sdk import ClaudeSDKClient

from cos.config import Settings
from cos.orchestrator import TurnResult, build_options, run_turn
from cos.sandbox_store import SandboxRepository, load_sandbox
from cos.telegram_approver import MessageSender, TelegramApprover

log = logging.getLogger(__name__)
ClientFactory = Callable[[Settings, SandboxRepository, TelegramApprover], ClaudeSDKClient]


def default_client_factory(settings: Settings, repo: SandboxRepository, approver: TelegramApprover) -> ClaudeSDKClient:
    return ClaudeSDKClient(build_options(settings, repo, approver))


class Assistant:
    """One conversation with the orchestrator. Turns run one at a time."""

    def __init__(self, settings: Settings, approver: TelegramApprover, client_factory: ClientFactory) -> None:
        self._settings = settings
        self.approver = approver
        self._factory = client_factory
        self._lock = asyncio.Lock()
        self._client: ClaudeSDKClient | None = None
        self.repo = SandboxRepository(load_sandbox())
        self.last_used = datetime.now(timezone.utc)

    async def ask(self, prompt: str) -> TurnResult:
        async with self._lock:
            self.last_used = datetime.now(timezone.utc)
            if self._client is None:
                self._client = self._factory(self._settings, self.repo, self.approver)
                await self._client.connect()
            result = await run_turn(self._client, prompt)
            if result.is_error:
                await self._close()
            return result

    async def reset(self) -> None:
        async with self._lock:
            await self._close()
            self.repo = SandboxRepository(load_sandbox())

    async def close(self) -> None:
        async with self._lock:
            await self._close()

    async def _close(self) -> None:
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:  # noqa: BLE001 - closing must never take the bot down
                log.exception("error while disconnecting agent client")
            self._client = None


class SessionRegistry:
    """Creates assistants on demand and shuts down idle ones to free memory."""

    def __init__(
        self,
        settings: Settings,
        sender: MessageSender,
        client_factory: ClientFactory = default_client_factory,
    ) -> None:
        self._settings = settings
        self._sender = sender
        self._factory = client_factory
        self._sessions: dict[int, Assistant] = {}

    def __len__(self) -> int:
        return len(self._sessions)

    def get(self, chat_id: int) -> Assistant:
        session = self._sessions.get(chat_id)
        if session is None:
            approver = TelegramApprover(self._sender, chat_id, self._settings.approval_timeout_s)
            session = Assistant(self._settings, approver, self._factory)
            self._sessions[chat_id] = session
        return session

    def find(self, chat_id: int) -> Assistant | None:
        return self._sessions.get(chat_id)

    async def close_idle(self, max_idle: timedelta, keep: frozenset[int] = frozenset()) -> int:
        cutoff = datetime.now(timezone.utc) - max_idle
        idle = [cid for cid, s in self._sessions.items() if cid not in keep and s.last_used < cutoff and s.approver.pending_count == 0]
        for chat_id in idle:
            await self._sessions.pop(chat_id).close()
        if idle:
            log.info("closed %d idle sessions", len(idle))
        return len(idle)
