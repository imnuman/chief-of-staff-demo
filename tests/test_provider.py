import pytest

from cos.config import OPENROUTER_BASE_URL, ConfigError, load_settings

BASE = {"TELEGRAM_BOT_TOKEN": "1234567890:test-token-not-real-0000000000000000", "TELEGRAM_ALLOWED_CHAT_ID": "42"}


def test_anthropic_key_goes_straight_to_anthropic():
    s = load_settings({**BASE, "ANTHROPIC_API_KEY": "sk-ant-x"})
    assert s.provider == "anthropic" and s.model == "claude-opus-5-5"
    assert s.agent_env() == {"ANTHROPIC_API_KEY": "sk-ant-x"}


def test_openrouter_key_uses_gateway_env():
    s = load_settings({**BASE, "OPENROUTER_API_KEY": "sk-or-x"})
    assert s.provider == "openrouter"
    assert s.model == "anthropic/claude-opus-5.5"
    env = s.agent_env()
    assert env["ANTHROPIC_BASE_URL"] == OPENROUTER_BASE_URL
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sk-or-x" and env["ANTHROPIC_API_KEY"] == ""
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == env["ANTHROPIC_SMALL_FAST_MODEL"] == s.model


def test_openrouter_with_deepseek_routes_every_model_slot():
    s = load_settings({**BASE, "OPENROUTER_API_KEY": "sk-or-x", "CLAUDE_MODEL": "deepseek/deepseek-v4-pro"})
    env = s.agent_env()
    assert {env[k] for k in ("ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL")} == {"deepseek/deepseek-v4-pro"}


def test_anthropic_key_wins_when_both_are_set():
    s = load_settings({**BASE, "ANTHROPIC_API_KEY": "sk-ant-x", "OPENROUTER_API_KEY": "sk-or-x"})
    assert s.provider == "anthropic"


def test_one_key_is_required():
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY or OPENROUTER_API_KEY"):
        load_settings(BASE)


def test_openrouter_key_never_in_repr():
    assert "sk-or-x" not in repr(load_settings({**BASE, "OPENROUTER_API_KEY": "sk-or-x"}))


@pytest.mark.parametrize("bad", ["AAF3gXThC_f4KlSR2AGTNeNz1OcXtHK1Sy", "123:short", "abc:" + "x" * 35, "123456789 :" + "x" * 35])
def test_malformed_bot_token_is_rejected_without_echoing_it(bad):
    with pytest.raises(ConfigError) as err:
        load_settings({**BASE, "OPENROUTER_API_KEY": "sk-or-x", "TELEGRAM_BOT_TOKEN": bad})
    assert bad not in str(err.value)
    assert "BotFather" in str(err.value)


def test_well_formed_bot_token_is_accepted():
    token = "1234567890:" + "x" * 35
    assert load_settings({**BASE, "OPENROUTER_API_KEY": "sk-or-x", "TELEGRAM_BOT_TOKEN": token}).telegram_bot_token == token
