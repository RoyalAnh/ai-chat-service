# AI Chat Service

A streaming AI chat service built with FastAPI, OpenAI Agents SDK, and PostgreSQL.

Verified end-to-end with OpenAI gpt-6-luna on 2027-01-01.

Clients send a UUID `session_id` and a message. The service creates the session if it does not exist, stores the user message, sends recent history to the agent, streams the reply over Server-Sent Events (SSE), then stores the assistant reply.

## How a chat turn works

1. The client calls `POST /api/v1/chat/stream` with `Authorization: Bearer <JWT>`, a UUID `session_id`, and a `message`.
2. The API verifies the JWT (`HS256`) and uses the `sub` claim as the user id.
3. If `session_id` is new, the service creates a session owned by that user. If the session already exists and belongs to another user, the API returns `404`.
4. The user message is saved, then the service loads recent prior messages for that session and sends them to the agent together with the new message.
5. The agent reply is streamed to the client as SSE events.
6. On success, the full assistant reply is saved, then the stream ends with `agent.message.done`. On failure, the stream ends with `agent.workflow.failed` and the partial assistant reply is not saved. The user message remains stored.

Only one chat turn can run at a time for a given `session_id`. A second overlapping request for the same session returns `409`.

## Architecture

```mermaid
flowchart LR
    Client -->|HTTP request| API[FastAPI]
    API -->|SSE| Client
    API <-->|prompt / streamed tokens| Agent[OpenAI Agents SDK]
    API <-->|sessions and messages| DB[(PostgreSQL)]
```

## Requirements

- Docker and Docker Compose (for the full stack, or for PostgreSQL when running the app locally)
- Python 3.12 or newer for a local app process and tests (the Docker image uses Python 3.13)
- An API key for the selected provider (`LLM_PROVIDER`)
- A `JWT_SECRET` of at least 32 characters

## Environment variables

Settings are loaded from the process environment and from a local `.env` file. Copy `.env.example` to `.env` and replace the placeholders. Do not commit `.env`.

| Variable | Default in `app/config.py` | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://chatuser:chatpass@localhost:5432/chatdb` | Async SQLAlchemy URL |
| `LLM_PROVIDER` | `openai` | Provider selector: `openai`, `gemini`, `anthropic`, `openrouter`, `deepseek`, or `custom`. |
| `LLM_MODEL` | empty string | Model name passed to the agent. When empty, `OPENAI_MODEL` is used for `openai` and `custom`; other providers use their built-in default model. |
| `OPENAI_API_KEY` | empty string | API key for `openai` and `custom`. May be empty for `custom` when `OPENAI_BASE_URL` points at `localhost`, `127.0.0.1`, or `host.docker.internal` (for example Ollama); the app then uses a dummy key. |
| `GEMINI_API_KEY` | empty string | API key used when `LLM_PROVIDER=gemini`. |
| `ANTHROPIC_API_KEY` | empty string | API key used when `LLM_PROVIDER=anthropic`. |
| `OPENROUTER_API_KEY` | empty string | API key used when `LLM_PROVIDER=openrouter`. |
| `DEEPSEEK_API_KEY` | empty string | API key used when `LLM_PROVIDER=deepseek`. |
| `OPENAI_MODEL` | `gpt-6-luna` | Backward-compatible model name used when `LLM_MODEL` is empty. |
| `OPENAI_BASE_URL` | empty string | Optional override of the selected provider base URL. Required when `LLM_PROVIDER=custom`. |
| `OPENAI_API_MODE` | empty, then resolved at startup | Optional override: `responses` or `chat_completions`. Any other value is rejected at startup. |
| `OPENAI_TRACING_DISABLED` | `false` | Disable Agents SDK tracing. Tracing is also disabled automatically when `LLM_PROVIDER` is not `openai`, or when `OPENAI_BASE_URL` points at a host other than OpenAI. |
| `AGENT_NAME` | `Assistant` | Agent display name |
| `HEARTBEAT_INTERVAL` | `15` | Seconds between SSE `heartbeat` events |
| `CONTEXT_MAX_MESSAGES` | `20` | Maximum prior messages sent to the agent |
| `CONTEXT_MAX_CHARS` | `16000` | Maximum combined character length of those prior messages |
| `JWT_SECRET` | empty, then rejected at startup | HS256 secret; must be at least 32 characters after trimming |

The process environment overrides values from `.env`. Extra keys in `.env` are ignored. The app does not start if `JWT_SECRET` is missing or shorter than 32 characters, if `LLM_PROVIDER` is not one of the allowed values, if `OPENAI_API_MODE` is set to a value other than `responses` or `chat_completions`, or if the selected provider key is missing. Configuration errors name the field and do not include secret values.

## Supported providers

Works with OpenAI, Google Gemini, Anthropic Claude, OpenRouter, DeepSeek, and any OpenAI-compatible API (e.g. Ollama, Groq, Together).

Each provider uses its own API key and an OpenAI-compatible HTTP endpoint. Switch providers by changing only `LLM_PROVIDER` (and keeping that provider's key in `.env`). Set `LLM_MODEL` when you want a model other than the provider default.

| `LLM_PROVIDER` | Key variable | Default base URL | Default API mode | Example model |
|---|---|---|---|---|
| `openai` | `OPENAI_API_KEY` | `https://api.openai.com/v1` | `responses` | `gpt-6-luna` |
| `gemini` | `GEMINI_API_KEY` | `https://generativelanguage.googleapis.com/v1beta/openai/` | `chat_completions` | `gemini-2.5-flash-lite` |
| `anthropic` | `ANTHROPIC_API_KEY` | `https://api.anthropic.com/v1/` | `chat_completions` | `claude-haiku-5-5` |
| `openrouter` | `OPENROUTER_API_KEY` | `https://openrouter.ai/api/v1` | `chat_completions` | `liquid/lfm-3-1.7b:free` |
| `deepseek` | `DEEPSEEK_API_KEY` | `https://api.deepseek.com` | `chat_completions` | a model id returned by DeepSeek `GET /models` |
| `custom` | `OPENAI_API_KEY` | set `OPENAI_BASE_URL` | `chat_completions` when `OPENAI_BASE_URL` is set | `llama3.2` (Ollama) |

If `OPENAI_BASE_URL` or `OPENAI_API_MODE` is set, that value overrides the provider default. `custom` is the path for Ollama, Groq, Together, and other OpenAI-compatible servers:

```text
LLM_PROVIDER=custom
OPENAI_BASE_URL=https://api.groq.com/openai/v1
OPENAI_API_KEY=your-groq-key
LLM_MODEL=llama-3.1-8b-instant
```

From Docker Compose, reach Ollama on the host with `OPENAI_BASE_URL=http://host.docker.internal:11434/v1`. `OPENAI_API_KEY` may be empty for those local hosts.

When the stack is started with Docker Compose, `docker-compose.yml` sets container environment variables as follows:

| Variable | Compose behavior |
|---|---|
| `DATABASE_URL` | Always overridden to `postgresql+asyncpg://chatuser:chatpass@db:5432/chatdb`. A `localhost` URL in `.env` is ignored inside the Compose app container. |
| `LLM_PROVIDER` | `${LLM_PROVIDER:-openai}` |
| `LLM_MODEL` | `${LLM_MODEL:-}` |
| `OPENAI_API_KEY` | `${OPENAI_API_KEY:-}`. Official OpenAI still needs a real key. Local providers such as Ollama can leave it empty. |
| `GEMINI_API_KEY` | `${GEMINI_API_KEY:-}` |
| `ANTHROPIC_API_KEY` | `${ANTHROPIC_API_KEY:-}` |
| `OPENROUTER_API_KEY` | `${OPENROUTER_API_KEY:-}` |
| `DEEPSEEK_API_KEY` | `${DEEPSEEK_API_KEY:-}` |
| `JWT_SECRET` | Required from the host environment or `.env` (`${JWT_SECRET:?...}`). |
| `OPENAI_MODEL` | `${OPENAI_MODEL:-gpt-6-luna}` |
| `OPENAI_BASE_URL` | `${OPENAI_BASE_URL:-}` |
| `OPENAI_API_MODE` | `${OPENAI_API_MODE:-}` |
| `OPENAI_TRACING_DISABLED` | `${OPENAI_TRACING_DISABLED:-false}` |
| `AGENT_NAME` | `${AGENT_NAME:-Assistant}` |
| `HEARTBEAT_INTERVAL` | `${HEARTBEAT_INTERVAL:-15}` |
| `CONTEXT_MAX_MESSAGES` | `${CONTEXT_MAX_MESSAGES:-20}` |
| `CONTEXT_MAX_CHARS` | `${CONTEXT_MAX_CHARS:-16000}` |

Compose also interpolates the whole file, so `JWT_SECRET` must be set even when you start only the `db` service.

PostgreSQL in Compose uses `POSTGRES_USER=chatuser`, `POSTGRES_PASSWORD=chatpass`, and `POSTGRES_DB=chatdb`. Those values match the default `DATABASE_URL`. They are local development defaults, not production secrets.

## Setup and run

Clone the repository:

```bash
git clone https://github.com/RoyalAnh/ai-chat-service.git
cd ai-chat-service
```

Copy the example env file.

Unix:

```bash
cp .env.example .env
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Edit `.env`:

- Set `LLM_PROVIDER` to `openai`, `gemini`, `anthropic`, `openrouter`, `deepseek`, or `custom`.
- Set the matching API key for that provider. For Ollama on localhost you may leave `OPENAI_API_KEY` empty.
- Optionally set `LLM_MODEL`. When it is empty, `OPENAI_MODEL` is used for `openai` and `custom`.
- Leave `OPENAI_BASE_URL` empty unless you need to override the provider default, or you are using `custom`.
- Replace `JWT_SECRET=change-me` with a random string of at least 32 characters, for example:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

On Windows, use `py -3.12` if `python` is not on `PATH`.

### Docker Compose

This starts PostgreSQL, runs `alembic upgrade head`, and serves the app:

```bash
docker compose up --build
```

The service is available at [http://localhost:8000](http://localhost:8000). Interactive Swagger UI is at [http://localhost:8000/docs](http://localhost:8000/docs). Use **Authorize** and paste a Bearer token.

Stop the stack:

```bash
docker compose down
```

`docker compose down` keeps the `postgres_data` volume. Add `-v` only if you also want to delete the database volume.

### Local app with PostgreSQL in Docker

Use this path to run the FastAPI process on the host. The app still needs PostgreSQL; SQLite is used only by the test suite.

1. Create and activate a virtual environment.

Unix:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Install dependencies from `requirements.txt` (this file already includes test packages such as `aiosqlite`):

```bash
pip install -r requirements.txt
```

3. Keep `DATABASE_URL` in `.env` pointed at localhost:

```text
DATABASE_URL=postgresql+asyncpg://chatuser:chatpass@localhost:5432/chatdb
```

4. Start only PostgreSQL:

```bash
docker compose up -d db
```

5. Apply migrations and start the app:

```bash
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Alembic reads `DATABASE_URL` from application settings, so `.env` (or the process environment) must be available when you run `alembic upgrade head`.

There is no login or registration endpoint. This service only verifies JWTs signed with HS256.

### Create a development token

```bash
python scripts/create_dev_jwt.py --sub user-123
```

Use the printed token as `Authorization: Bearer <token>`. The script reads `JWT_SECRET` from the environment or `.env` and is for local development only. The default lifetime is 60 minutes (`--expires-minutes`).

## API endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/v1/chat/stream` | Bearer JWT | Stream a chat response via SSE |
| `GET` | `/api/v1/sessions/{session_id}/history` | Bearer JWT | Get stored session history |
| `DELETE` | `/api/v1/sessions/{session_id}` | Bearer JWT | Delete a session and its messages |
| `GET` | `/api/v1/health` | Public | Health check |

The authenticated user id comes from the JWT `sub` claim. `user_id` in the JSON body or query string is optional. If it is sent and does not match `sub`, the API returns `403`.

`GET /api/v1/health` returns `{"status": "ok"}`.

### Input and context limits

| Field or setting | Limit |
|---|---|
| `session_id` | UUID |
| `message` | Required, 1–8000 characters, must not be blank after trimming |
| Optional `user_id` | 1–255 characters, must not be blank after trimming |
| JWT `sub` | Non-empty string of at most 255 characters after trimming |
| Agent context | Up to `CONTEXT_MAX_MESSAGES` prior messages (default 20), excluding the current user message |
| Agent context size | Those prior messages are then trimmed to a contiguous newest suffix within `CONTEXT_MAX_CHARS` (default 16000). If the newest prior message alone exceeds the character limit, the agent receives an empty history. |

`GET /api/v1/sessions/{session_id}/history` returns the full stored history for the session, ordered by message sequence. Context trimming applies only to the messages sent to the agent.

### SSE events

Successful `POST /api/v1/chat/stream` responses use `Content-Type: text/event-stream`. Each event has this form:

```text
event: <name>
data: <json>

```

| Event | Payload | Meaning |
|---|---|---|
| `agent.message.delta` | `{"text": "Hello"}` | Next chunk of assistant text. Empty chunks are omitted. |
| `heartbeat` | `{"status": "alive"}` | Keep-alive sent every `HEARTBEAT_INTERVAL` seconds while the turn is running. A short reply may finish before the first heartbeat. |
| `agent.message.done` | `{"session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"}` | Terminal success event. Emitted only after the assistant reply has been committed. |
| `agent.workflow.failed` | `{"error": "The assistant could not complete this response."}` | Terminal failure event. The payload is a generic client message and does not include provider or database details. |

Terminal-event rules:

- After the stream has started, agent or persistence failures are reported as SSE events. The HTTP status stays `200`.
- If the server finishes the turn, the stream ends with exactly one terminal event: `agent.message.done` or `agent.workflow.failed`.
- `agent.message.done` is the last event of a successful turn. The assistant reply is already stored when this event is sent.
- `agent.workflow.failed` is the last event of a failed turn. `agent.message.done` is not sent after it. Delta events may already have been sent; the partial assistant reply is not stored.
- Heartbeats can appear between other events. They are never a terminal event.
- If the client disconnects before the turn finishes, the server cancels the stream. The user message remains stored, and a later request for the same session can proceed.

Example success stream:

```text
event: agent.message.delta
data: {"text": "An LLM"}

event: agent.message.delta
data: {"text": " is a large language model."}

event: agent.message.done
data: {"session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"}
```

Example failure stream:

```text
event: agent.workflow.failed
data: {"error": "The assistant could not complete this response."}
```

### HTTP status codes

| Status | When |
|---|---|
| `200` | Chat stream started, history returned, or health check succeeded |
| `204` | Session deleted |
| `401` | Missing, invalid, or expired Bearer token. Response includes `WWW-Authenticate: Bearer`. Details include `Not authenticated`, `Invalid token`, and `Token has expired`. |
| `403` | Optional `user_id` does not match the JWT `sub` claim |
| `404` | Session does not exist, or it belongs to another user. Detail: `Session not found`. |
| `409` | A chat turn is already in progress for this `session_id`. Detail: `A chat turn is already in progress for this session`. |
| `422` | Request validation failed, including a non-UUID `session_id`, a blank or oversized `message`, or an invalid optional `user_id` |

### Example: stream a chat message

```bash
TOKEN=$(python scripts/create_dev_jwt.py --sub user-123)

curl -N -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
    "message": "What is LLM?"
  }'
```

The first request with a new UUID creates the session.

### Example: continue the same conversation

Send another message with the same `session_id` after the previous stream has finished:

```bash
curl -N -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
    "message": "Give a short example."
  }'
```

The agent receives recent prior messages from that session, then the new user message.

### Example: get history

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8000/api/v1/sessions/a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11/history"
```

Example response:

```json
{
  "session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
  "messages": [
    {
      "role": "user",
      "content": "What is LLM?",
      "created_at": "2027-01-01T03:00:00.000000Z"
    },
    {
      "role": "assistant",
      "content": "An LLM is a large language model.",
      "created_at": "2027-01-01T03:00:02.000000Z"
    }
  ]
}
```

### Example: delete a session

```bash
curl -X DELETE -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8000/api/v1/sessions/a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"
```

A successful delete returns `204` with an empty body. A later history request for the same id returns `404`.

### Example: health check

```bash
curl http://localhost:8000/api/v1/health
```

## Running tests

Tests mock the OpenAI agent and use a SQLite file at `./test.db`. They do not need PostgreSQL or a real OpenAI API key. `tests/conftest.py` sets a test `JWT_SECRET`.

From an activated virtual environment with `requirements.txt` installed:

```bash
python -m pytest -q
```

Run a subset:

```bash
python -m pytest -q tests/unit/
python -m pytest -q tests/integration/
```

## Design choices and trade-offs

### Layered architecture

The code is split into router, service, and repository layers. Routers handle HTTP, authentication, and request validation. Services coordinate the agent, SSE streaming, and chat-turn persistence. Repositories issue SQLAlchemy queries.

The service layer also commits: it saves the user message before streaming and saves the assistant reply before emitting `agent.message.done`. The delete endpoint commits after the repository removes the session. Request-scoped database sessions are committed or rolled back when the request finishes.

### Streaming with concurrent heartbeat

The streaming endpoint uses an `asyncio.Queue` to merge the agent stream with a periodic heartbeat, so a slow first token is less likely to look like a stalled connection.

### JWT authentication and user isolation

Chat, history, and delete require a Bearer JWT signed with HS256 using `JWT_SECRET`. The service requires the `sub` and `exp` claims and uses `sub` as the user id.

Session create, history, and delete check ownership against that user id. A session belonging to another user is reported as `404`. After a chat session has been loaded or created for the authenticated user, the context query loads prior messages by `session_id` and excludes the current user message. Clients may still send `user_id` for compatibility, but a mismatch with `sub` returns `403`.

### SQLite for tests

Tests use a SQLite file (`./test.db`) through `aiosqlite`, so they run without a separate database server. The test schema is created from SQLAlchemy models. Application runtime and Alembic migrations target PostgreSQL.
