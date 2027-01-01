"""Session ownership, validation, ordering, context limits, and turn locking."""
import asyncio
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.db import ChatMessage, ChatSession, MessageRole
from app.services.chat import trim_context_messages
from tests.conftest import auth_header


async def _mock_agent(message: str, history: list):
    yield "delta", {"text": "ok"}
    yield "done", {"full_response": "ok"}


async def _consume_chat(client, session_id, user_id, message="Hello"):
    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "session_id": str(session_id),
            "user_id": user_id,
            "message": message,
        },
    )
    if response.status_code == 200:
        _ = response.text
    return response


async def _insert_session_with_messages(
    test_engine,
    session_id,
    user_id,
    contents: list[tuple[str, str]],
    *,
    created_at: datetime | None = None,
):
    SessionLocal = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False
    )
    timestamp = created_at or datetime.now(timezone.utc)
    async with SessionLocal() as db:
        db.add(ChatSession(id=session_id, user_id=user_id))
        for index, (role, content) in enumerate(contents, start=1):
            db.add(
                ChatMessage(
                    session_id=session_id,
                    role=MessageRole(role),
                    content=content,
                    sequence=index,
                    created_at=timestamp,
                )
            )
        await db.commit()


@pytest.mark.asyncio
async def test_other_user_cannot_post_to_existing_session(
    client, sample_session_id, sample_user_id
):
    with patch("app.services.chat.stream_agent_response", side_effect=_mock_agent):
        created = await _consume_chat(
            client, sample_session_id, sample_user_id, "Hello"
        )
        assert created.status_code == 200

        stolen = await client.post(
            "/api/v1/chat/stream",
            json={
                "session_id": str(sample_session_id),
                "user_id": "other-user-999",
                "message": "Steal this session",
            },
            headers=auth_header("other-user-999"),
        )

    assert stolen.status_code == 404
    assert stolen.json() == {"detail": "Session not found"}

    history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        params={"user_id": sample_user_id},
    )
    assert history.status_code == 200
    messages = history.json()["messages"]
    assert [m["content"] for m in messages] == ["Hello", "ok"]


@pytest.mark.asyncio
async def test_new_session_is_created_from_client_id(
    client, sample_session_id, sample_user_id
):
    with patch("app.services.chat.stream_agent_response", side_effect=_mock_agent):
        response = await _consume_chat(
            client, sample_session_id, sample_user_id, "Start"
        )

    assert response.status_code == 200
    history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        params={"user_id": sample_user_id},
    )
    assert history.status_code == 200
    assert len(history.json()["messages"]) == 2


@pytest.mark.asyncio
async def test_concurrent_session_create_does_not_return_500(
    client, sample_user_id
):
    session_id = uuid.uuid4()

    async def _hanging_agent(message, history):
        await asyncio.sleep(0.05)
        yield "delta", {"text": "ok"}
        yield "done", {"full_response": "ok"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_hanging_agent
    ):
        first, second = await asyncio.gather(
            client.post(
                "/api/v1/chat/stream",
                json={
                    "session_id": str(session_id),
                    "user_id": sample_user_id,
                    "message": "one",
                },
            ),
            client.post(
                "/api/v1/chat/stream",
                json={
                    "session_id": str(session_id),
                    "user_id": sample_user_id,
                    "message": "two",
                },
            ),
        )

    statuses = {first.status_code, second.status_code}
    assert 500 not in statuses
    assert 200 in statuses
    assert statuses <= {200, 409}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"user_id": "   ", "message": "Hello"},
        {"user_id": "user-1", "message": "   "},
        {"user_id": "u" * 256, "message": "Hello"},
        {"user_id": "user-1", "message": "m" * 8001},
    ],
)
async def test_invalid_chat_input_returns_422(client, payload):
    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "session_id": str(uuid.uuid4()),
            **payload,
        },
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_messages_with_same_created_at_keep_sequence_order(
    client, test_engine, sample_session_id, sample_user_id
):
    shared_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    await _insert_session_with_messages(
        test_engine,
        sample_session_id,
        sample_user_id,
        [
            ("user", "first"),
            ("assistant", "second"),
            ("user", "third"),
        ],
        created_at=shared_time,
    )

    history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        params={"user_id": sample_user_id},
    )
    assert [m["content"] for m in history.json()["messages"]] == [
        "first",
        "second",
        "third",
    ]

    captured: dict = {}

    async def _capturing_agent(message, history):
        captured["message"] = message
        captured["history"] = history
        yield "delta", {"text": "fourth-reply"}
        yield "done", {"full_response": "fourth-reply"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_capturing_agent
    ):
        response = await _consume_chat(
            client, sample_session_id, sample_user_id, "fourth"
        )

    assert response.status_code == 200
    model_input = captured["history"] + [
        {"role": "user", "content": captured["message"]}
    ]
    contents = [item["content"] for item in model_input]
    assert contents == ["first", "second", "third", "fourth"]
    assert contents.count("fourth") == 1


@pytest.mark.asyncio
async def test_long_history_sends_only_recent_context(
    client, test_engine, sample_session_id, sample_user_id
):
    prior = []
    for index in range(25):
        role = "user" if index % 2 == 0 else "assistant"
        prior.append((role, f"msg-{index:02d}"))

    await _insert_session_with_messages(
        test_engine, sample_session_id, sample_user_id, prior
    )

    captured: dict = {}

    async def _capturing_agent(message, history):
        captured["history"] = history
        yield "delta", {"text": "ok"}
        yield "done", {"full_response": "ok"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_capturing_agent
    ):
        response = await _consume_chat(
            client, sample_session_id, sample_user_id, "latest-question"
        )

    assert response.status_code == 200
    history_contents = [item["content"] for item in captured["history"]]
    assert history_contents == [f"msg-{index:02d}" for index in range(5, 25)]
    assert "latest-question" not in history_contents
    assert len(history_contents) == 20

    full_history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        params={"user_id": sample_user_id},
    )
    stored = [m["content"] for m in full_history.json()["messages"]]
    assert stored[:25] == [f"msg-{index:02d}" for index in range(25)]
    assert stored[-2:] == ["latest-question", "ok"]
    assert len(stored) == 27


@pytest.mark.asyncio
async def test_context_respects_character_limit(
    client, test_engine, sample_session_id, sample_user_id, monkeypatch
):
    monkeypatch.setattr("app.services.chat.settings.CONTEXT_MAX_CHARS", 10)
    await _insert_session_with_messages(
        test_engine,
        sample_session_id,
        sample_user_id,
        [
            ("user", "aaaa"),
            ("assistant", "bbbb"),
            ("user", "cccc"),
            ("assistant", "dddd"),
        ],
    )

    captured: dict = {}

    async def _capturing_agent(message, history):
        captured["history"] = history
        yield "delta", {"text": "ok"}
        yield "done", {"full_response": "ok"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_capturing_agent
    ):
        response = await _consume_chat(
            client, sample_session_id, sample_user_id, "eeee"
        )

    assert response.status_code == 200
    assert [item["content"] for item in captured["history"]] == ["cccc", "dddd"]


@pytest.mark.asyncio
async def test_concurrent_turns_same_session_return_409(
    client, sample_session_id, sample_user_id
):
    started = asyncio.Event()
    release = asyncio.Event()

    async def _hanging_agent(message, history):
        started.set()
        await release.wait()
        yield "delta", {"text": "ok"}
        yield "done", {"full_response": "ok"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_hanging_agent
    ):
        first_task = asyncio.create_task(
            client.post(
                "/api/v1/chat/stream",
                json={
                    "session_id": str(sample_session_id),
                    "user_id": sample_user_id,
                    "message": "first",
                },
            )
        )
        await asyncio.wait_for(started.wait(), timeout=2)

        conflict = await client.post(
            "/api/v1/chat/stream",
            json={
                "session_id": str(sample_session_id),
                "user_id": sample_user_id,
                "message": "second",
            },
        )
        assert conflict.status_code == 409

        history_during = await client.get(
            f"/api/v1/sessions/{sample_session_id}/history",
            params={"user_id": sample_user_id},
        )
        assert [m["content"] for m in history_during.json()["messages"]] == [
            "first"
        ]

        release.set()
        first = await asyncio.wait_for(first_task, timeout=2)
        assert first.status_code == 200

        follow_up = await _consume_chat(
            client, sample_session_id, sample_user_id, "third"
        )
        assert follow_up.status_code == 200


@pytest.mark.asyncio
async def test_lock_released_after_client_disconnect(
    client, sample_session_id, sample_user_id
):
    started = asyncio.Event()
    release = asyncio.Event()

    async def _hanging_agent(message, history):
        started.set()
        await release.wait()
        yield "delta", {"text": "ok"}
        yield "done", {"full_response": "ok"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_hanging_agent
    ):
        first_task = asyncio.create_task(
            client.post(
                "/api/v1/chat/stream",
                json={
                    "session_id": str(sample_session_id),
                    "user_id": sample_user_id,
                    "message": "first",
                },
            )
        )
        await asyncio.wait_for(started.wait(), timeout=2)
        first_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first_task

        release.set()
        follow_up = await _consume_chat(
            client, sample_session_id, sample_user_id, "after-disconnect"
        )
        assert follow_up.status_code == 200


@pytest.mark.asyncio
async def test_different_sessions_can_run_in_parallel(client, sample_user_id):
    session_a = uuid.uuid4()
    session_b = uuid.uuid4()
    started_a = asyncio.Event()
    started_b = asyncio.Event()
    release = asyncio.Event()

    async def _hanging_agent(message, history):
        if message == "from-a":
            started_a.set()
        else:
            started_b.set()
        await release.wait()
        yield "delta", {"text": "ok"}
        yield "done", {"full_response": "ok"}

    with patch(
        "app.services.chat.stream_agent_response", side_effect=_hanging_agent
    ):
        task_a = asyncio.create_task(
            client.post(
                "/api/v1/chat/stream",
                json={
                    "session_id": str(session_a),
                    "user_id": sample_user_id,
                    "message": "from-a",
                },
            )
        )
        task_b = asyncio.create_task(
            client.post(
                "/api/v1/chat/stream",
                json={
                    "session_id": str(session_b),
                    "user_id": sample_user_id,
                    "message": "from-b",
                },
            )
        )
        await asyncio.wait_for(started_a.wait(), timeout=2)
        await asyncio.wait_for(started_b.wait(), timeout=2)
        release.set()
        response_a, response_b = await asyncio.gather(task_a, task_b)

    assert response_a.status_code == 200
    assert response_b.status_code == 200


def test_trim_context_keeps_contiguous_newest_messages():
    messages = [
        ChatMessage(
            session_id=uuid.uuid4(),
            role=MessageRole.user,
            content="aaaa",
            sequence=1,
        ),
        ChatMessage(
            session_id=uuid.uuid4(),
            role=MessageRole.assistant,
            content="bbbbbb",
            sequence=2,
        ),
        ChatMessage(
            session_id=uuid.uuid4(),
            role=MessageRole.user,
            content="cc",
            sequence=3,
        ),
    ]
    trimmed = trim_context_messages(messages, max_chars=8)
    assert [m.content for m in trimmed] == ["bbbbbb", "cc"]
