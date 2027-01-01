"""Verify OpenAI provider configuration for the Agents SDK."""
from unittest.mock import patch

import pytest
from agents import OpenAIChatCompletionsModel
from agents.models import _openai_shared
from agents.tracing import get_trace_provider, set_tracing_disabled
from pydantic import ValidationError

from app.config import Settings, load_settings
from app.services import agent as agent_module
from app.services.agent import LOCAL_DUMMY_API_KEY

_OPENAI_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_API_MODE",
    "OPENAI_TRACING_DISABLED",
    "OPENAI_MODEL",
)


def _reset_agent_sdk_state() -> None:
    agent_module._agent = None
    agent_module._openai_client = None
    _openai_shared.set_default_openai_key(None)
    _openai_shared.set_default_openai_client(None)
    _openai_shared.set_use_responses_by_default(True)
    set_tracing_disabled(False)


def _clear_openai_env(monkeypatch) -> None:
    for name in _OPENAI_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def _normalized_base_url(client) -> str:
    return str(client.base_url).rstrip("/")


def test_dotenv_api_key_is_passed_to_agents_sdk(tmp_path, monkeypatch):
    """A key that exists only in .env must be configured on the SDK."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=sk-only-in-dotenv\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)

    loaded = Settings()
    assert loaded.OPENAI_API_KEY == "sk-only-in-dotenv"

    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    with patch("app.services.agent.Runner.run_streamed") as run_streamed:
        configured_agent = agent_module.configure_openai_agents()

    run_streamed.assert_not_called()
    assert configured_agent is agent_module.build_agent()
    assert _openai_shared.get_default_openai_key() == "sk-only-in-dotenv"
    assert agent_module._openai_client is not None
    assert agent_module._openai_client.api_key == "sk-only-in-dotenv"


def test_process_env_api_key_overrides_dotenv(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=sk-from-dotenv\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-from-process-env")

    loaded = Settings()
    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    agent_module.configure_openai_agents()

    assert _openai_shared.get_default_openai_key() == "sk-from-process-env"
    assert agent_module._openai_client.api_key == "sk-from-process-env"


def test_default_uses_official_openai_and_responses(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=sk-default-openai\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_BASE_URL", "")

    loaded = Settings()
    assert loaded.OPENAI_BASE_URL == ""
    assert loaded.resolved_openai_api_mode() == "responses"
    assert loaded.tracing_disabled() is False

    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    configured_agent = agent_module.configure_openai_agents()

    assert agent_module._openai_client is not None
    assert _normalized_base_url(agent_module._openai_client) == "https://api.openai.com/v1"
    assert _openai_shared.get_use_responses_by_default() is True
    assert configured_agent.model == loaded.OPENAI_MODEL
    assert not isinstance(configured_agent.model, OpenAIChatCompletionsModel)
    assert get_trace_provider().is_disabled() is False
    first_client = agent_module._openai_client
    assert agent_module.build_agent() is configured_agent
    assert agent_module._openai_client is first_client


def test_custom_base_url_uses_chat_completions_and_disables_tracing(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=sk-openrouter\n"
        "OPENAI_BASE_URL=https://openrouter.ai/api/v1\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)

    loaded = Settings()
    assert loaded.resolved_openai_api_mode() == "chat_completions"
    assert loaded.tracing_disabled() is True

    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    configured_agent = agent_module.configure_openai_agents()

    assert agent_module._openai_client is not None
    assert _normalized_base_url(agent_module._openai_client) == "https://openrouter.ai/api/v1"
    assert _openai_shared.get_use_responses_by_default() is False
    assert isinstance(configured_agent.model, OpenAIChatCompletionsModel)
    assert get_trace_provider().is_disabled() is True


def test_invalid_openai_api_mode_is_rejected(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    monkeypatch.setenv("OPENAI_API_MODE", "completions")

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    assert "OPENAI_API_MODE" in str(exc_info.value)


def test_load_settings_rejects_invalid_openai_api_mode(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    monkeypatch.setenv("OPENAI_API_MODE", "legacy")

    with pytest.raises(RuntimeError, match="Configuration error"):
        load_settings()


@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:11434/v1",
        "http://host.docker.internal:11434/v1",
    ],
)
def test_ollama_does_not_require_api_key(tmp_path, monkeypatch, base_url):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=\n"
        f"OPENAI_BASE_URL={base_url}\n"
        "OPENAI_MODEL=llama3.2\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)

    loaded = Settings()
    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    configured_agent = agent_module.configure_openai_agents()

    assert agent_module._openai_client is not None
    assert agent_module._openai_client.api_key == LOCAL_DUMMY_API_KEY
    assert _normalized_base_url(agent_module._openai_client) == base_url.rstrip("/")
    assert isinstance(configured_agent.model, OpenAIChatCompletionsModel)
    assert get_trace_provider().is_disabled() is True
