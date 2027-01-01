#!/usr/bin/env bash
# Smoke-test a running ai-chat-service: health check, dev token, one chat turn.
# Usage: smoke_test.sh [--repo DIR] [--url URL]
# Makes one real model call. Does not print the token or any secret.
set -uo pipefail

REPO="."
URL="http://localhost:8000"
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="$2"; shift 2 ;;
    --url) URL="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
cd "$REPO"

HEALTH="$(curl -s -m 10 "$URL/api/v1/health" || true)"
if [ "$HEALTH" != '{"status":"ok"}' ]; then
  echo "Health check failed at $URL/api/v1/health" >&2
  exit 1
fi
echo "Health check: ok"

TOKEN="$(docker compose exec -T app python scripts/create_dev_jwt.py --sub skill-smoke-test | tr -d '\r\n')"
if [ -z "$TOKEN" ]; then
  echo "Could not create a development token. Is the app container running?" >&2
  exit 1
fi

SESSION="$(python3 -c "import uuid; print(uuid.uuid4())" 2>/dev/null || cat /proc/sys/kernel/random/uuid)"
BODY="$(curl -s -N -m 120 -X POST "$URL/api/v1/chat/stream" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\":\"$SESSION\",\"message\":\"Reply with the single word: ready\"}" || true)"
unset TOKEN

if printf '%s' "$BODY" | grep -q '^event: agent.message.done'; then
  echo "Chat stream: completed with agent.message.done"
  printf '%s\n' "$BODY" | awk '/^event: agent.message.delta/{getline; sub(/^data: /,""); printf "%s", $0} END{print ""}' \
    | python3 -c "import sys,json; print('Reply:', ''.join(json.loads(l)['text'] for l in sys.stdin.read().splitlines() if l.strip()))" 2>/dev/null || true
  curl -s -o /dev/null -X DELETE "$URL/api/v1/sessions/$SESSION" -H "Authorization: Bearer $(docker compose exec -T app python scripts/create_dev_jwt.py --sub skill-smoke-test | tr -d '\r\n')" || true
  exit 0
fi

echo "Chat stream did not finish with agent.message.done." >&2
printf '%s\n' "$BODY" | grep -E '^event:' | sort | uniq -c >&2
exit 1
