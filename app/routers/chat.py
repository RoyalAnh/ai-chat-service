import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse
from starlette.types import Send

from app.database import finalize_session, get_db
from app.dependencies import get_current_user_id, resolve_request_user_id
from app.repositories.chat import ChatRepository, SessionNotFoundError
from app.schemas.chat import ChatRequest, SessionHistoryOut, MessageOut
from app.services.chat import prepare_chat_turn, stream_chat
from app.services.session_lock import try_acquire_session_turn_lock

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")


async def _aclose_body_iterator(iterator) -> None:
    aclose = getattr(iterator, "aclose", None)
    if not callable(aclose):
        return

    close_task = asyncio.ensure_future(aclose())
    try:
        await asyncio.shield(close_task)
    except asyncio.CancelledError:
        await close_task
        raise
    except Exception:
        logger.exception("Failed to close SSE response iterator")


class SSEStreamingResponse(StreamingResponse):
    """StreamingResponse that always closes the body iterator on exit or cancel."""

    async def stream_response(self, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": self.status_code,
                "headers": self.raw_headers,
            }
        )
        try:
            async for chunk in self.body_iterator:
                if not isinstance(chunk, bytes):
                    chunk = chunk.encode(self.charset)
                await send(
                    {"type": "http.response.body", "body": chunk, "more_body": True}
                )

            await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            await _aclose_body_iterator(self.body_iterator)


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
    authenticated_user_id: str = Depends(get_current_user_id),
):
    user_id = resolve_request_user_id(authenticated_user_id, body.user_id)
    lock = await try_acquire_session_turn_lock(db, body.session_id)
    if lock is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A chat turn is already in progress for this session",
        )

    try:
        user_message = await prepare_chat_turn(
            db, body.session_id, user_id, body.message
        )
    except SessionNotFoundError:
        await lock.release()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )
    except Exception:
        await lock.release()
        raise

    async def locked_stream():
        try:
            async for chunk in stream_chat(
                db, body.session_id, body.message, user_message.id
            ):
                yield chunk
        finally:
            try:
                await lock.release()
            finally:
                # FastAPI closes yield dependencies before the streaming body is
                # sent, so the request session may be reused and must be closed
                # here on success, error, or disconnect.
                await finalize_session(db, rollback=True)

    return SSEStreamingResponse(
        locked_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions/{session_id}/history", response_model=SessionHistoryOut)
async def get_session_history(
    session_id: uuid.UUID,
    user_id: str | None = Query(default=None, min_length=1, max_length=255),
    db: AsyncSession = Depends(get_db),
    authenticated_user_id: str = Depends(get_current_user_id),
):
    resolved_user_id = resolve_request_user_id(authenticated_user_id, user_id)
    repo = ChatRepository(db)
    session = await repo.get_session_history(session_id, resolved_user_id)

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    return SessionHistoryOut(
        session_id=session.id,
        messages=[
            MessageOut(
                role=msg.role.value,
                content=msg.content,
                created_at=msg.created_at,
            )
            for msg in sorted(session.messages, key=lambda m: m.sequence)
        ],
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: uuid.UUID,
    user_id: str | None = Query(default=None, min_length=1, max_length=255),
    db: AsyncSession = Depends(get_db),
    authenticated_user_id: str = Depends(get_current_user_id),
):
    resolved_user_id = resolve_request_user_id(authenticated_user_id, user_id)
    repo = ChatRepository(db)
    deleted = await repo.delete_session(session_id, resolved_user_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )
    await db.commit()
