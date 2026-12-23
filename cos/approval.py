"""Human approval gate, wired into the Agent SDK's ``can_use_tool`` callback."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ToolPermissionContext

from cos.policy import Decision, decide, deny_message, describe_action

log = logging.getLogger(__name__)

# Shows the owner a pending action and returns True only if they approve it.
Approver = Callable[[str], Awaitable[bool]]
DraftLookup = Callable[[], Mapping[str, Mapping[str, Any]]]
PermissionResult = PermissionResultAllow | PermissionResultDeny


def make_permission_handler(
    approver: Approver, drafts: DraftLookup
) -> Callable[[str, dict[str, Any], ToolPermissionContext], Awaitable[PermissionResult]]:
    async def can_use_tool(tool_name: str, tool_input: dict[str, Any], _ctx: ToolPermissionContext) -> PermissionResult:
        decision = decide(tool_name)
        if decision is Decision.ALLOW:
            return PermissionResultAllow()
        if decision is Decision.DENY:
            log.warning("denied tool call: %s", tool_name)
            return PermissionResultDeny(message=deny_message(tool_name))

        summary = describe_action(tool_name, tool_input, drafts())
        try:
            approved = await approver(summary)
        except asyncio.TimeoutError:
            approved = False
        log.info("approval for %s: %s", tool_name, "granted" if approved else "refused")
        if approved:
            return PermissionResultAllow()
        return PermissionResultDeny(message="The owner did not approve this action. Do not retry; tell them it was not done.")

    return can_use_tool
