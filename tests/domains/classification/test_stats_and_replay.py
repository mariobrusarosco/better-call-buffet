"""Measuring the suggestions: outcomes by source, and replaying saved rows."""

import asyncio
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.core.ai.models.responses import (
    CategoryRecommendationResponse,
    RowReading,
    RowUnderstandingResponse,
)
from app.db.connection_and_session import get_engine
from app.domains.categories.models import Category
from app.domains.classification.models import ClassificationEvent, RowKnowledge
from app.domains.classification.replay import replay
from app.domains.classification.service import ClassificationService
from app.domains.classification.taxonomy import TAXONOMY_VERSION
from app.domains.classification.understanding import knowledge_key
from app.domains.transactions.models import Transaction
from tests.domains.sample_world import make_world


@pytest.fixture
def db():
    connection = get_engine().connect()
    outer = connection.begin()
    # The replay rolls its session back: only to here, keeping the test's data
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def world(db):
    world = make_world(db, "stats-replay@example.test")
    ClassificationService(db).create_starter_set(world.user.id)
    return world


def category(db, world, name):
    return db.query(Category).filter_by(user_id=world.user.id, name=name).one()


def event(db, world, outcome, source=None, confidence=None, **fields):
    row = ClassificationEvent(
        user_id=world.user.id,
        import_kind="statement",
        outcome=outcome,
        source=source,
        confidence=confidence,
        **fields,
    )
    db.add(row)
    db.flush()
    return row


def test_stats_count_outcomes_by_source_best_first(db, world):
    event(db, world, "accepted", "type_mapping", "medium")
    event(db, world, "changed", "type_mapping", "medium")
    event(db, world, "accepted", "vendor_rule", "high")
    event(db, world, "dismissed", "ai", "low")
    event(db, world, "manual")
    old = event(db, world, "accepted", "vendor_rule", "high")
    old.created_at = datetime(2020, 1, 1)
    db.flush()

    stats = ClassificationService(db).stats(world.user.id)
    assert [
        (r.source, r.confidence, r.accepted, r.changed, r.dismissed, r.manual, r.total)
        for r in stats.rows
    ] == [
        ("vendor_rule", "high", 2, 0, 0, 0, 2),
        ("type_mapping", "medium", 1, 1, 0, 0, 2),
        ("ai", "low", 0, 0, 1, 0, 1),
        (None, None, 0, 0, 0, 1, 1),
    ]
    recent = ClassificationService(db).stats(world.user.id, since=date(2025, 1, 1))
    assert recent.rows[0].total == 1


class FakeAI:
    """Reads every text as ride-hailing."""

    def __init__(self):
        self.read = []

    async def understand_rows(self, rows, type_list, model=None):
        self.read += rows
        return RowUnderstandingResponse(
            provider="fake",
            model="fake-1",
            success=True,
            readings=[
                RowReading(index=i, vendor_name="Uber", type_key="ride_hailing")
                for i in range(len(rows))
            ],
        )

    async def recommend_categories(self, rows, categories, model=None):
        return CategoryRecommendationResponse(
            provider="fake", model="fake-1", success=True
        )


@pytest.fixture
def saved_uber(db, world):
    """An Uber row the user saved by hand as Rides, and one left uncategorized."""
    db.query(RowKnowledge).delete()
    rides = category(db, world, "Rides")
    transaction = Transaction(
        user_id=world.user.id,
        broker_id=world.broker.id,
        account_id=world.account.id,
        date=datetime(2026, 10, 2),
        amount=Decimal("23.90"),
        description="Paypal *Uber do Brasi",
        movement_type="expense",
        is_paid=True,
    )
    db.add(transaction)
    db.flush()
    event(
        db, world, "manual", transaction_id=transaction.id, final_category_id=rides.id
    )
    # Rows the user left without a category don't count
    event(db, world, "manual", transaction_id=transaction.id)
    db.commit()
    return transaction


def test_replay_with_ai_reads_afresh_and_remembers_nothing(db, world, saved_uber):
    ai = FakeAI()
    report = asyncio.run(replay(db, world.user.id, ai, ai_enabled=True))

    assert (report.compared, report.agreed_then, report.agreed_now) == (1, 0, 1)
    assert report.by_source == {"type_mapping": [1, 1]}
    assert report.differences == [("Paypal *Uber do Brasi", "Rides", "—", "Rides")]
    assert "Agreed now:    1 (100%)" in report.lines()
    assert ai.read == ["uber do brasi"]
    assert db.query(RowKnowledge).count() == 0


def test_replay_without_ai_uses_what_was_read_before(db, world, saved_uber):
    db.add(
        RowKnowledge(
            key=knowledge_key("uber do brasi"),
            clean_text="uber do brasi",
            vendor_name="Uber",
            type_key="ride_hailing",
            taxonomy_version=TAXONOMY_VERSION,
            model="fake-1",
        )
    )
    db.commit()

    report = asyncio.run(replay(db, world.user.id))

    assert report.agreed_now == 1
