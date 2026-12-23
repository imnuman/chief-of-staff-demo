from datetime import date, datetime, timedelta, timezone

import pytest
from claude_agent_sdk import ResultMessage

from cos.config import ConfigError, load_settings
from cos.sessions import SessionRegistry

ENV = {"ANTHROPIC_API_KEY": "sk-test", "TELEGRAM_BOT_TOKEN": "1234567890:test-token-not-real-0000000000000000", "TELEGRAM_ALLOWED_CHAT_ID": "42"}
DEMO = {**ENV, "DEMO_MODE": "true", "DEMO_ACCESS_CODES": "BAOBAB-7Q2, LISBON-55", "DEMO_CODES_EXPIRE": "2026-12-29"}


def test_demo_off_by_default():
    assert load_settings(ENV).demo.enabled is False


def test_demo_policy_loads():
    demo = load_settings({**DEMO, "DEMO_MESSAGES_PER_DAY": "15", "DEMO_DAILY_BUDGET_USD": "5"}).demo
    assert demo.enabled and demo.access_codes == {"BAOBAB-7Q2", "LISBON-55"}
    assert demo.codes_expire == date(2026, 12, 29)
    assert demo.messages_per_visitor_per_day == 15 and demo.daily_budget_usd == 5.0


@pytest.mark.parametrize(
    "override,match",
    [
        ({"DEMO_ACCESS_CODES": ""}, "DEMO_ACCESS_CODES"),
        ({"DEMO_ACCESS_CODES": "abc"}, "at least"),
        ({"DEMO_CODES_EXPIRE": "soon"}, "YYYY-MM-DD"),
        ({"DEMO_DAILY_BUDGET_USD": "0"}, "positive"),
        ({"DEMO_DAILY_BUDGET_USD": "x"}, "number"),
    ],
)
def test_demo_policy_validation(override, match):
    with pytest.raises(ConfigError, match=match):
        load_settings({**DEMO, **override})


class FakeClient:
    def __init__(self):
        self.connected = False
        self.closed = False

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.closed = True

    async def query(self, prompt):
        self.prompt = prompt

    async def receive_response(self):
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                            session_id="s", total_cost_usd=0.02, result=f"echo: {self.prompt}")


class FakeSender:
    async def send_message(self, chat_id, text, reply_markup=None):
        pass


def registry():
    clients: list[FakeClient] = []

    def factory(_settings, _repo, _approver):
        clients.append(FakeClient())
        return clients[-1]

    return SessionRegistry(load_settings(ENV), FakeSender(), factory), clients


async def test_each_chat_gets_its_own_session_and_sandbox():
    reg, clients = registry()
    a, b = reg.get(1), reg.get(2)
    assert a is not b and a.repo is not b.repo
    assert a.approver is not b.approver
    assert reg.get(1) is a and len(reg) == 2
    a.repo.create_draft("t@x.example", "s", "b")
    assert b.repo.snapshot.drafts == ()


async def test_ask_connects_once_and_returns_cost():
    reg, clients = registry()
    session = reg.get(7)
    first = await session.ask("hello")
    await session.ask("again")
    assert first.text == "echo: hello" and first.cost_usd == 0.02
    assert len(clients) == 1 and clients[0].connected


async def test_reset_closes_client_and_restores_sandbox():
    reg, clients = registry()
    session = reg.get(7)
    await session.ask("hi")
    session.repo.create_draft("t@x.example", "s", "b")
    await session.reset()
    assert clients[0].closed and session.repo.snapshot.drafts == ()


async def test_close_idle_keeps_owner_and_recent():
    reg, clients = registry()
    old, recent, owner = reg.get(1), reg.get(2), reg.get(42)
    await old.ask("x")
    stale = datetime.now(timezone.utc) - timedelta(hours=2)
    old.last_used = stale
    owner.last_used = stale
    closed = await reg.close_idle(timedelta(minutes=30), keep=frozenset({42}))
    assert closed == 1 and reg.find(1) is None and reg.find(2) is recent and reg.find(42) is owner
    assert clients[0].closed
