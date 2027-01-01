"""Verify the OpenAI API key from .env is passed to the Agents SDK."""
from unittest.mock import patch

from agents.models import _openai_shared

from app.config import Settings
from app.services import agent as agent_module


def _reset_agent_sdk_state() -> None:
    agent_module._agent = None
    agent_module._openai_client = None
    _openai_shared.set_default_openai_key(None)
    _openai_shared.set_default_openai_client(None)


def test_dotenv_api_key_is_passed_to_agents_sdk(tmp_path, monkeypatch):
    """A key that exists only in .env must be configured on the SDK."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=sk-only-in-dotenv\n"
        "JWT_SECRET=test-jwt-secret-must-be-at-least-32-chars\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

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
    monkeypatch.setenv("OPENAI_API_KEY", "sk-from-process-env")

    loaded = Settings()
    monkeypatch.setattr(agent_module, "settings", loaded)
    _reset_agent_sdk_state()

    agent_module.configure_openai_agents()

    assert _openai_shared.get_default_openai_key() == "sk-from-process-env"
    assert agent_module._openai_client.api_key == "sk-from-process-env"
