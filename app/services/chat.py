import asyncio
import json
import logging
import uuid
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import ClientDisconnect

from app.config import settings
from app.models.db import ChatMessage, MessageRole
from app.repositories.chat import ChatRepository, SessionNotFoundError
from app.services.agent import CLIENT_ERROR_MESSAGE, stream_agent_response

logger = logging.getLogger(__name__)

SSE_AGENT_TASK_NAME = "sse-agent"
SSE_HEARTBEAT_TASK_NAME = "sse-heartbeat"


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _failed_event() -> str:
    return _sse("agent.workflow.failed", {"error": CLIENT_ERROR_MESSAGE})


def trim_context_messages(
    messages: list[ChatMessage], max_chars: int
) -> list[ChatMessage]:
    """Keep a contiguous suffix of the newest messages within max_chars."""
    selected: list[ChatMessage] = []
    total = 0
    for message in reversed(messages):
        length = len(message.content)
        if selected and total + length > max_chars:
            break
        if not selected and length > max_chars:
            break
        selected.append(message)
        total += length
    selected.reverse()
    return selected


async def prepare_chat_turn(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: str,
    message: str,
) -> ChatMessage:
    repo = ChatRepository(db)
    await repo.get_or_create_session(session_id, user_id)
    user_message = await repo.add_message(session_id, MessageRole.user, message)
    await db.commit()
    return user_message


async def _cancel_task(task: asyncio.Task | None) -> None:
    if task is None:
        return

    if not task.done():
        task.cancel()

    try:
        await task
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling() and not task.cancelled():
            raise
    except Exception:
        logger.exception("Background SSE task failed during cleanup")


async def _stop_background_tasks(*tasks: asyncio.Task | None) -> None:
    for task in tasks:
        await _cancel_task(task)


async def stream_chat(
    db: AsyncSession,
    session_id: uuid.UUID,
    message: str,
    current_message_id: uuid.UUID,
) -> AsyncGenerator[str, None]:
    repo = ChatRepository(db)
    full_response = ""
    failed = False
    heartbeat_task: asyncio.Task | None = None
    agent_task: asyncio.Task | None = None
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    history: list[dict[str, str]] = []

    async def heartbeat_producer():
        while True:
            await asyncio.sleep(settings.HEARTBEAT_INTERVAL)
            await queue.put(_sse("heartbeat", {"status": "alive"}))

    async def agent_producer():
        nonlocal full_response, failed
        agent_stream = stream_agent_response(message, history)
        saw_terminal_event = False
        try:
            async for event_type, data in agent_stream:
                if event_type == "delta":
                    text = data.get("text")
                    if isinstance(text, str) and text:
                        full_response += text
                        await queue.put(_sse("agent.message.delta", {"text": text}))
                elif event_type == "done":
                    saw_terminal_event = True
                    await queue.put(None)
                    return
                elif event_type == "error":
                    saw_terminal_event = True
                    failed = True
                    logger.error(
                        "Agent stream failed for session %s",
                        session_id,
                    )
                    await queue.put(_failed_event())
                    await queue.put(None)
                    return

            if not saw_terminal_event:
                failed = True
                logger.error(
                    "Agent stream ended without a terminal event for session %s",
                    session_id,
                )
                await queue.put(_failed_event())
                await queue.put(None)
        except asyncio.CancelledError:
            raise
        except Exception:
            failed = True
            logger.exception("Agent producer failed for session %s", session_id)
            await queue.put(_failed_event())
            await queue.put(None)
        finally:
            await agent_stream.aclose()

    try:
        history_msgs = await repo.get_messages_for_context(
            session_id,
            exclude_message_id=current_message_id,
            limit=settings.CONTEXT_MAX_MESSAGES,
        )
        history_msgs = trim_context_messages(
            history_msgs, settings.CONTEXT_MAX_CHARS
        )
        history = [
            {"role": msg.role.value, "content": msg.content}
            for msg in history_msgs
        ]

        heartbeat_task = asyncio.create_task(
            heartbeat_producer(),
            name=SSE_HEARTBEAT_TASK_NAME,
        )
        agent_task = asyncio.create_task(
            agent_producer(),
            name=SSE_AGENT_TASK_NAME,
        )

        while True:
            item = await queue.get()
            if item is None:
                break
            yield item

        if failed:
            return

        if not full_response:
            logger.error(
                "Chat stream completed without assistant text for session %s",
                session_id,
            )
            yield _failed_event()
            return

        try:
            await repo.add_message(session_id, MessageRole.assistant, full_response)
            await repo.touch_session(session_id)
            await db.commit()
        except Exception:
            logger.exception(
                "Failed to persist assistant response for session %s",
                session_id,
            )
            await db.rollback()
            yield _failed_event()
            return

        yield _sse("agent.message.done", {"session_id": str(session_id)})

    except (asyncio.CancelledError, GeneratorExit, ClientDisconnect):
        raise
    except Exception:
        logger.exception("Chat stream failed for session %s", session_id)
        try:
            await db.rollback()
        except Exception:
            logger.exception(
                "Failed to rollback chat stream transaction for session %s",
                session_id,
            )
        yield _failed_event()
    finally:
        await _stop_background_tasks(heartbeat_task, agent_task)


# Re-export for callers that prepare a turn before streaming.
__all__ = [
    "SSE_AGENT_TASK_NAME",
    "SSE_HEARTBEAT_TASK_NAME",
    "SessionNotFoundError",
    "prepare_chat_turn",
    "stream_chat",
    "trim_context_messages",
]
