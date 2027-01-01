import asyncio
import logging
import os
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

from agents import (
    Agent,
    OpenAIChatCompletionsModel,
    Runner,
    set_default_openai_api,
    set_default_openai_client,
    set_default_openai_key,
    set_tracing_disabled,
)
from openai import AsyncOpenAI

from app.config import (
    OFFICIAL_OPENAI_BASE_URL,
    PROVIDER_DEFAULTS,
    is_local_openai_base_url,
    is_official_openai_base_url,
    normalize_openai_base_url,
    settings,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a helpful, concise, and friendly AI assistant.
You answer questions clearly and accurately.
If you don't know something, you say so honestly.
Keep responses focused and avoid unnecessary verbosity."""

CLIENT_ERROR_MESSAGE = "The assistant could not complete this response."
LOCAL_DUMMY_API_KEY = "local-dummy-key"

_OUTPUT_TEXT_DELTA = "response.output_text.delta"
_TERMINAL_ERROR_EVENTS = {"response.failed", "response.incomplete", "error"}

_openai_client: AsyncOpenAI | None = None
_agent: Agent | None = None


def _env_or_setting(name: str, setting_value: str) -> str:
    env_value = os.getenv(name)
    if env_value is not None and env_value.strip():
        return env_value.strip()
    return (setting_value or "").strip()


def resolve_llm_provider() -> str:
    provider = _env_or_setting("LLM_PROVIDER", settings.LLM_PROVIDER).lower()
    return provider or "openai"


def resolve_openai_base_url() -> str:
    """Prefer a non-empty OPENAI_BASE_URL override, then the provider default."""
    override = normalize_openai_base_url(
        _env_or_setting("OPENAI_BASE_URL", settings.OPENAI_BASE_URL)
    )
    if override:
        return override
    provider = resolve_llm_provider()
    if provider in {"openai", "custom"}:
        return ""
    return PROVIDER_DEFAULTS.get(provider, {}).get("base_url", "")


def resolve_openai_api_mode() -> str:
    mode = _env_or_setting("OPENAI_API_MODE", settings.OPENAI_API_MODE)
    if mode:
        if mode not in {"responses", "chat_completions"}:
            raise RuntimeError(
                'OPENAI_API_MODE must be "responses" or "chat_completions"'
            )
        return mode
    provider = resolve_llm_provider()
    base_url = resolve_openai_base_url()
    if provider == "openai":
        return "chat_completions" if base_url else "responses"
    if provider == "custom":
        return "chat_completions" if base_url else "responses"
    return PROVIDER_DEFAULTS.get(provider, {}).get("api_mode") or "chat_completions"


def resolve_tracing_disabled() -> bool:
    env_value = os.getenv("OPENAI_TRACING_DISABLED")
    if env_value is not None and env_value.strip():
        explicit = env_value.strip().lower() in {"1", "true", "yes", "on"}
    else:
        explicit = bool(settings.OPENAI_TRACING_DISABLED)
    if explicit:
        return True
    if resolve_llm_provider() != "openai":
        return True
    return not is_official_openai_base_url(resolve_openai_base_url())


def resolve_llm_model() -> str:
    llm_model = _env_or_setting("LLM_MODEL", settings.LLM_MODEL)
    if llm_model:
        return llm_model
    provider = resolve_llm_provider()
    openai_model = _env_or_setting("OPENAI_MODEL", settings.OPENAI_MODEL)
    if provider in {"openai", "custom"}:
        return openai_model or "gpt-6-luna"
    default_model = PROVIDER_DEFAULTS.get(provider, {}).get("model", "")
    if default_model:
        return default_model
    return openai_model or "gpt-6-luna"


def resolve_provider_api_key_var() -> str:
    provider = resolve_llm_provider()
    return PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["openai"])["key_var"]


def resolve_openai_api_key() -> str:
    """Prefer the process environment over values loaded from .env.

    Local OpenAI-compatible servers such as Ollama can run without a real key.
    """
    key_var = resolve_provider_api_key_var()
    setting_value = str(getattr(settings, key_var, "") or "")
    api_key = (os.getenv(key_var) or setting_value or "").strip()
    if api_key:
        return api_key
    if resolve_llm_provider() in {"openai", "custom"} and is_local_openai_base_url(
        resolve_openai_base_url()
    ):
        return LOCAL_DUMMY_API_KEY
    return ""


def configure_openai_agents() -> Agent:
    """Configure the Agents SDK once and reuse the same client/agent."""
    global _openai_client, _agent

    if _agent is not None and _openai_client is not None:
        return _agent

    api_key = resolve_openai_api_key()
    if not api_key:
        raise RuntimeError(f"{resolve_provider_api_key_var()} is missing.")

    if resolve_llm_provider() == "custom" and not resolve_openai_base_url():
        raise RuntimeError("OPENAI_BASE_URL is missing.")

    base_url = resolve_openai_base_url()
    api_mode = resolve_openai_api_mode()
    tracing_disabled = resolve_tracing_disabled()

    set_tracing_disabled(tracing_disabled)
    set_default_openai_key(api_key, use_for_tracing=not tracing_disabled)

    # Always pass base_url explicitly. The OpenAI SDK treats OPENAI_BASE_URL=""
    # as a real value and would otherwise replace the official default with "".
    _openai_client = AsyncOpenAI(
        api_key=api_key,
        base_url=base_url or OFFICIAL_OPENAI_BASE_URL,
    )
    set_default_openai_client(_openai_client, use_for_tracing=not tracing_disabled)
    set_default_openai_api(api_mode)  # type: ignore[arg-type]

    if api_mode == "chat_completions":
        model: Any = OpenAIChatCompletionsModel(
            model=resolve_llm_model(),
            openai_client=_openai_client,
        )
    else:
        model = resolve_llm_model()

    _agent = Agent(
        name=settings.AGENT_NAME,
        model=model,
        instructions=SYSTEM_PROMPT,
    )
    return _agent


def build_agent() -> Agent:
    return configure_openai_agents()


def _raise_if_cancelled() -> None:
    """Re-raise if this task was cancelled."""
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


async def stop_streamed_run(result: Any, event_stream: AsyncIterator[Any] | None) -> None:
    """Cancel an in-flight streamed run and close its public event iterator.

    openai-agents 0.30.0 exposes RunResultStreaming.cancel() for this. After
    cancel(), the SDK asks callers to finish consuming or close stream_events().
    """
    if result is not None and not getattr(result, "is_complete", False):
        cancel = getattr(result, "cancel", None)
        if callable(cancel):
            cancel()

    await _aclose_async_iterator(event_stream)


def _event_type(data: Any) -> str | None:
    event_type = getattr(data, "type", None)
    return event_type if isinstance(event_type, str) else None


def _text_delta(data: Any) -> str | None:
    """Forward assistant text only.

    openai-agents 0.30.0 converts Chat Completions chunks into Responses-style
    events, so both API modes emit `response.output_text.delta` for text.
    Reasoning, refusal, and tool-call deltas use other event types and are ignored.
    """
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
                logger.error("Provider stream failed with event type %s", event_type)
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
