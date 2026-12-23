"""Settings from environment variables, validated at startup. No secrets in code."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from cos.access import DemoPolicy

DEFAULT_MODEL = "claude-opus-5-5"
BOT_TOKEN_PATTERN = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
OPENROUTER_DEFAULT_MODEL = "anthropic/claude-opus-5.5"
OPENROUTER_BASE_URL = "https://openrouter.ai/api"  # not /api/v1: the CLI appends /v1/messages


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    api_key: str
    telegram_bot_token: str
    allowed_chat_id: int
    model: str = DEFAULT_MODEL
    brief_hour_utc: int = 7
    approval_timeout_s: int = 600
    max_turns: int = 30
    max_budget_usd: float = 2.0
    whisper_model: str = "base"
    demo: DemoPolicy = field(default_factory=DemoPolicy)
    provider: str = "anthropic"

    def agent_env(self) -> dict[str, str]:
        """Environment for the agent CLI. OpenRouter is used as an Anthropic-compatible gateway."""
        if self.provider == "openrouter":
            return {
                "ANTHROPIC_BASE_URL": OPENROUTER_BASE_URL,
                "ANTHROPIC_AUTH_TOKEN": self.api_key,
                "ANTHROPIC_API_KEY": "",
                # Route the CLI's own background and alias calls to the same model, not to Claude defaults.
                "ANTHROPIC_DEFAULT_OPUS_MODEL": self.model,
                "ANTHROPIC_DEFAULT_SONNET_MODEL": self.model,
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": self.model,
                "ANTHROPIC_SMALL_FAST_MODEL": self.model,
            }
        return {"ANTHROPIC_API_KEY": self.api_key}

    def __repr__(self) -> str:  # never print secrets in logs or tracebacks
        return f"Settings(provider={self.provider!r}, model={self.model!r}, allowed_chat_id={self.allowed_chat_id}, brief_hour_utc={self.brief_hour_utc})"


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"Missing required environment variable {name}")
    return value


def _int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source = os.environ if env is None else env
    provider, api_key = _credentials(source)
    budget_raw = source.get("MAX_BUDGET_USD", "").strip()
    try:
        budget = float(budget_raw) if budget_raw else 2.0
    except ValueError as exc:
        raise ConfigError("MAX_BUDGET_USD must be a number") from exc
    return Settings(
        api_key=api_key,
        provider=provider,
        telegram_bot_token=_bot_token(source),
        allowed_chat_id=_int(source, "TELEGRAM_ALLOWED_CHAT_ID", 0, -(10**15), 10**15) or _missing_chat(),
        model=source.get("CLAUDE_MODEL", "").strip() or (OPENROUTER_DEFAULT_MODEL if provider == "openrouter" else DEFAULT_MODEL),
        brief_hour_utc=_int(source, "BRIEF_HOUR_UTC", 7, 0, 23),
        approval_timeout_s=_int(source, "APPROVAL_TIMEOUT_S", 600, 10, 3600),
        max_turns=_int(source, "MAX_TURNS", 30, 1, 200),
        max_budget_usd=budget,
        whisper_model=source.get("WHISPER_MODEL", "").strip() or "base",
        demo=load_demo_policy(source),
    )


def _missing_chat() -> int:
    raise ConfigError("Missing required environment variable TELEGRAM_ALLOWED_CHAT_ID (your Telegram chat id)")


MIN_CODE_LENGTH = 6


def load_demo_policy(env: Mapping[str, str]) -> DemoPolicy:
    """Public demo mode: visitors with an access code get their own sandbox, within limits."""
    enabled = env.get("DEMO_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        return DemoPolicy()
    codes = frozenset(c.strip() for c in env.get("DEMO_ACCESS_CODES", "").split(",") if c.strip())
    if not codes:
        raise ConfigError("DEMO_MODE is on but DEMO_ACCESS_CODES is empty")
    if any(len(c) < MIN_CODE_LENGTH for c in codes):
        raise ConfigError(f"Each DEMO_ACCESS_CODES entry must be at least {MIN_CODE_LENGTH} characters")
    expires_raw = env.get("DEMO_CODES_EXPIRE", "").strip()
    try:
        expires = date.fromisoformat(expires_raw) if expires_raw else None
    except ValueError as exc:
        raise ConfigError("DEMO_CODES_EXPIRE must be YYYY-MM-DD") from exc
    budget_raw = env.get("DEMO_DAILY_BUDGET_USD", "").strip()
    try:
        budget = float(budget_raw) if budget_raw else 10.0
    except ValueError as exc:
        raise ConfigError("DEMO_DAILY_BUDGET_USD must be a number") from exc
    if budget <= 0:
        raise ConfigError("DEMO_DAILY_BUDGET_USD must be positive")
    return DemoPolicy(
        enabled=True,
        access_codes=codes,
        codes_expire=expires,
        messages_per_visitor_per_day=_int(env, "DEMO_MESSAGES_PER_DAY", 20, 1, 500),
        daily_budget_usd=budget,
        max_visitors=_int(env, "DEMO_MAX_VISITORS", 20, 1, 200),
    )


def _credentials(env: Mapping[str, str]) -> tuple[str, str]:
    anthropic = env.get("ANTHROPIC_API_KEY", "").strip()
    if anthropic:
        return "anthropic", anthropic
    openrouter = env.get("OPENROUTER_API_KEY", "").strip()
    if openrouter:
        return "openrouter", openrouter
    raise ConfigError("Missing required environment variable ANTHROPIC_API_KEY or OPENROUTER_API_KEY")


def _bot_token(env: Mapping[str, str]) -> str:
    token = _required(env, "TELEGRAM_BOT_TOKEN")
    if not BOT_TOKEN_PATTERN.match(token):
        raise ConfigError(
            "TELEGRAM_BOT_TOKEN is malformed. Copy the whole token from BotFather, including the "
            "number and colon at the start (format: 123456789:AA...)."
        )
    return token
