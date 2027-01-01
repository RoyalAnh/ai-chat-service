"""Create a local development JWT signed with JWT_SECRET.

This script is for local testing only. The API verifies tokens; it does not
issue them and has no login or registration endpoint.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv

JWT_ALGORITHM = "HS256"
MIN_SECRET_LENGTH = 32


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a development JWT for local API calls."
    )
    parser.add_argument(
        "--sub",
        required=True,
        help="User id stored in the token `sub` claim.",
    )
    parser.add_argument(
        "--expires-minutes",
        type=int,
        default=60,
        help="Token lifetime in minutes (default: 60).",
    )
    return parser.parse_args()


def main() -> int:
    load_dotenv()
    args = _parse_args()

    secret = os.getenv("JWT_SECRET", "")
    if len(secret.strip()) < MIN_SECRET_LENGTH:
        print(
            "JWT_SECRET is missing or shorter than 32 characters.",
            file=sys.stderr,
        )
        return 1

    subject = args.sub.strip()
    if not subject or len(subject) > 255:
        print("sub must be a non-empty string of at most 255 characters.", file=sys.stderr)
        return 1

    if args.expires_minutes <= 0:
        print("--expires-minutes must be greater than 0.", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": subject,
            "iat": now,
            "exp": now + timedelta(minutes=args.expires_minutes),
        },
        secret,
        algorithm=JWT_ALGORITHM,
    )
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
