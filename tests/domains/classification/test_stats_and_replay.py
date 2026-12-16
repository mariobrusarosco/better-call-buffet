"""Measuring the suggestions: outcomes by source, and replaying saved rows."""

import asyncio
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.connection_and_session import get_engine
from app.domains.categories.models import Category
from app.domains.classification.models import (
    ClassificationEvent,
    TransactionEmbedding,
)
from app.domains.classification.replay import replay
from app.domains.classification.service import ClassificationService
from app.domains.transactions.models import Transaction
from tests.domains.classification.fake_ai import FakeAI, answer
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


def saved(db, world, description, amount, category_name=None, **fields):
    transaction = Transaction(
        user_id=world.user.id,
        broker_id=world.broker.id,
        account_id=world.account.id,
        date=datetime(2026, 10, 2),
        competence_month=date(2026, 10, 1),
        amount=Decimal(amount),
        description=description,
        movement_type="expense",
        is_paid=True,
        category_id=category(db, world, category_name).id if category_name else None,
        **fields,
    )
    db.add(transaction)
    db.flush()
    return transaction


@pytest.fixture
def history(db, world, monkeypatch):
    monkeypatch.setattr(
        Settings, "classification_embedding_model", property(lambda _: "fake-embed")
    )
    saved(db, world, "Amazon - Parcela 7/10", "546.33", "Electronics")
    saved(db, world, "Amazon - Parcela 8/10", "546.33", "Electronics")
    saved(db, world, "Paypal *Uber do Brasi", "23.90", "Rides")
    # Rows left without a category aren't replayed
    saved(db, world, "Pagamento de boleto efetuado FREE VISA", "3000.00")
    db.commit()


def test_replay_hides_each_rows_own_answer_and_keeps_nothing(db, world, history):
    ai = FakeAI({"parcela": answer("Electronics"), "uber": answer("Shopping")})
    report = asyncio.run(replay(db, world.user.id, ai, ai_enabled=True))

    assert (report.compared, report.agreed) == (3, 2)
    assert (report.suggested, report.agreed_suggested) == (3, 2)
    assert report.by_source == {"ai": [3, 2]}
    assert report.misses == [
        ("Paypal *Uber do Brasi", "Rides", "Shopping", "Reads as Shopping")
    ]
    by_text = {row["description"]: row["similar_saved"] for row in ai.sent}
    # Each row sees the other installment, never itself
    near_8 = [s["description"] for s in by_text["Amazon - Parcela 8/10"]]
    assert "Amazon - Parcela 7/10" in near_8
    assert "Amazon - Parcela 8/10" not in near_8
    assert "Paypal *Uber do Brasi" not in [
        s["description"] for s in by_text["Paypal *Uber do Brasi"]
    ]
    # The embeddings made for the replay are rolled back
    assert (
        db.query(TransactionEmbedding)
        .filter(TransactionEmbedding.user_id == world.user.id)
        .count()
        == 0
    )
    assert "Same category as saved:  2 (67%)" in report.lines()


def test_replay_asks_the_given_model_and_counts_its_tokens(db, world, history):
    ai = FakeAI({"parcela": answer("Electronics")})
    report = asyncio.run(
        replay(
            db,
            world.user.id,
            ai,
            ai_enabled=True,
            ai_model="small-model",
            reasoning_effort="low",
        )
    )

    assert ai.asked == [("small-model", "low")]
    assert (report.model, report.reasoning_effort) == ("small-model", "low")
    assert report.ai_calls == 1
    assert report.usage.model_dump() == {
        "input_tokens": 300,
        "cached_input_tokens": 50,
        "output_tokens": 30,
        "reasoning_tokens": 6,
    }
    assert "  output tokens    30 (6 reasoning)" in report.lines()


def test_replay_without_ai_only_has_the_users_rules(db, world, history):
    report = asyncio.run(replay(db, world.user.id))
    assert (report.compared, report.agreed) == (3, 0)
    assert report.by_section == {"needs_you": 3}
