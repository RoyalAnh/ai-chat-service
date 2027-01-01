"""Adapter tests for Responses API stream filtering. No real OpenAI calls."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.agent import CLIENT_ERROR_MESSAGE, stream_agent_response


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
