"""Replay a user's saved transactions through today's suggestions.

Run before and after changing the AI instructions, and compare:

    poetry run python scripts/replay_classification.py --email you@example.com --ai

Compare models or reasoning effort on the same rows:

    ... --ai --model gpt-5.4-mini
    ... --ai --reasoning-effort low

Each row is hidden from its own similar rows. Without --ai, only the user's
vendor rules suggest anything. Nothing is written to the database.
"""

import argparse
import asyncio
import os
import sys
import time

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.dependencies import get_deprecated_ai_client  # noqa: E402
from app.db import model_registration  # noqa: E402,F401 - register every model
from app.db.connection_and_session import get_session_local  # noqa: E402
from app.domains.classification.replay import replay  # noqa: E402
from app.domains.users.models import User  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", required=True, help="Whose saved rows to replay")
    parser.add_argument("--ai", action="store_true", help="Ask the AI (costs calls)")
    parser.add_argument("--limit", type=int, default=200, help="Most recent rows")
    parser.add_argument("--model", help="Classify with this model (default: settings)")
    parser.add_argument(
        "--reasoning-effort", help='e.g. "low" or "medium" (default: settings)'
    )
    args = parser.parse_args()

    db = get_session_local()()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if not user:
            print(f"No user with email {args.email}", file=sys.stderr)
            return 1
        ai_client = get_deprecated_ai_client() if args.ai else None
        started = time.monotonic()
        report = asyncio.run(
            replay(
                db,
                user.id,
                ai_client,
                ai_enabled=args.ai,
                limit=args.limit,
                ai_model=args.model,
                reasoning_effort=args.reasoning_effort,
            )
        )
        print("\n".join(report.lines()))
        print(f"\nTook {time.monotonic() - started:.1f} s")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
