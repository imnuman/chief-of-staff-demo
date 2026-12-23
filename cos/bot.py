"""Telegram front end: text, voice notes, /brief, /reset, the morning brief, and the public demo gate."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import tempfile
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from cos.access import AccessGate, Verdict
from cos.config import Settings
from cos.sessions import SessionRegistry
from cos.telegram_approver import CALLBACK_PREFIX, parse_callback
from cos.transcribe import transcribe

log = logging.getLogger(__name__)
TELEGRAM_LIMIT = 4000
BRIEF_PROMPT = "Write my morning brief."
VISITOR_MAX_CHARS = 1000
VISITOR_MAX_VOICE_S = 60
IDLE_SESSION = timedelta(minutes=30)
TYPING_REFRESH_S = 4
WELCOME = (
    "Chief of Staff (sandbox demo) is ready.\n"
    "Ask about the inbox, calendar or Odoo, by text or voice.\n"
    "/brief for the morning brief, /reset to start over.\n"
    "Nothing is sent or booked without your approval."
)
VISITOR_NOTE = (
    "\n\nThis is a demo for a fictional private equity firm. All emails, meetings and Odoo records are invented, "
    "and each visitor gets a private copy. Please don't send real personal or confidential information."
)


def plain_text(text: str) -> str:
    """Telegram is sent plain text: drop markdown bold/italics markers and header hashes."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.DOTALL)
    text = re.sub(r"__(.+?)__", r"\1", text, flags=re.DOTALL)
    return re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    parts: list[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        cut = cut if cut > 0 else limit
        parts.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    return [*parts, remaining] if remaining else parts


def _now() -> datetime:
    return datetime.now(timezone.utc)


def build_application(settings: Settings) -> Application:
    app = ApplicationBuilder().token(settings.telegram_bot_token).concurrent_updates(True).build()
    sessions = SessionRegistry(settings, app.bot)
    gate = AccessGate(settings.allowed_chat_id, settings.demo)
    owner = settings.allowed_chat_id

    async def reply(update: Update, text: str) -> None:
        for chunk in split_message(plain_text(text)):
            await update.effective_chat.send_message(chunk)

    async def keep_typing(update: Update) -> None:
        """Telegram's typing indicator lasts ~5 s; refresh it while the agents work."""
        while True:
            with contextlib.suppress(Exception):
                await update.effective_chat.send_action(ChatAction.TYPING)
            await asyncio.sleep(TYPING_REFRESH_S)

    async def admitted(update: Update) -> bool:
        verdict = gate.check_message(update.effective_chat.id, _now())
        if verdict is not Verdict.OK:
            await reply(update, verdict.message)
            return False
        return True

    async def answer(update: Update, prompt: str) -> None:
        chat_id = update.effective_chat.id
        gate.record_message(chat_id, _now())
        typing = asyncio.create_task(keep_typing(update))
        try:
            result = await sessions.get(chat_id).ask(prompt)
        finally:
            typing.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await typing
        gate.record_cost(chat_id, result.cost_usd, _now())
        log.info("turn chat=%s owner=%s cost_usd=%s error=%s", chat_id, chat_id == owner, result.cost_usd, result.is_error)
        await reply(update, result.text)

    async def on_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        if gate.is_owner(chat_id):
            await reply(update, WELCOME)
            return
        code = " ".join(ctx.args or [])
        if not code:
            await reply(update, Verdict.NOT_AUTHORIZED.message)
            return
        verdict = gate.redeem(chat_id, code, _now())
        await reply(update, WELCOME + VISITOR_NOTE if verdict is Verdict.OK else verdict.message)

    async def on_text(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not await admitted(update):
            return
        text = update.message.text or ""
        if not gate.is_owner(update.effective_chat.id) and len(text) > VISITOR_MAX_CHARS:
            await reply(update, f"Please keep demo messages under {VISITOR_MAX_CHARS} characters.")
            return
        await answer(update, text)

    async def on_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not await admitted(update):
            return
        voice = update.message.voice
        if not gate.is_owner(update.effective_chat.id) and voice.duration > VISITOR_MAX_VOICE_S:
            await reply(update, f"Please keep demo voice notes under {VISITOR_MAX_VOICE_S} seconds.")
            return
        voice_file = await ctx.bot.get_file(voice.file_id)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.ogg"
            await voice_file.download_to_drive(path)
            text = await transcribe(path, settings.whisper_model)
        if not text:
            await reply(update, "I couldn't make out that voice note. Could you try again?")
            return
        await reply(update, f"🎙 “{text}”")
        await answer(update, text)

    async def on_brief(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if await admitted(update):
            await answer(update, BRIEF_PROMPT)

    async def on_reset(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if not gate.is_allowed_chat(update.effective_chat.id):
            await reply(update, Verdict.NOT_AUTHORIZED.message)
            return
        await sessions.get(update.effective_chat.id).reset()
        await reply(update, "Fresh start. Sandbox data reset.")

    async def on_button(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        parsed = parse_callback(query.data or "")
        session = sessions.find(query.message.chat_id) if query.message else None
        if parsed is None or session is None:
            await query.answer("This request is no longer active.")
            return
        request_id, approved = parsed
        accepted = session.approver.resolve(request_id, approved)
        await query.answer("Approved" if approved else "Rejected")
        status = ("✅ Approved" if approved else "❌ Rejected") if accepted else "This request already expired."
        await query.edit_message_text(f"{query.message.text}\n\n{status}")

    async def morning_brief(ctx: ContextTypes.DEFAULT_TYPE) -> None:
        result = await sessions.get(owner).ask(BRIEF_PROMPT)
        gate.record_cost(owner, result.cost_usd, _now())
        for chunk in split_message(plain_text(f"☀️ Morning brief\n\n{result.text}")):
            await ctx.bot.send_message(owner, chunk)

    async def reap_idle(_ctx: ContextTypes.DEFAULT_TYPE) -> None:
        await sessions.close_idle(IDLE_SESSION, keep=frozenset({owner}))

    async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("handler error", exc_info=ctx.error)
        if isinstance(update, Update) and update.effective_chat:
            await update.effective_chat.send_message("Something went wrong. Please try again.")

    app.add_handler(CommandHandler("start", on_start))
    app.add_handler(CommandHandler("brief", on_brief))
    app.add_handler(CommandHandler("reset", on_reset))
    app.add_handler(CallbackQueryHandler(on_button, pattern=f"^{CALLBACK_PREFIX}:"))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    app.job_queue.run_daily(morning_brief, time(hour=settings.brief_hour_utc, tzinfo=timezone.utc), name="morning-brief")
    app.job_queue.run_repeating(reap_idle, interval=300, first=300, name="reap-idle-sessions")
    return app
