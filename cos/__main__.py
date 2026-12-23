"""Entry point: python -m cos"""

from __future__ import annotations

import logging
import sys
import warnings

from claude_agent_sdk import CanUseToolShadowedWarning
from telegram.error import InvalidToken

from cos.bot import build_application
from cos.config import ConfigError, load_settings


def main() -> int:
    # Intentional: reads and drafts are auto-allowed; only sends and bookings reach the approval callback.
    warnings.filterwarnings("ignore", category=CanUseToolShadowedWarning)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines include the bot token in URLs
    try:
        settings = load_settings()
    except ConfigError as exc:
        logging.error("configuration error: %s", exc)
        return 2
    logging.info("starting Chief of Staff demo: %r", settings)
    try:
        build_application(settings).run_polling(allowed_updates=["message", "callback_query"])
    except InvalidToken:
        # The library's own message contains the token; never let it reach the logs.
        logging.error("Telegram rejected TELEGRAM_BOT_TOKEN. Check or regenerate it with BotFather.")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
