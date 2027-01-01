import asyncio
import logging
import os
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

from agents import Agent, Runner, set_default_openai_client, set_default_openai_key
from openai import AsyncOpenAI

from app.config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a helpful, concise, and friendly AI assistant.
You answer questions clearly and accurately.
If you don't know something, you say so honestly.
Keep responses focused and avoid unnecessary verbosity."""

CLIENT_ERROR_MESSAGE = "The assistant could not complete this response."

_OUTPUT_TEXT_DELTA = "response.output_text.delta"
_TERMINAL_ERROR_EVENTS = {"response.failed", "response.incomplete", "error"}
_SDK_TASK_ATTRS = (
    "_run_impl_task",
    "_input_guardrails_task",
    "_output_guardrails_task",
)

_openai_client: AsyncOpenAI | None = None
_agent: Agent | None = None


def resolve_openai_api_key() -> str:
    """Prefer the process environment over values loaded from .env."""
    return (os.getenv("OPENAI_API_KEY") or settings.OPENAI_API_KEY or "").strip()


def configure_openai_agents() -> Agent:
    """Configure the Agents SDK once and reuse the same client/agent."""
    global _openai_client, _agent

    if _agent is not None and _openai_client is not None:
        return _agent

    api_key = resolve_openai_api_key()
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is missing. Set OPENAI_API_KEY in the process environment or in .env."
        )

    set_default_openai_key(api_key)
    _openai_client = AsyncOpenAI(api_key=api_key)
    set_default_openai_client(_openai_client)
    _agent = Agent(
        name=settings.AGENT_NAME,
        model=settings.OPENAI_MODEL,
        instructions=SYSTEM_PROMPT,
    )
    return _agent


def build_agent() -> Agent:
    return configure_openai_agents()


def _raise_if_cancelled() -> None:
    """Re-raise if this task was cancelled.

    openai-agents 0.0.11 swallows CancelledError inside stream_events(), so the
    caller must restore cancellation instead of treating the stream as complete.
    """
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


async def _aclose_async_iterator(iterator: AsyncIterator[Any] | None) -> None:
    if iterator is None:
        return
    aclose = getattr(iterator, "aclose", None)
    if not callable(aclose):
        return
    try:
        await aclose()
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Failed to close agent event iterator")


async def _stop_sdk_tasks(result: Any) -> None:
    tasks: list[asyncio.Task[Any]] = []
    for attr in _SDK_TASK_ATTRS:
        task = getattr(result, attr, None)
        if not isinstance(task, asyncio.Task):
            continue
        if not task.done():
            task.cancel()
        tasks.append(task)

    if not tasks:
        return

    await asyncio.gather(*tasks, return_exceptions=True)
    _raise_if_cancelled()


async def stop_streamed_run(result: Any, event_stream: AsyncIterator[Any] | None) -> None:
    """Close the SDK event iterator and stop background run tasks.

    openai-agents 0.0.11 has no public cancel() API. Closing stream_events() does
    not reliably run _cleanup_tasks(), so this helper uses cancel() when present
    and otherwise falls back to the private cleanup used by that version.
    """
    await _aclose_async_iterator(event_stream)

    if result is None:
        return

    cancel = getattr(result, "cancel", None)
    if callable(cancel):
        maybe_awaitable = cancel()
        if asyncio.iscoroutine(maybe_awaitable) or asyncio.isfuture(maybe_awaitable):
            await maybe_awaitable
    else:
        cleanup = getattr(result, "_cleanup_tasks", None)
        if callable(cleanup):
            cleanup()

    await _stop_sdk_tasks(result)


def _event_type(data: Any) -> str | None:
    event_type = getattr(data, "type", None)
    return event_type if isinstance(event_type, str) else None


def _text_delta(data: Any) -> str | None:
    if _event_type(data) != _OUTPUT_TEXT_DELTA:
        return None
    delta = getattr(data, "delta", None)
    if isinstance(delta, str) and delta:
        return delta
    return None


async def stream_agent_response(
    message: str,
    history: list[dict[str, str]],
) -> AsyncGenerator[tuple[str, dict[str, Any]], None]:
    result = None
    event_stream: AsyncIterator[Any] | None = None
    full_response = ""

    try:
        agent = build_agent()
        messages = history + [{"role": "user", "content": message}]
        result = Runner.run_streamed(agent, input=messages)
        event_stream = result.stream_events()

        async for event in event_stream:
            _raise_if_cancelled()
            if getattr(event, "type", None) != "raw_response_event":
                continue

            data = getattr(event, "data", None)
            event_type = _event_type(data)
            if event_type in _TERMINAL_ERROR_EVENTS:
                logger.error("Responses API stream failed with event type %s", event_type)
                yield "error", {"error": CLIENT_ERROR_MESSAGE}
                return

            delta = _text_delta(data)
            if delta is None:
                continue

            full_response += delta
            yield "delta", {"text": delta}

        _raise_if_cancelled()

        if not full_response:
            logger.error("Agent stream ended without a valid text response")
            yield "error", {"error": CLIENT_ERROR_MESSAGE}
            return

        yield "done", {"full_response": full_response}

    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Agent streaming failed")
        yield "error", {"error": CLIENT_ERROR_MESSAGE}
    finally:
        await stop_streamed_run(result, event_stream)
