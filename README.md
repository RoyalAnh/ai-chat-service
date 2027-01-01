# AI Chat Service

[![CI](https://github.com/RoyalAnh/ai-chat-service/actions/workflows/ci.yml/badge.svg)](https://github.com/RoyalAnh/ai-chat-service/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)

![Streaming chat demo: curl receives SSE deltas and ends with agent.message.done](docs/demo.gif)

Adding multi-turn AI chat to an application means storing conversations, sending the right context to a model, and streaming replies without mixing users' data. AI Chat Service handles this as a backend API built with FastAPI, the OpenAI Agents SDK, and PostgreSQL. It keeps each user's sessions separate and lets you switch LLM providers through configuration.

## Quick start

Requires Docker with Docker Compose.

1. Clone the repository and create the environment file:

```bash
git clone https://github.com/RoyalAnh/ai-chat-service.git
cd ai-chat-service
cp .env.example .env   # PowerShell: Copy-Item .env.example .env
```

2. Edit `.env` and set `LLM_PROVIDER` (for example `openai`), the matching API key (for example `OPENAI_API_KEY`), and `JWT_SECRET`. Generate the JWT secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"` or `openssl rand -hex 32`.
3. Start the service, then open a second terminal to create a development token and send a message:

```bash
docker compose up --build
```

```bash
TOKEN=$(docker compose exec -T app python scripts/create_dev_jwt.py --sub user-123)
curl -N -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"session_id":"a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11","message":"What is an LLM?"}'
```

Compose runs database migrations automatically. Interactive API docs: [http://localhost:8000/docs](http://localhost:8000/docs).

**Local run (Python 3.12+):** activate a virtual environment, then run `pip install -r requirements.txt`, `docker compose up -d db`, `alembic upgrade head`, and `uvicorn app.main:app --host 127.0.0.1 --port 8000`. Keep the default `DATABASE_URL` in `.env`, and create tokens with `python scripts/create_dev_jwt.py --sub user-123`.

## API

### Request

`POST /api/v1/chat/stream` with header `Authorization: Bearer <JWT>`.

```json
{"session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11", "message": "What is an LLM?"}
```

- `session_id` (UUID): a new ID creates a session; reuse it to continue the conversation.
- `message` (string): 1–8000 characters, not blank.
- `user_id` (optional string): must match the token's user if sent.

The service verifies HS256 JWTs with `sub` and `exp` claims; the `sub` claim identifies the user. There is no login endpoint, so tokens must be issued by your own authentication system (or by the development script above).

### Response

The response is a Server-Sent Events (SSE) stream:

```text
event: agent.message.delta
data: {"text": "An LLM is a large language model."}

event: agent.message.done
data: {"session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"}
```

| Event | Meaning |
|---|---|
| `agent.message.delta` | Next chunk of text: `{"text": "..."}` |
| `heartbeat` | Keep-alive every 15 seconds: `{"status": "alive"}` |
| `agent.message.done` | Reply saved; the stream ends with `{"session_id": "..."}` |
| `agent.workflow.failed` | Failure; partial replies are not saved. The client receives a generic error. |

- `GET /api/v1/sessions/{session_id}/history` — returns the full stored conversation in order.
- `DELETE /api/v1/sessions/{session_id}` — deletes the session and its messages (`204`).
- `GET /api/v1/health` — public health check.

History and delete also require the bearer token. Another user's session returns `404`; a second request while a session is streaming returns `409`.

## Supported providers

Works with OpenAI, Google Gemini, Anthropic Claude, OpenRouter, DeepSeek, and any OpenAI-compatible API.

| `LLM_PROVIDER` | Key variable | Example model |
|---|---|---|
| `openai` | `OPENAI_API_KEY` | `gpt-6-luna` |
| `gemini` | `GEMINI_API_KEY` | `gemini-2.5-flash-lite` |
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` |
| `openrouter` | `OPENROUTER_API_KEY` | `liquid/lfm-3-1.7b:free` |
| `deepseek` | `DEEPSEEK_API_KEY` | Set `LLM_MODEL` to a model ID from DeepSeek |
| `custom` | `OPENAI_API_KEY` | `llama3.2` (set `OPENAI_BASE_URL`, e.g. `http://host.docker.internal:11434/v1` for Ollama in Docker) |

## Configuration

| Variable | Default | Description |
|---|---|---|
| `JWT_SECRET` | none (required) | HS256 secret, at least 32 characters; the app will not start without it |
| `LLM_PROVIDER` | `openai` | Provider from the table above |
| `LLM_MODEL` | provider default | Overrides the provider's default model |
| `OPENAI_BASE_URL` | empty | Overrides the provider endpoint; required for `custom` |
| `DATABASE_URL` | local PostgreSQL | Local runs only; Compose overrides it to use its own database |
| `CONTEXT_MAX_MESSAGES` / `CONTEXT_MAX_CHARS` | `20` / `16000` | Limits on recent history sent to the model |

See [.env.example](.env.example) for all variables. If the selected provider's API key is missing, the service still starts, but chat requests end with `agent.workflow.failed` and the configuration error is written to the server log. Local Ollama servers can run without a key.

## Architecture

```mermaid
flowchart LR
    Client -->|HTTP request| API[FastAPI]
    API -->|SSE| Client
    API <-->|prompt / streamed tokens| Agent[OpenAI Agents SDK]
    API <-->|sessions and messages| DB[(PostgreSQL)]
```

## Tests

Run `python -m pytest -q` (uses mocked LLM responses and SQLite).

## Agensi skill

`agensi-skill/` is an agent skill that sets up, runs, and integrates this backend from a coding agent. See [agensi-skill/README.md](agensi-skill/README.md).

<!-- Agensi listing: add the public listing URL here after the skill is published. -->

## License

[MIT](LICENSE) © 2026-2027 Phạm Quang Anh
