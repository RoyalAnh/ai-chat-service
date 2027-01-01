# Security policy

## Supported versions

Security fixes are applied to the latest commit on `master`.

## Reporting a vulnerability

Please do not open a public issue for security problems.

Report privately through [GitHub private vulnerability reporting](https://github.com/RoyalAnh/ai-chat-service/security/advisories/new). Include the affected endpoint or file, steps to reproduce, and the impact. You should receive a response within 7 days.

## Deployment notes

- Set `JWT_SECRET` to a random value of at least 32 characters. The placeholder in `.env.example` is rejected at startup.
- Keep provider API keys in `.env` or the process environment. Never commit `.env`.
- The service verifies JWTs but does not issue them. Issue tokens from your own authentication system; `scripts/create_dev_jwt.py` is for local development only.
- Docker Compose binds ports to `127.0.0.1`. Put the service behind TLS when exposing it.
