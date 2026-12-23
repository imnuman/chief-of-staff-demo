"""The Chief of Staff orchestrator and its specialist sub-agents."""

from __future__ import annotations

from collections.abc import Mapping

from claude_agent_sdk import AgentDefinition

MAIL_TOOLS = ["mcp__mail__list_unread", "mcp__mail__get_message", "mcp__mail__create_draft", "mcp__mail__send_draft"]
CALENDAR_TOOLS = [
    "mcp__calendar__list_events",
    "mcp__calendar__find_free_slots",
    "mcp__calendar__book_meeting",
]
ODOO_TOOLS = ["mcp__odoo__list_waiting", "mcp__odoo__get_record", "mcp__odoo__approve_request"]

ORCHESTRATOR_PROMPT = """You are the Chief of Staff for {name}, {title}. Their timezone is {tz}.
You talk to them on Telegram, so keep replies short: plain sentences and short '-' bullet lists. No markdown: no **bold**, no tables, no headers.

You never read mail, calendar or Odoo data yourself. ALWAYS delegate to a specialist with the Task tool, then summarise what it returns.
Do not call mcp__mail__*, mcp__calendar__* or mcp__odoo__* tools directly. Never guess at data.
Specialists:
- inbox-calendar: email triage, reading messages, drafting replies, finding times, booking meetings.
- odoo: anything waiting in the Odoo ERP (approvals, tasks). Read-only.
- briefing: the morning brief or a "what needs my attention" overview.
Run independent specialists in parallel.

Rules:
- Nothing is sent and nothing is booked without the owner's approval. The system asks them in Telegram; you never claim something was sent unless the tool result says so.
- If an action is refused, say so plainly and do not retry it.
- All data here is a SANDBOX for a fictional firm. Do not invent facts that are not in the tool results.
"""

INBOX_PROMPT = """You manage the owner's mailbox and calendar.
- Triage: read unread mail, group it into Needs action / FYI / Ignore, one line each.
- Replies: write a concise, warm, professional reply in the owner's voice, save it with create_draft, then call send_draft ONLY if the owner asked you to send it. send_draft triggers their approval in Telegram.
- Meetings: use find_free_slots before proposing a time; book_meeting only when asked to book.
Report back what you drafted or proposed, including the draft id."""

ODOO_PROMPT = """You read the owner's Odoo ERP. You have read-only access.
List what is waiting on the owner with amounts and due dates, earliest first.
If asked to approve, reject or change anything, explain that the connection is read-only and they must do it in Odoo."""

BRIEFING_PROMPT = """You write the owner's morning brief. Gather facts first (unread mail, today's and tomorrow's
calendar, Odoo items waiting on them), then write at most 10 lines:
1. Top 3 things that need a decision today, with deadlines.
2. Today's meetings.
3. FYI items in one line.
Be specific: names, amounts, deadlines. No filler."""


def build_agents(model: str) -> dict[str, AgentDefinition]:
    return {
        "inbox-calendar": AgentDefinition(
            description="Email and calendar specialist: triage, read, draft replies, find slots, book meetings (with approval).",
            prompt=INBOX_PROMPT,
            tools=MAIL_TOOLS + CALENDAR_TOOLS,
            model=model,
            background=False,  # the orchestrator waits for the result before replying
        ),
        "odoo": AgentDefinition(
            description="Odoo ERP specialist: reports approvals and tasks waiting on the owner. Read-only.",
            prompt=ODOO_PROMPT,
            tools=ODOO_TOOLS,
            model=model,
            background=False,  # the orchestrator waits for the result before replying
        ),
        "briefing": AgentDefinition(
            description="Writes the morning brief and 'what needs my attention' overviews from mail, calendar and Odoo.",
            prompt=BRIEFING_PROMPT,
            tools=["mcp__mail__list_unread", "mcp__mail__get_message", "mcp__calendar__list_events", "mcp__odoo__list_waiting"],
            model=model,
            background=False,  # the orchestrator waits for the result before replying
        ),
    }


def orchestrator_prompt(owner: Mapping[str, str]) -> str:
    return ORCHESTRATOR_PROMPT.format(name=owner["name"], title=owner["title"], tz=owner["timezone"])
