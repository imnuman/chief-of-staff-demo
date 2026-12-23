# Chief of Staff: a multi-agent assistant on Telegram (sandbox demo)

[![tests](https://github.com/imnuman/chief-of-staff-demo/actions/workflows/tests.yml/badge.svg)](https://github.com/imnuman/chief-of-staff-demo/actions/workflows/tests.yml) ![license: MIT](https://img.shields.io/badge/license-MIT-blue)

An executive assistant built with the **Claude Agent SDK** and **MCP**. An orchestrator agent takes requests by Telegram text or voice note and hands them to specialist sub-agents for the inbox and calendar, the ERP, and briefings. **Nothing is sent or booked until the owner taps Approve.**

> **Sandbox:** the mailbox, calendar and Odoo data in `cos/sandbox/data.json` belong to a fictional private equity firm. In a real deployment, `cos/sandbox_store.py` is replaced by Microsoft Graph and Odoo JSON-RPC adapters behind the same methods. The agents, tools, policy and bot stay the same.

## What it does

- **"What needs my attention today?"** The orchestrator runs the briefing agent, or the inbox and Odoo agents in parallel, and returns one short summary.
- **"Draft a reply to Tunde and propose Thursday morning."** The inbox-calendar agent checks free slots and saves a draft. If you ask it to send, Telegram shows **✅ Approve / ❌ Reject**.
- **"What's waiting on me in Odoo?"** Read-only. Asking it to approve something is refused by policy, even if you'd tap Approve.
- **Morning brief** every day at `BRIEF_HOUR_UTC`, or on demand with `/brief`.
- **Voice notes** are transcribed locally with Whisper, so audio never leaves the server.

## Try it

Public demo mode lets a prospect try the bot with an access code: `t.me/<bot>` and then `/start <code>`.
- **Private sandbox:** each visitor gets their own copy of the data and their own approval buttons.
- **Limits:** messages per visitor per day, a shared daily spending cap, a maximum number of visitors, and an expiry date. Wrong codes lock a chat after 5 tries.
- **Short inputs:** visitor messages are capped at 1,000 characters and voice notes at 60 seconds.
- **Idle sessions** are closed after 30 minutes.

## Architecture

```
Telegram (text / voice) ──► bot.py ──► Orchestrator (Claude Agent SDK)    
                              ▲              │  Task tool (delegation)
        Approve / Reject ─────┘   ┌──────────┼───────────────┐
              ▲                   ▼          ▼               ▼
              │            inbox-calendar   odoo          briefing
              │             (mail+cal)    (read-only)   (read tools)
              │                   └──────────┼───────────────┘
              │                              ▼
              │              In-process MCP servers: mail · calendar · odoo
              │                              │
   can_use_tool callback ◄── policy.py ◄─────┘ every tool call
   (send / book ⇒ ask owner;  Odoo writes, Bash, unknown ⇒ deny;  reads ⇒ allow)
```

| File | Role |
|---|---|
| `cos/agents.py` | Orchestrator prompt and the three sub-agent definitions, each limited to its own tools |
| `cos/tools.py` | MCP tools (`@tool` + `create_sdk_mcp_server`); bad input becomes a tool error instead of a crash |
| `cos/policy.py` | **Deny by default.** Allow / ask / deny for every tool name |
| `cos/approval.py` | Connects the policy to the SDK's `can_use_tool` permission callback |
| `cos/telegram_approver.py` | Approve / Reject buttons; a timeout counts as reject |
| `cos/sandbox_store.py` | Immutable snapshot repository: the sandbox mail, calendar and Odoo |
| `cos/bot.py` | Telegram handlers, voice, `/brief`, `/reset`, the scheduled brief |
| `cos/access.py` | Public demo gate: access codes, expiry, per-visitor limits, daily spending cap |
| `cos/sessions.py` | One assistant per chat (own sandbox, agent session and approver); idle sessions are closed |
| `cos/config.py` | Settings from the environment, checked at startup; secrets never logged |

## Safety model

- **Human in the loop:** outbound actions (`send_draft`, `book_meeting`) are never in `allowed_tools`, so each one reaches the permission callback and waits for the owner.
- **Least privilege:**
  - The orchestrator's only built-in tool is delegation; there's no Bash, file access or web.
  - Each sub-agent sees only its own MCP tools.
  - The ERP connection is read-only.
- **Isolation:**
  - `setting_sources=[]` stops the agent loading host settings or hooks.
  - It runs in a container as a non-root user, with all capabilities dropped.
- **Only the owner:** the bot answers one Telegram chat id. Approval buttons from any other chat are refused.
- **Spending limits:** `MAX_TURNS` and `MAX_BUDGET_USD` cap each agent session.
- **Secrets** come only from the environment (or the cloud secret manager in production). `Settings.__repr__` hides them, and `httpx` logging is turned down so the bot token never appears in logs.

## Run it

```bash
cp .env.example .env      # fill in a model key, TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_CHAT_ID
docker compose up -d --build
docker compose logs -f
```

Local development:

```bash
uv venv && uv pip install -e ".[dev]"
pytest --cov            # 105 tests
ruff check cos tests
python -m cos
```

## Models

Set the model with `CLAUDE_MODEL` and use one of two keys:
- `ANTHROPIC_API_KEY`: goes straight to Anthropic. The default model is `claude-opus-5-5`.
- `OPENROUTER_API_KEY`: goes through OpenRouter's Anthropic-compatible gateway, with any model that supports tool use.

The hosted demo uses a DeepSeek model through OpenRouter to keep the public demo cheap. Client builds use Claude with the client's own Anthropic key. The agents, tools, policy and approval flow are the same either way.

## Add a new agent

1. Write its tools in `cos/tools.py` and register a server in `build_servers`.
2. Classify each new tool name in `cos/policy.py`: allow, ask or deny. Unclassified tools are denied.
3. Add an `AgentDefinition` in `cos/agents.py` with a description (the orchestrator routes on it), a prompt and its tool list.
4. Mention it in the orchestrator prompt, add tests, and redeploy.

## Moving to production

- **Mail and calendar:** replace `SandboxRepository` with Microsoft Graph: an Entra ID app registration with delegated `Mail.ReadWrite` and `Calendars.ReadWrite` permissions, using drafts and `sendMail`.
- **Odoo:** JSON-RPC with a read-only API key.
- **Secrets:** move them to Azure Key Vault (or AWS Secrets Manager).
- **Hosting:** run on Azure Container Apps with one replica, so long polling stays single.

## License

MIT. See [LICENSE](LICENSE).
