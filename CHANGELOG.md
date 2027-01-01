# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2027-01-01

### Added

- JWT authentication (HS256) for chat, history, and delete endpoints; the `sub` claim identifies the user.
- `scripts/create_dev_jwt.py` for local development tokens and Swagger authorization support.
- Message ordering by a persisted `sequence` column (migration `0002_message_sequence`).
- Context limits `CONTEXT_MAX_MESSAGES` and `CONTEXT_MAX_CHARS`.
- Per-session turn lock; overlapping requests for the same session return `409`.
- Multi-provider support through `OPENAI_BASE_URL`, `OPENAI_API_MODE`, and `OPENAI_TRACING_DISABLED`.
- `LLM_PROVIDER` and `LLM_MODEL` with provider-specific keys for OpenAI, Gemini, Anthropic, OpenRouter, DeepSeek, and custom OpenAI-compatible endpoints.
- MIT license, GitHub Actions CI, contributing and security guidelines, and an Agensi skill package in `agensi-skill/`.

### Changed

- Runtime configuration and Docker packaging: `.dockerignore`, Compose passes all settings, ports bound to `127.0.0.1`, API key loaded from `.env` into the Agents SDK, Alembic reads `DATABASE_URL` from settings.
- Dependencies upgraded to current releases (including `openai-agents` 0.30.0); Docker image uses Python 3.13.
- Stream cleanup uses the public `RunResultStreaming.cancel()` API.
- Default model is `gpt-6-luna`.
- Unknown keys in `.env` are ignored, and configuration errors no longer include input values.
- README rewritten to be concise.

### Fixed

- SSE streams end with exactly one terminal event; only assistant text deltas are forwarded.
- Failures return a generic client error and no longer save partial replies.
- Background tasks are stopped when the client disconnects.
- Requests to another user's session return `404` before streaming; invalid input returns `422`.
