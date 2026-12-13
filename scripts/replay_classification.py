"""Replay a user's saved import rows against the current suggestion rules.

Run before and after changing the rules or the AI instructions, and compare:

    poetry run python scripts/replay_classification.py --email you@example.com
    poetry run python scripts/replay_classification.py --email you@example.com --ai

Without --ai, rows no rule decides get no suggestion (the AI is not asked).
Nothing is written to the database.
"""

import argparse
import asyncio
import os
import sys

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
    parser.add_argument("--limit", type=int, default=1000, help="Most recent rows")
    args = parser.parse_args()

    db = get_session_local()()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if not user:
            print(f"No user with email {args.email}", file=sys.stderr)
            return 1
        ai_client = get_deprecated_ai_client() if args.ai else None
        report = asyncio.run(
            replay(db, user.id, ai_client, ai_enabled=args.ai, limit=args.limit)
        )
        print("\n".join(report.lines()))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
