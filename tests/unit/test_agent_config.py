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
    "LLM_PROVIDER",
    "LLM_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_API_MODE",
    "OPENAI_TRACING_DISABLED",
    "OPENAI_MODEL",
    "GEMINI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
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


def _configure_from_env(tmp_path, monkeypatch, env_text: str):
    env_file = tmp_path / ".env"
    env_file.write_text(env_text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)
    loaded = Settings()
    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()
    configured_agent = agent_module.configure_openai_agents()
    return loaded, configured_agent


@pytest.mark.parametrize(
    ("provider", "key_line", "expected_key", "expected_base", "expected_mode"),
    [
        (
            "openai",
            "OPENAI_API_KEY=sk-openai-provider\n",
            "sk-openai-provider",
            "https://api.openai.com/v1",
            "responses",
        ),
        (
            "gemini",
            "GEMINI_API_KEY=gemini-provider-key\n",
            "gemini-provider-key",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "chat_completions",
        ),
        (
            "anthropic",
            "ANTHROPIC_API_KEY=anthropic-provider-key\n",
            "anthropic-provider-key",
            "https://api.anthropic.com/v1",
            "chat_completions",
        ),
        (
            "openrouter",
            "OPENROUTER_API_KEY=openrouter-provider-key\n",
            "openrouter-provider-key",
            "https://openrouter.ai/api/v1",
            "chat_completions",
        ),
        (
            "deepseek",
            "DEEPSEEK_API_KEY=deepseek-provider-key\n",
            "deepseek-provider-key",
            "https://api.deepseek.com",
            "chat_completions",
        ),
    ],
)
def test_llm_provider_selects_key_base_url_and_mode(
    tmp_path,
    monkeypatch,
    provider,
    key_line,
    expected_key,
    expected_base,
    expected_mode,
):
    _, configured_agent = _configure_from_env(
        tmp_path,
        monkeypatch,
        f"LLM_PROVIDER={provider}\n"
        f"{key_line}"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
    )

    assert agent_module._openai_client is not None
    assert agent_module._openai_client.api_key == expected_key
    assert _normalized_base_url(agent_module._openai_client) == expected_base
    if expected_mode == "chat_completions":
        assert isinstance(configured_agent.model, OpenAIChatCompletionsModel)
        assert _openai_shared.get_use_responses_by_default() is False
        assert get_trace_provider().is_disabled() is True
    else:
        assert configured_agent.model == "gpt-6-luna"
        assert _openai_shared.get_use_responses_by_default() is True
        assert get_trace_provider().is_disabled() is False


@pytest.mark.parametrize(
    ("provider", "missing_var"),
    [
        ("openai", "OPENAI_API_KEY"),
        ("gemini", "GEMINI_API_KEY"),
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("openrouter", "OPENROUTER_API_KEY"),
        ("deepseek", "DEEPSEEK_API_KEY"),
        ("custom", "OPENAI_API_KEY"),
    ],
)
def test_missing_provider_key_names_the_variable(
    tmp_path, monkeypatch, provider, missing_var
):
    env_file = tmp_path / ".env"
    extra = "OPENAI_BASE_URL=https://example.invalid/v1\n" if provider == "custom" else ""
    env_file.write_text(
        f"LLM_PROVIDER={provider}\n"
        f"{extra}"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    _clear_openai_env(monkeypatch)
    loaded = Settings()
    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    with pytest.raises(RuntimeError, match=missing_var):
        agent_module.configure_openai_agents()


def test_custom_provider_uses_openai_key_base_url_and_mode(tmp_path, monkeypatch):
    _, configured_agent = _configure_from_env(
        tmp_path,
        monkeypatch,
        "LLM_PROVIDER=custom\n"
        "OPENAI_API_KEY=sk-custom-provider\n"
        "OPENAI_BASE_URL=http://localhost:11434/v1\n"
        "OPENAI_API_MODE=chat_completions\n"
        "LLM_MODEL=llama3.2\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
    )

    assert agent_module._openai_client is not None
    assert agent_module._openai_client.api_key == "sk-custom-provider"
    assert _normalized_base_url(agent_module._openai_client) == "http://localhost:11434/v1"
    assert isinstance(configured_agent.model, OpenAIChatCompletionsModel)
    assert configured_agent.model.model == "llama3.2"
    assert _openai_shared.get_use_responses_by_default() is False
    assert get_trace_provider().is_disabled() is True


def test_openai_base_url_overrides_provider_default(tmp_path, monkeypatch):
    _, configured_agent = _configure_from_env(
        tmp_path,
        monkeypatch,
        "LLM_PROVIDER=gemini\n"
        "GEMINI_API_KEY=gemini-provider-key\n"
        "OPENAI_BASE_URL=https://openrouter.ai/api/v1\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
    )

    assert _normalized_base_url(agent_module._openai_client) == "https://openrouter.ai/api/v1"
    assert isinstance(configured_agent.model, OpenAIChatCompletionsModel)


def test_openai_model_is_used_when_llm_model_is_empty(tmp_path, monkeypatch):
    loaded, configured_agent = _configure_from_env(
        tmp_path,
        monkeypatch,
        "OPENAI_API_KEY=sk-openai-provider\n"
        "OPENAI_MODEL=gpt-6-luna\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
    )

    assert loaded.LLM_MODEL == ""
    assert configured_agent.model == "gpt-6-luna"


def test_llm_model_overrides_openai_model(tmp_path, monkeypatch):
    _, configured_agent = _configure_from_env(
        tmp_path,
        monkeypatch,
        "LLM_PROVIDER=gemini\n"
        "LLM_MODEL=gemini-2.5-flash-lite\n"
        "OPENAI_MODEL=gpt-6-luna\n"
        "GEMINI_API_KEY=gemini-provider-key\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
    )

    assert isinstance(configured_agent.model, OpenAIChatCompletionsModel)
    assert configured_agent.model.model == "gemini-2.5-flash-lite"
