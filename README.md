# AI Chat Service

A streaming AI chat service built with FastAPI, OpenAI Agents SDK, and PostgreSQL.

## Architecture

```mermaid
flowchart LR
    Client -->|HTTP request| API[FastAPI]
    API -->|SSE| Client
    API <-->|prompt / streamed tokens| Agent[OpenAI Agents SDK]
    API <-->|sessions and messages| DB[(PostgreSQL)]
```

## Requirements

- Docker & Docker Compose
- An OpenAI API key

## Setup & Run

```bash
# 1. Clone the repo
git clone https://github.com/RoyalAnh/ai-chat-service.git && cd ai-chat-service

# 2. Copy env file and add your OpenAI key
cp .env.example .env
# Edit .env and set OPENAI_API_KEY=sk-...

# 3. Start everything (DB + app + migrations)
docker compose up --build
```

The service will be available at `http://localhost:8000`.

Migrations run automatically on startup via `alembic upgrade head`.

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/v1/chat/stream` | Stream a chat response via SSE |
| `GET` | `/api/v1/sessions/{session_id}/history?user_id=...` | Get session history |
| `DELETE` | `/api/v1/sessions/{session_id}?user_id=...` | Delete a session |
| `GET` | `/api/v1/health` | Health check |

### Example: Stream a chat message

```bash
curl -N -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
    "user_id": "user-123",
    "message": "What is LLM?"
  }'
```

### Example: Get history

```bash
curl "http://localhost:8000/api/v1/sessions/a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11/history?user_id=user-123"
```

## Running Tests

```bash
# Install dependencies locally
pip install -r requirements.txt
pip install aiosqlite

# Run all tests
pytest

# Run only unit tests
pytest tests/unit/

# Run only integration tests
pytest tests/integration/
```

## Design Choices & Trade-offs

### Layered architecture
The code is split into Router → Service → Repository layers. Routers handle HTTP, services coordinate the agent and database, and only repositories use SQLAlchemy directly. Each layer can be tested independently, and the agent SDK can be replaced without changing database code.

### Streaming with concurrent heartbeat
The streaming endpoint uses an `asyncio.Queue` to merge the agent stream with a periodic heartbeat, so slow responses don't cause client timeouts. The same queue can carry additional event types, such as tool calls.

### User isolation at the repository level
All queries filter by both `session_id` and `user_id`; a session belonging to another user returns 404. There is no auth middleware: `user_id` comes from the request. A production deployment would take it from JWT claims.

### SQLite for tests
Integration tests use SQLite via `aiosqlite`, so they run quickly without a separate database. SQLAlchemy abstracts PostgreSQL-specific UUID and ENUM types. For CI/CD, testing against a real PostgreSQL container would be preferable.
