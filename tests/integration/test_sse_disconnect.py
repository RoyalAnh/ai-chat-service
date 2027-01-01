"""ASGI disconnect tests: background SSE tasks must stop with the response."""
import asyncio
import json
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database import finalize_session, get_db
from app.main import app
from app.services.chat import SSE_AGENT_TASK_NAME, SSE_HEARTBEAT_TASK_NAME
from tests.conftest import create_test_token


def _running_sse_tasks() -> list[asyncio.Task]:
    names = {SSE_AGENT_TASK_NAME, SSE_HEARTBEAT_TASK_NAME}
    return [
        task
        for task in asyncio.all_tasks()
        if task.get_name() in names and not task.done()
    ]


async def _call_stream_and_disconnect(
    test_engine,
    *,
    disconnect_when: asyncio.Event,
    send_gate: asyncio.Event | None = None,
    on_body=None,
):
    TestSessionLocal = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db():
        async with TestSessionLocal() as session:
            try:
                yield session
            except BaseException:
                await finalize_session(session, rollback=True)
                raise
            else:
                await finalize_session(session, rollback=False)

    app.dependency_overrides[get_db] = override_get_db

    session_id = uuid.uuid4()
    body = json.dumps(
        {
            "session_id": str(session_id),
            "user_id": "disconnect-user",
            "message": "Hello",
        }
    ).encode()

    request_sent = False
    disconnected = asyncio.Event()

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if (
            send_gate is not None
            and message["type"] == "http.response.body"
            and message.get("body")
        ):
            if on_body is not None:
                on_body()
            await send_gate.wait()
        return None

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/v1/chat/stream",
        "raw_path": b"/api/v1/chat/stream",
        "query_string": b"",
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (
                b"authorization",
                f"Bearer {create_test_token('disconnect-user')}".encode(),
            ),
        ],
        "client": ("127.0.0.1", 123),
        "server": ("test", 80),
    }

    app_task = asyncio.create_task(app(scope, receive, send))
    try:
        await asyncio.wait_for(disconnect_when.wait(), timeout=2)
        disconnected.set()
        if send_gate is not None:
            send_gate.set()
        await asyncio.wait_for(app_task, timeout=2)
    finally:
        disconnected.set()
        if send_gate is not None:
            send_gate.set()
        if not app_task.done():
            app_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await app_task
        app.dependency_overrides.clear()

    leftover = _running_sse_tasks()
    assert leftover == [], f"SSE tasks still running: {leftover}"


@pytest.mark.asyncio
async def test_disconnect_while_waiting_for_agent(test_engine):
    agent_waiting = asyncio.Event()
    release_agent = asyncio.Event()

    async def _hanging_agent(message, history):
        agent_waiting.set()
        await release_agent.wait()
        yield "delta", {"text": "late"}
        yield "done", {"full_response": "late"}

    with patch("app.services.chat.stream_agent_response", side_effect=_hanging_agent):
        await _call_stream_and_disconnect(
            test_engine,
            disconnect_when=agent_waiting,
        )

    release_agent.set()


@pytest.mark.asyncio
async def test_disconnect_while_sending_chunk(test_engine):
    sending_chunk = asyncio.Event()
    send_gate = asyncio.Event()

    async def _quick_agent(message, history):
        yield "delta", {"text": "Hello"}
        await asyncio.sleep(30)
        yield "done", {"full_response": "Hello"}

    def _mark_sending():
        sending_chunk.set()

    with patch("app.services.chat.stream_agent_response", side_effect=_quick_agent):
        await _call_stream_and_disconnect(
            test_engine,
            disconnect_when=sending_chunk,
            send_gate=send_gate,
            on_body=_mark_sending,
        )
