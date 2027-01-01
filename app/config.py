from urllib.parse import urlparse

from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_OPENAI_API_MODES = ("responses", "chat_completions")
ALLOWED_LLM_PROVIDERS = (
    "openai",
    "gemini",
    "anthropic",
    "openrouter",
    "deepseek",
    "custom",
)
LOCAL_OPENAI_HOSTS = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})
OFFICIAL_OPENAI_HOSTS = frozenset({"api.openai.com"})
OFFICIAL_OPENAI_BASE_URL = "https://api.openai.com/v1"

PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "openai": {
        "key_var": "OPENAI_API_KEY",
        "base_url": OFFICIAL_OPENAI_BASE_URL,
        "api_mode": "responses",
        "model": "gpt-6-luna",
    },
    "gemini": {
        "key_var": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_mode": "chat_completions",
        "model": "gemini-2.5-flash-lite",
    },
    "anthropic": {
        "key_var": "ANTHROPIC_API_KEY",
        "base_url": "https://api.anthropic.com/v1/",
        "api_mode": "chat_completions",
        "model": "claude-haiku-5-5",
    },
    "openrouter": {
        "key_var": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1",
        "api_mode": "chat_completions",
        "model": "liquid/lfm-3-1.7b:free",
    },
    "deepseek": {
        "key_var": "DEEPSEEK_API_KEY",
        "base_url": "https://api.deepseek.com",
        "api_mode": "chat_completions",
        "model": "",
    },
    "custom": {
        "key_var": "OPENAI_API_KEY",
        "base_url": "",
        "api_mode": "",
        "model": "",
    },
}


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


def format_settings_error(exc: ValidationError) -> str:
    """Return a configuration error that names fields and omits secret values."""
    parts: list[str] = []
    for err in exc.errors(include_input=False, include_url=False):
        loc = ".".join(str(item) for item in err.get("loc", ()) if item != "__root__")
        msg = str(err.get("msg") or "invalid value")
        if loc:
            parts.append(f"{loc}: {msg}")
        else:
            parts.append(msg)
    if not parts:
        return "Configuration error: invalid settings."
    return "Configuration error: " + "; ".join(parts)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql+asyncpg://chatuser:chatpass@localhost:5432/chatdb"
    LLM_PROVIDER: str = "openai"
    LLM_MODEL: str = ""
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-6-luna"
    OPENAI_BASE_URL: str = ""
    OPENAI_API_MODE: str = ""
    OPENAI_TRACING_DISABLED: bool = False
    GEMINI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    OPENROUTER_API_KEY: str = ""
    DEEPSEEK_API_KEY: str = ""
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

    @field_validator(
        "LLM_PROVIDER",
        "LLM_MODEL",
        "OPENAI_BASE_URL",
        "OPENAI_API_MODE",
        "OPENAI_MODEL",
        mode="before",
    )
    @classmethod
    def strip_optional_strings(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("LLM_PROVIDER")
    @classmethod
    def validate_llm_provider(cls, value: str) -> str:
        provider = (value or "openai").strip().lower() or "openai"
        if provider not in ALLOWED_LLM_PROVIDERS:
            raise ValueError(
                "LLM_PROVIDER must be one of: " + ", ".join(ALLOWED_LLM_PROVIDERS)
            )
        return provider

    @field_validator("OPENAI_API_MODE")
    @classmethod
    def validate_openai_api_mode(cls, value: str) -> str:
        if value and value not in ALLOWED_OPENAI_API_MODES:
            raise ValueError(
                'OPENAI_API_MODE must be "responses" or "chat_completions"'
            )
        return value

    def resolved_llm_provider(self) -> str:
        return self.LLM_PROVIDER or "openai"

    def resolved_openai_api_mode(self) -> str:
        if self.OPENAI_API_MODE:
            return self.OPENAI_API_MODE
        provider = self.resolved_llm_provider()
        if provider == "custom":
            if normalize_openai_base_url(self.OPENAI_BASE_URL):
                return "chat_completions"
            return "responses"
        if provider == "openai" and normalize_openai_base_url(self.OPENAI_BASE_URL):
            return "chat_completions"
        return PROVIDER_DEFAULTS[provider]["api_mode"] or "responses"

    def resolved_base_url(self) -> str:
        override = normalize_openai_base_url(self.OPENAI_BASE_URL)
        if override:
            return override
        provider = self.resolved_llm_provider()
        if provider == "openai":
            return ""
        if provider == "custom":
            return ""
        return PROVIDER_DEFAULTS[provider]["base_url"]

    def resolved_model(self) -> str:
        if self.LLM_MODEL:
            return self.LLM_MODEL
        provider = self.resolved_llm_provider()
        # OPENAI_MODEL remains the backward-compatible fallback for OpenAI/custom.
        if provider in {"openai", "custom"}:
            return self.OPENAI_MODEL or PROVIDER_DEFAULTS["openai"]["model"]
        default_model = PROVIDER_DEFAULTS[provider]["model"]
        if default_model:
            return default_model
        return self.OPENAI_MODEL or PROVIDER_DEFAULTS["openai"]["model"]

    def provider_api_key_var(self) -> str:
        return PROVIDER_DEFAULTS[self.resolved_llm_provider()]["key_var"]

    def provider_api_key(self) -> str:
        return str(getattr(self, self.provider_api_key_var()) or "").strip()

    def tracing_disabled(self) -> bool:
        if self.OPENAI_TRACING_DISABLED:
            return True
        if self.resolved_llm_provider() != "openai":
            return True
        return not is_official_openai_base_url(self.OPENAI_BASE_URL)


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        raise RuntimeError(format_settings_error(exc)) from None


settings = load_settings()
