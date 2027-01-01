#!/usr/bin/env bash
# Create .env for ai-chat-service (without overwriting an existing one) and start Docker Compose.
# Usage: setup.sh [--repo DIR] [--provider NAME] [--no-start]
# Never prints API keys or the JWT secret.
set -euo pipefail

REPO="."
PROVIDER=""
START=1
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="$2"; shift 2 ;;
    --provider) PROVIDER="$2"; shift 2 ;;
    --no-start) START=0; shift ;;
    -h|--help) sed -n '2,3p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

cd "$REPO"
if [ ! -f docker-compose.yml ] || [ ! -f .env.example ]; then
  echo "Not an ai-chat-service checkout: docker-compose.yml or .env.example is missing." >&2
  exit 1
fi

case "${PROVIDER:-openai}" in
  openai|custom) KEY_VAR="OPENAI_API_KEY" ;;
  gemini) KEY_VAR="GEMINI_API_KEY" ;;
  anthropic) KEY_VAR="ANTHROPIC_API_KEY" ;;
  openrouter) KEY_VAR="OPENROUTER_API_KEY" ;;
  deepseek) KEY_VAR="DEEPSEEK_API_KEY" ;;
  *) echo "Unknown provider: $PROVIDER (use openai, gemini, anthropic, openrouter, deepseek, or custom)" >&2; exit 2 ;;
esac

gen_secret() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets; print(secrets.token_urlsafe(48))"
  elif command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    echo "Need python3 or openssl to generate JWT_SECRET." >&2
    exit 1
  fi
}

if [ -f .env ]; then
  echo ".env already exists; leaving it unchanged."
else
  SECRET="$(gen_secret)"
  # Write UTF-8 without BOM.
  awk -v secret="$SECRET" -v provider="${PROVIDER:-openai}" '
    /^JWT_SECRET=/ { print "JWT_SECRET=" secret; next }
    /^LLM_PROVIDER=/ { print "LLM_PROVIDER=" provider; next }
    { print }
  ' .env.example > .env
  chmod 600 .env 2>/dev/null || true
  echo "Created .env with LLM_PROVIDER=${PROVIDER:-openai} and a generated JWT_SECRET."
fi

KEY_VALUE="$(grep -E "^${KEY_VAR}=" .env | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
case "$KEY_VALUE" in
  ""|sk-your-key-here|your-*-key-here)
    echo "Action needed: set ${KEY_VAR} in .env (not needed for local servers such as Ollama)." ;;
  *)
    echo "${KEY_VAR} is set in .env." ;;
esac

if [ "$START" -eq 1 ]; then
  docker compose up --build -d
  echo "Service starting at http://localhost:8000 (docs: http://localhost:8000/docs)."
fi
