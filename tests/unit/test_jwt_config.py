"""JWT secret configuration must fail closed."""
import pytest
from pydantic import ValidationError

from app.config import Settings, load_settings


def test_missing_jwt_secret_is_rejected(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JWT_SECRET", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    assert "JWT_SECRET" in str(exc_info.value)


def test_short_jwt_secret_is_rejected(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET", "too-short-secret")

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    assert "at least 32 characters" in str(exc_info.value)


def test_load_settings_reports_clear_configuration_error(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JWT_SECRET", raising=False)

    with pytest.raises(RuntimeError, match="JWT_SECRET is required"):
        load_settings()


def test_valid_jwt_secret_is_accepted(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET", "a" * 32)

    loaded = Settings(_env_file=None)
    assert loaded.JWT_SECRET == "a" * 32


def test_load_settings_error_omits_secret_values(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    secret = "short-secret"
    monkeypatch.setenv("JWT_SECRET", secret)

    with pytest.raises(RuntimeError) as exc_info:
        load_settings()

    message = str(exc_info.value)
    assert "JWT_SECRET" in message
    assert secret not in message
    assert "input_value" not in message


def test_extra_env_keys_are_ignored(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret-value")
    monkeypatch.setenv("UNUSED_PROVIDER_TOKEN", "should-be-ignored-secret")

    loaded = Settings(_env_file=None)
    assert loaded.GEMINI_API_KEY == "gemini-secret-value"
    assert not hasattr(loaded, "UNUSED_PROVIDER_TOKEN")
