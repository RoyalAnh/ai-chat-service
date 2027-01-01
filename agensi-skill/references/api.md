# API reference

Base URL: `http://localhost:8000`. All endpoints except `/api/v1/health` require `Authorization: Bearer <JWT>`.

The JWT must be signed with HS256 using `JWT_SECRET` and contain `sub` (user id, up to 255 characters) and `exp`.

## POST /api/v1/chat/stream

Request body:

| Field | Type | Rules |
|---|---|---|
| `session_id` | UUID | New ID creates a session owned by the token's user; reuse it to continue |
| `message` | string | 1–8000 characters, not blank |
| `user_id` | string, optional | If sent, must equal the token's `sub`, otherwise `403` |

```bash
curl -N -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"session_id":"a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11","message":"What is an LLM?"}'
```

Successful response: `Content-Type: text/event-stream`.

```text
event: agent.message.delta
data: {"text": "An LLM is a large language model."}

event: agent.message.done
data: {"session_id": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11"}
```

| Event | Payload | Meaning |
|---|---|---|
| `agent.message.delta` | `{"text": "..."}` | Next chunk of assistant text |
| `heartbeat` | `{"status": "alive"}` | Keep-alive while the model is working |
| `agent.message.done` | `{"session_id": "..."}` | Reply saved; final event of a successful turn |
| `agent.workflow.failed` | `{"error": "The assistant could not complete this response."}` | Final event of a failed turn; partial reply is not saved |

Errors before the stream starts are JSON responses:

| Status | Meaning |
|---|---|
| `401` | Missing, invalid, or expired token |
| `403` | `user_id` does not match the token's `sub` |
| `404` | Session belongs to another user |
| `409` | A chat turn is already running for this session |
| `422` | Invalid request body |

## GET /api/v1/sessions/{session_id}/history

Returns `{"session_id": "...", "messages": [{"role": "user", "content": "...", "created_at": "..."}]}` in conversation order. `404` if missing or owned by another user.

## DELETE /api/v1/sessions/{session_id}

Deletes the session and its messages. Returns `204`, or `404` if missing or owned by another user.

## GET /api/v1/health

Public. Returns `{"status": "ok"}`.
