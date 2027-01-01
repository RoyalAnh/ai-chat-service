"""Adapter tests for Responses and Chat Completions stream filtering. No real OpenAI calls."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.agent import CLIENT_ERROR_MESSAGE, stream_agent_response
from app.services.chat import prepare_chat_turn, stream_chat


class _FakeStreamResult:
    def __init__(self, events):
        self._events = events
        self.cancelled = False
        self.is_complete = False

    async def stream_events(self):
        for event in self._events:
            yield event
        self.is_complete = True

    def cancel(self, mode="immediate"):
        self.cancelled = True
        self.is_complete = True


def _raw(event_type: str, delta=None):
    data = SimpleNamespace(type=event_type, delta=delta)
    return SimpleNamespace(type="raw_response_event", data=data)


async def _collect(agen):
    items = []
    async for item in agen:
        items.append(item)
    return items


@pytest.mark.asyncio
async def test_forwards_only_output_text_deltas():
    events = [
        _raw("response.output_text.delta", "Hello"),
        _raw("response.function_call_arguments.delta", '{"city":"Paris"}'),
        _raw("response.reasoning_summary_text.delta", "thinking..."),
        _raw("response.refusal.delta", "no"),
        _raw("response.output_text.delta", " world"),
        SimpleNamespace(type="run_item_stream_event", data=None),
    ]
    fake_result = _FakeStreamResult(events)

    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        collected = await _collect(stream_agent_response("Hi", []))

    assert collected == [
        ("delta", {"text": "Hello"}),
        ("delta", {"text": " world"}),
        ("done", {"full_response": "Hello world"}),
    ]
    assert fake_result.cancelled is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "event_type",
    ["response.failed", "response.incomplete", "error"],
)
async def test_terminal_provider_events_become_errors(event_type):
    events = [
        _raw("response.output_text.delta", "Hello"),
        _raw(event_type, "should-not-leak"),
        _raw("response.output_text.delta", " world"),
    ]
    fake_result = _FakeStreamResult(events)

    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        collected = await _collect(stream_agent_response("Hi", []))

    assert collected[0] == ("delta", {"text": "Hello"})
    assert collected[-1] == ("error", {"error": CLIENT_ERROR_MESSAGE})
    assert all(item[0] != "done" for item in collected)
    assert "should-not-leak" not in str(collected)


@pytest.mark.asyncio
async def test_empty_stream_is_an_error():
    fake_result = _FakeStreamResult(
        [_raw("response.function_call_arguments.delta", '{"x":1}')]
    )

    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        collected = await _collect(stream_agent_response("Hi", []))

    assert collected == [("error", {"error": CLIENT_ERROR_MESSAGE})]


@pytest.mark.asyncio
async def test_non_string_delta_is_ignored():
    events = [
        _raw("response.output_text.delta", {"text": "nope"}),
        _raw("response.output_text.delta", "OK"),
    ]
    fake_result = _FakeStreamResult(events)

    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        collected = await _collect(stream_agent_response("Hi", []))

    assert collected == [
        ("delta", {"text": "OK"}),
        ("done", {"full_response": "OK"}),
    ]


def _chat_completions_raw(event_type: str, delta=None):
    """Events emitted by openai-agents 0.0.11 Chat Completions conversion."""
    data = SimpleNamespace(type=event_type, delta=delta)
    return SimpleNamespace(type="raw_response_event", data=data)


async def _collect_sse_events(gen) -> list[tuple[str, str]]:
    events = []
    current_event = None
    async for chunk in gen:
        for line in chunk.splitlines():
            if line.startswith("event: "):
                current_event = line[len("event: ") :]
            elif line.startswith("data: ") and current_event:
                events.append((current_event, line[len("data: ") :]))
                current_event = None
    return events


@pytest.mark.asyncio
async def test_chat_completions_adapter_forwards_only_text_deltas():
    events = [
        _chat_completions_raw("response.created"),
        _chat_completions_raw("response.output_item.added"),
        _chat_completions_raw("response.content_part.added"),
        _chat_completions_raw("response.output_text.delta", "Hello"),
        _chat_completions_raw("response.reasoning_summary_text.delta", "thinking..."),
        _chat_completions_raw("response.function_call_arguments.delta", '{"city":"Paris"}'),
        _chat_completions_raw("response.refusal.delta", "no"),
        _chat_completions_raw("response.output_text.delta", " from chat"),
        SimpleNamespace(type="run_item_stream_event", data=None),
        _chat_completions_raw("response.completed"),
    ]
    fake_result = _FakeStreamResult(events)

    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        collected = await _collect(stream_agent_response("Hi", []))

    assert collected == [
        ("delta", {"text": "Hello"}),
        ("delta", {"text": " from chat"}),
        ("done", {"full_response": "Hello from chat"}),
    ]
    assert collected[-1][0] == "done"
    assert sum(1 for item in collected if item[0] in {"done", "error"}) == 1
    assert fake_result.cancelled is False


@pytest.mark.asyncio
async def test_chat_completions_adapter_error_becomes_single_workflow_failed(
    db_session, sample_session_id, sample_user_id
):
    events = [
        _chat_completions_raw("response.output_text.delta", "Hello"),
        _chat_completions_raw("response.function_call_arguments.delta", '{"x":1}'),
        _chat_completions_raw("error", "provider-secret-must-not-leak"),
        _chat_completions_raw("response.output_text.delta", " world"),
    ]
    fake_result = _FakeStreamResult(events)

    user_message = await prepare_chat_turn(
        db_session, sample_session_id, sample_user_id, "Hi"
    )
    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        gen = stream_chat(
            db_session, sample_session_id, "Hi", user_message.id
        )
        sse_events = await _collect_sse_events(gen)

    event_names = [name for name, _ in sse_events]
    assert event_names[0] == "agent.message.delta"
    assert event_names[-1] == "agent.workflow.failed"
    assert event_names.count("agent.workflow.failed") == 1
    assert "agent.message.done" not in event_names
    assert json.loads(sse_events[-1][1])["error"] == CLIENT_ERROR_MESSAGE
    assert "provider-secret-must-not-leak" not in "".join(data for _, data in sse_events)


@pytest.mark.asyncio
async def test_chat_completions_stream_exception_becomes_single_workflow_failed(
    db_session, sample_session_id, sample_user_id
):
    class _BoomStreamResult(_FakeStreamResult):
        async def stream_events(self):
            yield _chat_completions_raw("response.output_text.delta", "Hello")
            raise RuntimeError("chat completions exploded with sk-internal")

    fake_result = _BoomStreamResult([])
    user_message = await prepare_chat_turn(
        db_session, sample_session_id, sample_user_id, "Hi"
    )
    with patch("app.services.agent.build_agent", return_value=object()), patch(
        "app.services.agent.Runner.run_streamed", return_value=fake_result
    ):
        gen = stream_chat(
            db_session, sample_session_id, "Hi", user_message.id
        )
        sse_events = await _collect_sse_events(gen)

    event_names = [name for name, _ in sse_events]
    assert event_names == [
        "agent.message.delta",
        "agent.workflow.failed",
    ]
    assert event_names.count("agent.workflow.failed") == 1
    assert "sk-internal" not in "".join(data for _, data in sse_events)

