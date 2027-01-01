from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://chatuser:chatpass@localhost:5432/chatdb"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    AGENT_NAME: str = "Assistant"
    HEARTBEAT_INTERVAL: int = 15
    CONTEXT_MAX_MESSAGES: int = 20
    CONTEXT_MAX_CHARS: int = 16000
    JWT_SECRET: str = ""

    class Config:
        env_file = ".env"

    @field_validator("JWT_SECRET")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if not isinstance(value, str) or len(value.strip()) < 32:
            raise ValueError(
                "JWT_SECRET is required and must be a random string of at least 32 characters"
            )
        return value


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        raise RuntimeError(
            "Configuration error: JWT_SECRET is required and must be a random "
            "string of at least 32 characters."
        ) from exc


settings = load_settings()
