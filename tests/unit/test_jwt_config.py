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
