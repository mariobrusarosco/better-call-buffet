"""The `api` fixture: the app on a fresh account with the starter set, its
AI a fake that answers by words in the row."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session
from app.domains.classification.service import ClassificationService
from app.main import app
from tests.domains.classification.fake_ai import FakeAI, answer
from tests.domains.sample_world import close_session, make_world, open_session

ANSWERS = {
    "uber": answer("Rides", vendor="Uber"),
    "amazonmktplc": answer("shopping", "medium", vendor="Amazon"),
    "iof": answer("Fees & interest", vendor="Cloudflare"),
    "lavanderia": answer("Laundry", group="Home", vendor="Bolha Azul"),
    "lava rapido": answer("laundry", group="Home"),
    "xpto": answer("null", "low"),
    "acme": answer("Salary"),
    "palpite": answer("Gifts", "low"),
    "lalamove": answer("Delivery", "medium", vendor="Lalamove"),
    "parcela": answer("Electronics", vendor="Amazon"),
    "personal trainer": answer("Groceries", followed=2),
    "followed nothing": answer("Groceries", followed=None),
    "followed too far": answer("Groceries", followed=9),
}


@pytest.fixture
def api(monkeypatch):
    # Similar rows are looked up whatever the environment's provider
    monkeypatch.setattr(
        Settings, "classification_embedding_model", property(lambda _: "fake-embed")
    )
    connection, outer, db = open_session()
    world = make_world(db, "suggest-save@example.test")
    ClassificationService(db).create_starter_set(world.user.id)
    ai = FakeAI(ANSWERS)
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: world.user.id
    app.dependency_overrides[get_deprecated_ai_client] = lambda: ai
    try:
        yield SimpleNamespace(client=TestClient(app), db=db, world=world, ai=ai)
    finally:
        app.dependency_overrides.clear()
        close_session(connection, outer, db)
