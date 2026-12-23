from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from cos.agents import build_agents, orchestrator_prompt
from cos.bot import plain_text, split_message
from cos.config import load_settings
from cos.orchestrator import DELEGATION_TOOL, build_options, run_turn
from cos.policy import NEEDS_APPROVAL
from cos.sandbox_store import SandboxRepository, load_sandbox

ENV = {"ANTHROPIC_API_KEY": "sk-test", "TELEGRAM_BOT_TOKEN": "1234567890:test-token-not-real-0000000000000000", "TELEGRAM_ALLOWED_CHAT_ID": "42"}


async def never(_summary: str) -> bool:
    return False


def test_options_are_isolated_and_gated():
    opts = build_options(load_settings(ENV), SandboxRepository(load_sandbox()), never)
    assert opts.setting_sources == []
    assert opts.tools == [DELEGATION_TOOL]
    assert not NEEDS_APPROVAL & set(opts.allowed_tools)  # sends and bookings must reach the approval callback
    assert opts.can_use_tool is not None
    assert set(opts.agents) == {"inbox-calendar", "odoo", "briefing"}
    assert opts.wait_for_background_agents is True
    assert all(a.background is False for a in opts.agents.values())
    assert {"Task", "Agent"} <= set(opts.allowed_tools)


def test_subagents_only_get_their_own_tools():
    agents = build_agents("claude-opus-5-5")
    assert all(t.startswith("mcp__odoo__") for t in agents["odoo"].tools)
    assert not any("send" in t or "book" in t for t in agents["briefing"].tools)


def test_orchestrator_prompt_names_owner():
    text = orchestrator_prompt({"name": "A", "title": "MP", "timezone": "Europe/Lisbon"})
    assert "A, MP" in text and "SANDBOX" in text


def result_message(text, is_error=False):
    return ResultMessage(subtype="error_during_execution" if is_error else "success", duration_ms=1, duration_api_ms=1,
                         is_error=is_error, num_turns=1, session_id="s", total_cost_usd=0.01, result=text)


class FakeClient:
    def __init__(self, messages):
        self.messages = messages
        self.prompts = []

    async def query(self, prompt):
        self.prompts.append(prompt)

    async def receive_response(self):
        for m in self.messages:
            yield m


async def test_run_turn_returns_final_result():
    client = FakeClient([AssistantMessage(content=[TextBlock("thinking out loud")], model="m"), result_message("Here is your brief.")])
    out = await run_turn(client, "brief")
    assert out.text == "Here is your brief." and not out.is_error and client.prompts == ["brief"]


async def test_run_turn_hides_internal_errors():
    out = await run_turn(FakeClient([result_message("Traceback: secret detail", is_error=True)]), "x")
    assert out.is_error and "secret" not in out.text


async def test_run_turn_without_result():
    assert (await run_turn(FakeClient([]), "x")).is_error


def test_split_message():
    assert split_message("short") == ["short"]
    parts = split_message("a" * 10 + "\n" + "b" * 10, limit=12)
    assert parts == ["a" * 10, "b" * 10]
    assert split_message("x" * 25, limit=10) == ["x" * 10, "x" * 10, "x" * 5]


def test_plain_text_strips_markdown():
    assert plain_text("1. **Capital call** due __tomorrow__") == "1. Capital call due tomorrow"
    assert plain_text("## Brief\nline") == "Brief\nline"
    assert plain_text("5 * 3 = 15") == "5 * 3 = 15"


def test_orchestrator_must_delegate():
    text = orchestrator_prompt({"name": "A", "title": "MP", "timezone": "UTC"})
    assert "ALWAYS delegate" in text and "Task tool" in text
