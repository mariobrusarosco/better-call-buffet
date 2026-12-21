"""A user with one account, for category and spending tests."""

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.db.connection_and_session import get_engine
from app.domains.accounts.models import Account
from app.domains.brokers.models import Broker
from app.domains.transactions.models import Transaction
from app.domains.users.models import User


def open_session():
    connection = get_engine().connect()
    outer = connection.begin()
    return connection, outer, Session(bind=connection)


def close_session(connection, outer, session):
    session.close()
    if outer.is_active:
        outer.rollback()
    connection.close()


def make_world(db, email):
    user = User(email=email, full_name="Category Test", hashed_password="not-used")
    db.add(user)
    db.flush()
    broker = Broker(user_id=user.id, name="Test Broker", colors=["#000000"])
    db.add(broker)
    db.flush()
    account = Account(
        user_id=user.id, broker_id=broker.id, name="Test Account", type="cash"
    )
    db.add(account)
    db.flush()

    def add(amount, movement_type="expense", day=date(2026, 11, 10), **fields):
        transaction = Transaction(
            user_id=user.id,
            account_id=account.id,
            broker_id=broker.id,
            amount=Decimal(str(amount)),
            description=fields.pop("description", "Purchase"),
            date=datetime(day.year, day.month, day.day),
            movement_type=movement_type,
            competence_month=fields.pop("competence_month", day.replace(day=1)),
            **fields,
        )
        db.add(transaction)
        db.flush()
        return transaction

    return SimpleNamespace(user=user, broker=broker, account=account, add=add)
