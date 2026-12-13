"""statement period backfill

Statements were saved without period_start and period_end: the parser writes
"2026-11-01 - 2026-11-30" and only "01/11/2026 - 30/11/2026" was read. Fill them
in from raw_statement, so an upload can be matched to a statement by period.

Revision ID: 3ca9204ddc53
Revises: 20c5a7341be1
Create Date: 2026-12-13 20:33:03.137171

"""

import re
from datetime import datetime
from typing import Optional, Sequence, Tuple, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3ca9204ddc53"
down_revision: Union[str, None] = "20c5a7341be1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _bounds(period: str) -> Optional[Tuple[datetime, datetime]]:
    # A copy of statements.service.period_bounds: a migration keeps working
    # when the app code changes
    try:
        iso = re.findall(r"\d{4}-\d{2}-\d{2}", period)
        if len(iso) == 2:
            return datetime.fromisoformat(iso[0]), datetime.fromisoformat(iso[1])
        day_first = re.findall(r"\d{2}/\d{2}/\d{4}", period)
        if len(day_first) == 2:
            return (
                datetime.strptime(day_first[0], "%d/%m/%Y"),
                datetime.strptime(day_first[1], "%d/%m/%Y"),
            )
    except ValueError:
        pass
    return None


def upgrade() -> None:
    """Fill period_start and period_end from raw_statement's period."""
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, raw_statement->>'period' FROM statements "
            "WHERE period_start IS NULL OR period_end IS NULL"
        )
    ).fetchall()
    for statement_id, period in rows:
        bounds = _bounds(period or "")
        if bounds:
            bind.execute(
                sa.text(
                    "UPDATE statements SET period_start = :start, period_end = :end "
                    "WHERE id = :id"
                ),
                {"start": bounds[0], "end": bounds[1], "id": statement_id},
            )


def downgrade() -> None:
    """Nothing to undo: the dates match the period the statement already had."""
    pass
