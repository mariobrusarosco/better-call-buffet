import random
from dataclasses import dataclass
from datetime import date
from typing import Optional, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.seeds.base import (
    SeedContext,
    SeedError,
    find_or_create_user,
    reset_user_data,
    user_has_data,
)
from app.db.seeds.profiles import PROFILES


@dataclass(frozen=True)
class SeedResult:
    email: str
    created_user: bool
    transactions: int


def seed_profile(
    db: Session,
    profile_name: str,
    *,
    password: Optional[str] = None,
    reset: bool = False,
    today: Optional[date] = None,
) -> SeedResult:
    """Seed one profile's user, and only that user.

    A user that already has data is left alone unless `reset` is set, which
    deletes that user's data first (never the user, so its password stays).
    The same profile and `today` always produce the same data.
    """
    profile = PROFILES.get(profile_name)
    if profile is None:
        raise SeedError(
            f"Unknown profile '{profile_name}'. Pick one of: {', '.join(PROFILES)}"
        )

    user, created = find_or_create_user(db, profile, password)
    user_id = cast(UUID, user.id)
    if user_has_data(db, user_id):
        if not reset:
            raise SeedError(
                f"{profile.email} already has data. Run again with --reset "
                "to replace it."
            )
        reset_user_data(db, user_id)

    context = SeedContext(
        db=db,
        user_id=user_id,
        today=today or date.today(),
        rng=random.Random(profile.name),
    )
    profile.build(context)
    db.commit()
    return SeedResult(
        email=profile.email,
        created_user=created,
        transactions=context.created_transactions,
    )
