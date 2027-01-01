from urllib.parse import urlparse

from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_OPENAI_API_MODES = ("responses", "chat_completions")
LOCAL_OPENAI_HOSTS = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})
OFFICIAL_OPENAI_HOSTS = frozenset({"api.openai.com"})
OFFICIAL_OPENAI_BASE_URL = "https://api.openai.com/v1"


def normalize_openai_base_url(value: str | None) -> str:
    return (value or "").strip()


def openai_base_url_hostname(base_url: str | None) -> str | None:
    normalized = normalize_openai_base_url(base_url)
    if not normalized:
        return None
    parsed = urlparse(normalized)
    if parsed.hostname:
        return parsed.hostname.lower()
    return urlparse(f"//{normalized}").hostname


def is_local_openai_base_url(base_url: str | None) -> bool:
    hostname = openai_base_url_hostname(base_url)
    return hostname in LOCAL_OPENAI_HOSTS


def is_official_openai_base_url(base_url: str | None) -> bool:
    normalized = normalize_openai_base_url(base_url)
    if not normalized:
        return True
    hostname = openai_base_url_hostname(normalized)
    return hostname in OFFICIAL_OPENAI_HOSTS


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    DATABASE_URL: str = "postgresql+asyncpg://chatuser:chatpass@localhost:5432/chatdb"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = ""
    OPENAI_API_MODE: str = ""
    OPENAI_TRACING_DISABLED: bool = False
    AGENT_NAME: str = "Assistant"
    HEARTBEAT_INTERVAL: int = 15
    CONTEXT_MAX_MESSAGES: int = 20
    CONTEXT_MAX_CHARS: int = 16000
    JWT_SECRET: str = ""

    @field_validator("JWT_SECRET")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if not isinstance(value, str) or len(value.strip()) < 32:
            raise ValueError(
                "JWT_SECRET is required and must be a random string of at least 32 characters"
            )
        return value

    @field_validator("OPENAI_BASE_URL", "OPENAI_API_MODE", mode="before")
    @classmethod
    def strip_optional_openai_strings(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("OPENAI_API_MODE")
    @classmethod
    def validate_openai_api_mode(cls, value: str) -> str:
        if value and value not in ALLOWED_OPENAI_API_MODES:
            raise ValueError(
                'OPENAI_API_MODE must be "responses" or "chat_completions"'
            )
        return value

    def resolved_openai_api_mode(self) -> str:
        if self.OPENAI_API_MODE:
            return self.OPENAI_API_MODE
        if normalize_openai_base_url(self.OPENAI_BASE_URL):
            return "chat_completions"
        return "responses"

    def tracing_disabled(self) -> bool:
        if self.OPENAI_TRACING_DISABLED:
            return True
        return not is_official_openai_base_url(self.OPENAI_BASE_URL)


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        error_text = str(exc)
        if "JWT_SECRET" in error_text:
            raise RuntimeError(
                "Configuration error: JWT_SECRET is required and must be a random "
                "string of at least 32 characters."
            ) from exc
        raise RuntimeError(f"Configuration error: {error_text}") from exc


settings = load_settings()
