"""Shared by the budgets tests: a rolled-back session, a user, and which
month is open."""

from datetime import date

import pytest

from tests.domains.sample_world import close_session, make_world, open_session

NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


@pytest.fixture
def db():
    connection, outer, session = open_session()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


@pytest.fixture
def world(db):
    return make_world(db, "budgets-integration@example.test")


@pytest.fixture
def today(monkeypatch):
    """Sets which month is open; every month before it has ended."""

    def set_month(month):
        monkeypatch.setattr("app.domains.budgets.freezing.current_month", lambda: month)

    set_month(DEC)
    return set_month
