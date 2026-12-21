from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.db.model_registration  # noqa: F401 - register every relationship
from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session, get_engine
from app.domains.accounts.models import Account
from app.domains.brokers.models import Broker
from app.domains.users.models import User
from app.main import app


@pytest.fixture
def db_session():
    """A session inside a transaction that is always rolled back, so service
    commits never reach the database."""
    connection = get_engine().connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection)
    try:
        yield session
    finally:
        session.close()
        if outer_transaction.is_active:
            outer_transaction.rollback()
        connection.close()


@pytest.fixture
def world(db_session):
    """A user with a broker, plus the calls the tests make as that user."""
    user = User(
        email="net-worth-integration@example.test",
        full_name="Net Worth Test",
        hashed_password="not-used",
    )
    db_session.add(user)
    db_session.flush()
    broker = Broker(user_id=user.id, name="Itaú", colors=["#ec7000"])
    db_session.add(broker)
    db_session.commit()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    client = TestClient(app)

    def create_account(
        name,
        balance,
        account_type="investment",
        opening_date="2022-12-31",
        currency="BRL",
    ):
        response = client.post(
            "/api/v1/accounts",
            json={
                "name": name,
                "type": account_type,
                "broker_id": str(broker.id),
                "balance": balance,
                "opening_date": opening_date,
                "currency": currency,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["id"]

    def create_account_without_balance_points(name):
        account = Account(
            user_id=user.id, broker_id=broker.id, name=name, type="investment"
        )
        db_session.add(account)
        db_session.commit()
        return str(account.id)

    def add_transaction(account_id, movement_type, amount, day, **extra):
        response = client.post(
            "/api/v1/transactions",
            json={
                "account_id": account_id,
                "broker_id": str(broker.id),
                "is_paid": True,
                "date": f"{day}T12:00:00",
                "competence_month": f"{str(day)[:7]}-01",
                "amount": amount,
                "description": f"{movement_type} {amount}",
                "movement_type": movement_type,
                **extra,
            },
        )
        assert response.status_code == 200, response.text

    def save_balance(account_id, day, balance):
        response = client.put(
            f"/api/v1/balance_points/account/{account_id}/date/{day}",
            json={"balance": balance},
        )
        assert response.status_code == 200, response.text

    def update_account(account_id, **values):
        db_session.query(Account).filter(Account.id == account_id).update(values)

    def get(path="", **params):
        return client.get(f"/api/v1/net_worth{path}", params=params)

    def get_ok(path="", **params):
        response = get(path, **params)
        assert response.status_code == 200, response.text
        return response.json()

    yield SimpleNamespace(
        db=db_session,
        create_account=create_account,
        create_account_without_balance_points=create_account_without_balance_points,
        add_transaction=add_transaction,
        save_balance=save_balance,
        update_account=update_account,
        get=get,
        get_ok=get_ok,
    )
    app.dependency_overrides.clear()
