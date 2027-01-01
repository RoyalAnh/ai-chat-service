import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    session_id: uuid.UUID
    user_id: str | None = Field(default=None, min_length=1, max_length=255)
    message: str = Field(..., min_length=1, max_length=8000)

    @field_validator("user_id")
    @classmethod
    def reject_blank_user_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("message")
    @classmethod
    def reject_blank_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class MessageOut(BaseModel):
    role: str
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SessionHistoryOut(BaseModel):
    session_id: uuid.UUID
    messages: list[MessageOut]


# SSE event payloads
class DeltaEvent(BaseModel):
    text: str


class DoneEvent(BaseModel):
    session_id: uuid.UUID


class FailedEvent(BaseModel):
    error: str = "The assistant could not complete this response."


class HeartbeatEvent(BaseModel):
    status: str = "alive"
