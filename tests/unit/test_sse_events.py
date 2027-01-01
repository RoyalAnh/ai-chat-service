"""
Unit test: verify SSE events are emitted in correct order.
The OpenAI agent is mocked — no real API calls.
"""
import json
from collections.abc import AsyncGenerator
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.db import ChatMessage, MessageRole
from app.services.agent import CLIENT_ERROR_MESSAGE
from app.services.chat import prepare_chat_turn, stream_chat


async def _fake_agent_stream(
    message: str, history: list
) -> AsyncGenerator[tuple[str, dict], None]:
    """Mock agent that yields two delta chunks then done."""
    yield "delta", {"text": "Hello"}
    yield "delta", {"text": " world"}
    yield "done", {"full_response": "Hello world"}


async def collect_sse_events(gen) -> list[tuple[str, str]]:
    """Parse raw SSE text into list of (event_name, data) tuples."""
    events = []
    current_event = None
    async for chunk in gen:
        for line in chunk.splitlines():
            if line.startswith("event: "):
                current_event = line[len("event: "):]
            elif line.startswith("data: ") and current_event:
                events.append((current_event, line[len("data: "):]))
                current_event = None
    return events


async def _messages_for_session(db_session, session_id):
    result = await db_session.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.sequence)
    )
    return list(result.scalars().all())


async def _start_turn(db_session, session_id, user_id, message="Hi"):
    user_message = await prepare_chat_turn(
        db_session, session_id, user_id, message
    )
    return stream_chat(db_session, session_id, message, user_message.id)


@pytest.mark.asyncio
async def test_sse_event_order(db_session, sample_session_id, sample_user_id):
    """Delta events should arrive before the done event."""
    with patch(
        "app.services.chat.stream_agent_response",
        side_effect=_fake_agent_stream,
    ):
        gen = await _start_turn(db_session, sample_session_id, sample_user_id)
        events = await collect_sse_events(gen)

    event_names = [e[0] for e in events]

    # Should have at least 2 deltas + 1 done
    delta_events = [e for e in events if e[0] == "agent.message.delta"]
    done_events = [e for e in events if e[0] == "agent.message.done"]

    assert len(delta_events) == 2, f"Expected 2 delta events, got {delta_events}"
    assert len(done_events) == 1, f"Expected 1 done event, got {done_events}"

    # done must come last
    assert event_names.index("agent.message.done") > event_names.index(
        "agent.message.delta"
    ), "done event must come after delta events"
    assert event_names[-1] == "agent.message.done"
    assert "agent.workflow.failed" not in event_names
    assert event_names == [
        "agent.message.delta",
        "agent.message.delta",
        "agent.message.done",
    ]


@pytest.mark.asyncio
async def test_success_persists_reply_before_done(
    db_session, sample_session_id, sample_user_id
):
    """The assistant reply must be committed before the client receives done."""
    with patch(
        "app.services.chat.stream_agent_response",
        side_effect=_fake_agent_stream,
    ):
        gen = await _start_turn(db_session, sample_session_id, sample_user_id)
        saw_done = False
        async for chunk in gen:
            if "event: agent.message.done" in chunk:
                messages = await _messages_for_session(db_session, sample_session_id)
                assistant = [m for m in messages if m.role == MessageRole.assistant]
                assert len(assistant) == 1
                assert assistant[0].content == "Hello world"
                saw_done = True

    assert saw_done


@pytest.mark.asyncio
async def test_sse_error_event(db_session, sample_session_id, sample_user_id):
    """On agent error, a failed event should be emitted and done must not follow."""

    async def _failing_agent(message, history):
        yield "error", {"error": "Something went wrong: secret-internal-trace"}

    with patch(
        "app.services.chat.stream_agent_response",
        side_effect=_failing_agent,
    ):
        gen = await _start_turn(db_session, sample_session_id, sample_user_id)
        events = await collect_sse_events(gen)

    event_names = [e[0] for e in events]
    assert event_names[-1] == "agent.workflow.failed"
    assert event_names.count("agent.workflow.failed") == 1
    assert "agent.message.done" not in event_names

    failed_payload = json.loads(events[-1][1])
    assert failed_payload["error"] == CLIENT_ERROR_MESSAGE
    assert "secret-internal-trace" not in events[-1][1]
    assert "Something went wrong" not in events[-1][1]

    messages = await _messages_for_session(db_session, sample_session_id)
    assert [m.role for m in messages] == [MessageRole.user]


@pytest.mark.asyncio
async def test_sse_error_after_deltas_does_not_persist_partial_reply(
    db_session, sample_session_id, sample_user_id
):
    async def _failing_after_deltas(message, history):
        yield "delta", {"text": "Hello"}
        yield "delta", {"text": " world"}
        yield "error", {"error": "provider exploded with sk-internal"}

    with patch(
        "app.services.chat.stream_agent_response",
        side_effect=_failing_after_deltas,
    ):
        gen = await _start_turn(db_session, sample_session_id, sample_user_id)
        events = await collect_sse_events(gen)

    event_names = [e[0] for e in events]
    assert event_names == [
        "agent.message.delta",
        "agent.message.delta",
        "agent.workflow.failed",
    ]
    assert "agent.message.done" not in event_names
    assert "sk-internal" not in "".join(data for _, data in events)
    assert json.loads(events[-1][1])["error"] == CLIENT_ERROR_MESSAGE

    messages = await _messages_for_session(db_session, sample_session_id)
    assert [m.role for m in messages] == [MessageRole.user]
    assert messages[0].content == "Hi"


@pytest.mark.asyncio
async def test_error_before_agent_emits_failed_event(
    db_session, sample_session_id, sample_user_id
):
    async def _boom(*_args, **_kwargs):
        raise RuntimeError("database unavailable: password=super-secret")

    user_message = await prepare_chat_turn(
        db_session, sample_session_id, sample_user_id, "Hi"
    )
    with patch(
        "app.repositories.chat.ChatRepository.get_messages_for_context",
        side_effect=_boom,
    ):
        gen = stream_chat(
            db_session, sample_session_id, "Hi", user_message.id
        )
        events = await collect_sse_events(gen)

    event_names = [e[0] for e in events]
    assert event_names == ["agent.workflow.failed"]
    assert "agent.message.done" not in event_names
    payload = events[0][1]
    assert json.loads(payload)["error"] == CLIENT_ERROR_MESSAGE
    assert "super-secret" not in payload
    assert "database unavailable" not in payload


@pytest.mark.asyncio
async def test_persist_failure_emits_failed_event(
    db_session, sample_session_id, sample_user_id
):
    commit_calls = {"count": 0}

    async def _failing_commit():
        commit_calls["count"] += 1
        raise RuntimeError("commit failed: constraint uq_secret")

    user_message = await prepare_chat_turn(
        db_session, sample_session_id, sample_user_id, "Hi"
    )
    with patch(
        "app.services.chat.stream_agent_response",
        side_effect=_fake_agent_stream,
    ), patch.object(db_session, "commit", side_effect=_failing_commit):
        gen = stream_chat(
            db_session, sample_session_id, "Hi", user_message.id
        )
        events = await collect_sse_events(gen)

    event_names = [e[0] for e in events]
    assert event_names[-1] == "agent.workflow.failed"
    assert "agent.message.done" not in event_names
    assert json.loads(events[-1][1])["error"] == CLIENT_ERROR_MESSAGE
    assert "uq_secret" not in "".join(data for _, data in events)
    assert commit_calls["count"] >= 1

    await db_session.rollback()
    messages = await _messages_for_session(db_session, sample_session_id)
    assistant = [m for m in messages if m.role == MessageRole.assistant]
    assert assistant == []
