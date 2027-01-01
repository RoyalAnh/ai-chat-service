---
name: streaming-chat-backend
description: Sets up and runs a streaming multi-turn AI chat backend (FastAPI, Server-Sent Events, PostgreSQL, JWT auth, multiple LLM providers) from the public ai-chat-service repository, and shows how to call it from an application. Use when the user asks to add a chat backend, scaffold a streaming chat API, build an AI chat service with conversation history, or connect a chat backend to OpenAI, Gemini, Anthropic, OpenRouter, DeepSeek, or a local OpenAI-compatible model.
license: MIT
---

# Streaming chat backend

This skill helps you set up, run, and integrate **ai-chat-service**, an open-source backend for multi-turn AI chat: <https://github.com/RoyalAnh/ai-chat-service> (MIT).

The service stores each user's chat sessions in PostgreSQL, sends recent history to an LLM, streams the reply to the client over Server-Sent Events (SSE), and protects every chat endpoint with a JWT. The provider (OpenAI, Gemini, Anthropic, OpenRouter, DeepSeek, or any OpenAI-compatible API) is chosen in `.env`.

The skill does three things:

1. Sets up the service from the repository and starts it with Docker Compose or locally.
2. Verifies the running service with a health check and one chat request.
3. Shows how the user's application sends messages, reads the SSE stream, and manages session history.

## Prerequisites

- Git.
- Docker with Docker Compose (recommended), or Python 3.12+ and a PostgreSQL server.
- An API key for one LLM provider (see [references/providers.md](references/providers.md)). Local servers such as Ollama need no key.

## Workflow

Run the helper scripts from this skill folder. They never print API keys, the JWT secret, or tokens to the terminal, except the smoke test, which prints only the server's reply text.

### 1. Get the source

```bash
git clone https://github.com/RoyalAnh/ai-chat-service.git
cd ai-chat-service
```

If the user wants the backend inside an existing project, clone it into a subfolder of that project instead.

### 2. Configure and start

Linux/macOS:

```bash
bash /path/to/streaming-chat-backend/scripts/setup.sh --repo . --provider openai
```

Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File C:\path\to\streaming-chat-backend\scripts\setup.ps1 -Repo . -Provider openai
```

The setup script:

- creates `.env` from `.env.example` only if `.env` does not exist (an existing `.env` is never overwritten);
- sets `LLM_PROVIDER` and replaces `JWT_SECRET=change-me` with a random secret of at least 32 characters;
- tells the user which API key variable to fill in, without displaying any value;
- runs `docker compose up --build -d` unless `--no-start` / `-NoStart` is given.

Then ask the user to put their provider key in `.env` (for example `OPENAI_API_KEY`) if it is still a placeholder, and restart with `docker compose up -d` after editing.

Without Docker: create `.env` with `--no-start` / `-NoStart`, start PostgreSQL (`docker compose up -d db` or an existing server), then run `pip install -r requirements.txt`, `alembic upgrade head`, and `uvicorn app.main:app --host 127.0.0.1 --port 8000`.

### 3. Smoke-test

```bash
bash /path/to/streaming-chat-backend/scripts/smoke_test.sh --repo .
```

```powershell
powershell -ExecutionPolicy Bypass -File C:\path\to\streaming-chat-backend\scripts\smoke_test.ps1 -Repo .
```

The smoke test checks `GET /api/v1/health`, creates a development token inside the app container, sends one chat message, and checks that the stream ends with `agent.message.done`. It makes one real model call. Report the result to the user; if it fails, use the troubleshooting section.

### 4. Integrate with the user's application

Read [references/api.md](references/api.md) for endpoints, request fields, SSE events, and status codes. In short:

- The user's backend issues an HS256 JWT signed with `JWT_SECRET`, with `sub` (user id) and `exp` claims.
- Send `POST /api/v1/chat/stream` with `Authorization: Bearer <JWT>` and JSON `{"session_id": "<uuid>", "message": "..."}`.
- Read SSE events: `agent.message.delta` chunks, then exactly one `agent.message.done` or `agent.workflow.failed`.
- Reuse the same `session_id` to continue a conversation.

Keep `JWT_SECRET` and provider keys on the server side only; never ship them to a browser or mobile client.

### 5. Report back

Tell the user:

- where the service runs (`http://localhost:8000`, docs at `/docs`);
- which provider and model are configured (not the key);
- the smoke-test result;
- how their application should call the API.

## Switching providers

Edit `.env`, set `LLM_PROVIDER` to `openai`, `gemini`, `anthropic`, `openrouter`, `deepseek`, or `custom`, set the matching key, optionally set `LLM_MODEL`, then run `docker compose up -d`. For `custom`, also set `OPENAI_BASE_URL`. Details: [references/providers.md](references/providers.md).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Chat stream ends with `agent.workflow.failed` | Often the selected provider's API key is missing or invalid, or the provider rejected the model. Check `docker compose logs app` for the configuration error, fix `.env`, and run `docker compose up -d`. The service starts even when the key is missing. |
| `401` with `WWW-Authenticate: Bearer` | Missing, invalid, or expired token, or a token signed with a different `JWT_SECRET`. |
| `403` | Optional `user_id` in the request does not match the token's `sub`. |
| `404` | Session does not exist or belongs to another user. |
| `409` | Another chat turn is still running for this `session_id`. Wait for it to finish. |
| `422` | Invalid body: `session_id` must be a UUID, `message` 1–8000 characters and not blank. |
| App container exits at startup mentioning configuration | `JWT_SECRET` is missing, still `change-me`, or shorter than 32 characters; or `.env` was saved as UTF-8 with BOM. Generate a new secret and save `.env` as UTF-8 without BOM. |
| Port 8000 or 5432 already in use | Stop the other process or change the host port in `docker-compose.yml`. |

## Safety notes

- Do not print, log, or commit `.env`, API keys, `JWT_SECRET`, or tokens.
- Do not overwrite an existing `.env`.
- `scripts/create_dev_jwt.py` in the repository is for local development only.
