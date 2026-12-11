"""Seed one profile's user with sample data.

    docker compose exec web python scripts/seed_db.py --list
    docker compose exec web python scripts/seed_db.py --profile demo
    docker compose exec web python scripts/seed_db.py --profile demo --reset

Each profile owns one user (e.g. demo@example.com) and seeding never touches
any other user. A missing user is created with the password in
SEED_USER_PASSWORD:

    docker compose exec -e SEED_USER_PASSWORD=... web \
        python scripts/seed_db.py --profile starter
"""

import argparse
import os
import sys
from datetime import date

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import model_registration  # noqa: E402,F401 - register every model
from app.db.connection_and_session import get_session_local  # noqa: E402
from app.db.seeds import PROFILES, SeedError, seed_profile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed one profile's user.")
    parser.add_argument("--profile", choices=sorted(PROFILES), help="what to seed")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="replace the profile user's existing data",
    )
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        help="anchor the data to this date (YYYY-MM-DD) instead of today",
    )
    parser.add_argument("--list", action="store_true", help="list the profiles")
    args = parser.parse_args()

    if args.list or not args.profile:
        for profile in PROFILES.values():
            print(f"{profile.name:10} {profile.email:24} {profile.description}")
        return 0 if args.list else 2

    db = get_session_local()()
    try:
        result = seed_profile(
            db,
            args.profile,
            password=os.environ.get("SEED_USER_PASSWORD"),
            reset=args.reset,
            today=args.today,
        )
    except SeedError as error:
        db.rollback()
        print(f"Not seeded: {error}", file=sys.stderr)
        return 1
    finally:
        db.close()

    user = "created" if result.created_user else "existing user"
    print(f"Seeded '{args.profile}' for {result.email} ({user}).")
    print(f"{result.transactions} transactions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
