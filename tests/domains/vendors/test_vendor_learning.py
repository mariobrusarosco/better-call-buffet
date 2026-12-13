"""A vendor's usual category, autopilot and aliases, through the API."""

import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.categories.models import Category
from app.domains.vendors.models import Vendor, VendorAlias
from app.main import app
from tests.domains.sample_world import close_session, make_world, open_session


@pytest.fixture
def api():
    connection, outer, db = open_session()
    world = make_world(db, "vendor-learning@example.test")
    vendor = Vendor(user_id=world.user.id, name="Uber")
    rides = Category(
        user_id=world.user.id, name="Rides", normalized_name="rides", kind="expense"
    )
    db.add_all([vendor, rides])
    db.flush()
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: world.user.id
    try:
        yield TestClient(app), db, world, vendor, rides
    finally:
        app.dependency_overrides.clear()
        close_session(connection, outer, db)


def patch(client, vendor, body):
    return client.patch(f"/api/v1/vendors/{vendor.id}", json=body)


def test_usual_category_and_autopilot(api):
    client, _, _, vendor, rides = api

    body = patch(client, vendor, {"usual_category_id": str(rides.id)}).json()
    assert (body["usual_category_id"], body["autopilot"]) == (str(rides.id), False)

    assert patch(client, vendor, {"autopilot": True}).json()["autopilot"] is True

    # No usual category, no autopilot
    cleared = patch(client, vendor, {"usual_category_id": None}).json()
    assert (cleared["usual_category_id"], cleared["autopilot"]) == (None, False)


def test_autopilot_needs_a_usual_category(api):
    client, _, _, vendor, _ = api
    assert patch(client, vendor, {"autopilot": True}).status_code == 400


def test_usual_category_must_be_the_users(api):
    client, db, _, vendor, _ = api
    other = make_world(db, "vendor-learning-other@example.test")
    theirs = Category(
        user_id=other.user.id, name="Theirs", normalized_name="theirs", kind="expense"
    )
    db.add(theirs)
    db.flush()
    assert (
        patch(client, vendor, {"usual_category_id": str(theirs.id)}).status_code == 400
    )


def test_aliases_are_listed_and_forgotten(api):
    client, db, world, vendor, _ = api
    alias = VendorAlias(
        user_id=world.user.id, vendor_id=vendor.id, alias="uber do brasi"
    )
    db.add(alias)
    db.flush()

    listed = client.get(f"/api/v1/vendors/{vendor.id}/aliases").json()
    assert listed == [{"id": str(alias.id), "alias": "uber do brasi"}]

    gone = client.delete(f"/api/v1/vendors/{vendor.id}/aliases/{alias.id}")
    assert gone.status_code == 204
    assert client.get(f"/api/v1/vendors/{vendor.id}/aliases").json() == []
    again = client.delete(f"/api/v1/vendors/{vendor.id}/aliases/{alias.id}")
    assert again.status_code == 404
