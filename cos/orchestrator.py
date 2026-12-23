"""Builds the Agent SDK options and runs one conversation turn per chat."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
)

from cos.agents import build_agents, orchestrator_prompt
from cos.approval import Approver, make_permission_handler
from cos.config import Settings
from cos.policy import AUTO_ALLOWED
from cos.sandbox_store import SandboxRepository
from cos.tools import build_servers

log = logging.getLogger(__name__)

# The only built-in tool the orchestrator gets is the one that hands work to sub-agents.
# Newer CLI versions call it "Agent"; "Task" is the older name and still maps to it.
DELEGATION_TOOL = "Task"
DELEGATION_ALIASES = ("Task", "Agent")


def build_options(settings: Settings, repo: SandboxRepository, approver: Approver) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt=orchestrator_prompt(repo.owner),
        agents=build_agents("inherit"),  # sub-agents use the orchestrator's model
        mcp_servers=build_servers(repo),
        tools=[DELEGATION_TOOL],
        allowed_tools=[*DELEGATION_ALIASES, *sorted(AUTO_ALLOWED)],
        wait_for_background_agents=True,  # never end a turn while a specialist is still working
        can_use_tool=make_permission_handler(approver, repo.drafts_by_id),
        setting_sources=[],  # isolation: never load the host's ~/.claude settings, hooks or CLAUDE.md
        max_turns=settings.max_turns,
        max_budget_usd=settings.max_budget_usd,
        effort="medium",
        env=settings.agent_env(),
    )


@dataclass
class TurnResult:
    text: str
    cost_usd: float | None = None
    is_error: bool = False
    notes: list[str] = field(default_factory=list)


async def run_turn(client: ClaudeSDKClient, prompt: str) -> TurnResult:
    """Send one user message on a connected client and collect the final answer."""
    await client.query(prompt)
    chunks: list[str] = []
    result: ResultMessage | None = None
    async for message in client.receive_response():
        if isinstance(message, AssistantMessage) and message.parent_tool_use_id is None:
            chunks.extend(block.text for block in message.content if isinstance(block, TextBlock))
        elif isinstance(message, ResultMessage):
            result = message
    return _to_result(chunks, result)


def _to_result(chunks: list[str], result: ResultMessage | None) -> TurnResult:
    if result is None:
        return TurnResult(text="No response from the assistant.", is_error=True)
    text = (result.result or "\n".join(chunks)).strip() or "Done."
    if result.is_error:
        log.error("turn failed: subtype=%s errors=%s", result.subtype, getattr(result, "errors", None))
        return TurnResult(text="Sorry, something went wrong on my side. Please try again.", cost_usd=result.total_cost_usd, is_error=True)
    return TurnResult(text=text, cost_usd=result.total_cost_usd)


def describe_message(message: Any) -> str:
    """One-line debug description of an SDK message (used by the probe script)."""
    return f"{type(message).__name__}: {str(message)[:200]}"
