import os
from collections.abc import AsyncGenerator
from typing import Any

from agents import Agent, Runner, set_default_openai_client, set_default_openai_key
from openai import AsyncOpenAI

from app.config import settings

SYSTEM_PROMPT = """You are a helpful, concise, and friendly AI assistant.
You answer questions clearly and accurately.
If you don't know something, you say so honestly.
Keep responses focused and avoid unnecessary verbosity."""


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


async def stream_agent_response(
    message: str,
    history: list[dict[str, str]],
) -> AsyncGenerator[tuple[str, dict[str, Any]], None]:
    agent = build_agent()
    messages = history + [{"role": "user", "content": message}]

    full_response = ""

    try:
        result = Runner.run_streamed(agent, input=messages)
        async for event in result.stream_events():
            if event.type == "raw_response_event":
                delta = getattr(event.data, "delta", None)
                if delta:
                    full_response += delta
                    yield "delta", {"text": delta}

        yield "done", {"full_response": full_response}

    except Exception as e:
        yield "error", {"error": str(e)}
