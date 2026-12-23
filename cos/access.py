"""Who may talk to the bot, and how much.

The owner always may. Visitors need a valid, unexpired access code, and are
limited per day. A shared daily spending cap pauses all visitors once reached.
State is in memory, so a restart clears visitor access (they redeem again).
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum


class Verdict(Enum):
    OK = "Welcome to the Chief of Staff demo (sandbox data). Try: “What needs my attention today?”"
    NOT_AUTHORIZED = "This is a private demo. Send /start followed by your access code."
    BAD_CODE = "That access code isn't valid."
    LOCKED = "Too many wrong codes. Please try again tomorrow."
    EXPIRED = "This demo link has expired. Thanks for your interest!"
    DISABLED = "The public demo is currently off."
    FULL = "The demo is at capacity right now. Please try again later."
    VISITOR_LIMIT = "You've reached today's demo message limit. It resets at 00:00 UTC."
    BUDGET_SPENT = "The demo has used today's budget. It resets at 00:00 UTC."

    @property
    def message(self) -> str:
        return self.value


@dataclass(frozen=True)
class DemoPolicy:
    enabled: bool = False
    access_codes: frozenset[str] = frozenset()
    codes_expire: date | None = None
    messages_per_visitor_per_day: int = 20
    daily_budget_usd: float = 10.0
    max_visitors: int = 20
    max_failed_codes: int = 5


@dataclass
class _Counters:
    day: date
    messages: dict[int, int] = field(default_factory=dict)
    failures: dict[int, int] = field(default_factory=dict)
    spent_usd: float = 0.0


def _normalize(code: str) -> str:
    return code.strip().upper()


class AccessGate:
    def __init__(self, owner_chat_id: int, policy: DemoPolicy) -> None:
        self._owner = owner_chat_id
        self._policy = policy
        self._codes = frozenset(_normalize(c) for c in policy.access_codes if c.strip())
        self._visitors: set[int] = set()
        self._counters: _Counters | None = None

    @property
    def demo_enabled(self) -> bool:
        return self._policy.enabled

    def is_owner(self, chat_id: int) -> bool:
        return chat_id == self._owner

    def is_allowed_chat(self, chat_id: int) -> bool:
        return self.is_owner(chat_id) or chat_id in self._visitors

    def redeem(self, chat_id: int, code: str, now: datetime) -> Verdict:
        if self.is_owner(chat_id):
            return Verdict.OK
        if not self._policy.enabled:
            return Verdict.DISABLED
        if self._expired(now):
            return Verdict.EXPIRED
        counters = self._today(now)
        if counters.failures.get(chat_id, 0) >= self._policy.max_failed_codes:
            return Verdict.LOCKED
        if not self._code_matches(code):
            counters.failures[chat_id] = counters.failures.get(chat_id, 0) + 1
            return Verdict.BAD_CODE
        if chat_id not in self._visitors and len(self._visitors) >= self._policy.max_visitors:
            return Verdict.FULL
        self._visitors.add(chat_id)
        return Verdict.OK

    def check_message(self, chat_id: int, now: datetime) -> Verdict:
        if self.is_owner(chat_id):
            return Verdict.OK
        if not self._policy.enabled:
            return Verdict.DISABLED
        if chat_id not in self._visitors:
            return Verdict.NOT_AUTHORIZED
        if self._expired(now):
            return Verdict.EXPIRED
        counters = self._today(now)
        if counters.spent_usd >= self._policy.daily_budget_usd:
            return Verdict.BUDGET_SPENT
        if counters.messages.get(chat_id, 0) >= self._policy.messages_per_visitor_per_day:
            return Verdict.VISITOR_LIMIT
        return Verdict.OK

    def record_message(self, chat_id: int, now: datetime) -> None:
        if not self.is_owner(chat_id):
            counters = self._today(now)
            counters.messages[chat_id] = counters.messages.get(chat_id, 0) + 1

    def record_cost(self, _chat_id: int, cost_usd: float | None, now: datetime) -> None:
        if cost_usd is not None and cost_usd > 0:
            self._today(now).spent_usd += cost_usd

    def spent_today(self, now: datetime) -> float:
        return self._today(now).spent_usd

    def _code_matches(self, code: str) -> bool:
        candidate = _normalize(code).encode()
        return any(hmac.compare_digest(candidate, valid.encode()) for valid in self._codes)

    def _expired(self, now: datetime) -> bool:
        expires = self._policy.codes_expire
        return expires is not None and now.date() > expires

    def _today(self, now: datetime) -> _Counters:
        if self._counters is None or self._counters.day != now.date():
            self._counters = _Counters(day=now.date())
        return self._counters
