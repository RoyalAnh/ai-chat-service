import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.db import ChatMessage, ChatSession, MessageRole


class SessionNotFoundError(Exception):
    """Raised when a session is missing or belongs to another user."""


class ChatRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_session_by_id(self, session_id: uuid.UUID) -> ChatSession | None:
        result = await self.db.execute(
            select(ChatSession).where(ChatSession.id == session_id)
        )
        return result.scalar_one_or_none()

    async def get_or_create_session(
        self, session_id: uuid.UUID, user_id: str
    ) -> ChatSession:
        session = await self.get_session_by_id(session_id)
        if session is not None:
            if session.user_id != user_id:
                raise SessionNotFoundError
            return session

        try:
            async with self.db.begin_nested():
                session = ChatSession(id=session_id, user_id=user_id)
                self.db.add(session)
                await self.db.flush()
            return session
        except IntegrityError:
            session = await self.get_session_by_id(session_id)
            if session is None:
                raise
            if session.user_id != user_id:
                raise SessionNotFoundError
            return session

    async def add_message(
        self, session_id: uuid.UUID, role: MessageRole, content: str
    ) -> ChatMessage:
        sequence = await self._next_sequence(session_id)
        message = ChatMessage(
            session_id=session_id,
            role=role,
            content=content,
            sequence=sequence,
        )
        self.db.add(message)
        await self.db.flush()
        return message

    async def get_session_history(
        self, session_id: uuid.UUID, user_id: str
    ) -> ChatSession | None:
        result = await self.db.execute(
            select(ChatSession)
            .where(
                ChatSession.id == session_id,
                ChatSession.user_id == user_id,
            )
            .options(selectinload(ChatSession.messages))
        )
        return result.scalar_one_or_none()

    async def get_messages_for_context(
        self,
        session_id: uuid.UUID,
        *,
        exclude_message_id: uuid.UUID,
        limit: int,
    ) -> list[ChatMessage]:
        result = await self.db.execute(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == session_id,
                ChatMessage.id != exclude_message_id,
            )
            .order_by(ChatMessage.sequence.desc())
            .limit(limit)
        )
        messages = list(result.scalars().all())
        messages.reverse()
        return messages

    async def delete_session(self, session_id: uuid.UUID, user_id: str) -> bool:
        result = await self.db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user_id,
            )
        )
        session = result.scalar_one_or_none()
        if session is None:
            return False
        await self.db.delete(session)
        return True

    async def touch_session(self, session_id: uuid.UUID) -> None:
        result = await self.db.execute(
            select(ChatSession).where(ChatSession.id == session_id)
        )
        session = result.scalar_one_or_none()
        if session:
            session.updated_at = datetime.now(timezone.utc)

    async def _next_sequence(self, session_id: uuid.UUID) -> int:
        result = await self.db.execute(
            select(func.coalesce(func.max(ChatMessage.sequence), 0)).where(
                ChatMessage.session_id == session_id
            )
        )
        return int(result.scalar_one()) + 1
