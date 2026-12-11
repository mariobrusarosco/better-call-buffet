import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.categories.models import Category
from app.domains.classification.starter_set import STARTER_SET
from app.main import app
from tests.domains.sample_world import close_session, make_world, open_session


@pytest.fixture
def api():
    connection, outer, db = open_session()
    world = make_world(db, "classification-mappings@example.test")
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: world.user.id
    try:
        yield TestClient(app), db, world
    finally:
        app.dependency_overrides.clear()
        close_session(connection, outer, db)


def category(db, world, name, kind="expense"):
    row = Category(
        user_id=world.user.id, name=name, normalized_name=name.lower(), kind=kind
    )
    db.add(row)
    db.flush()
    return row


def test_types_list_families_with_their_kind(api):
    client, _, _ = api
    body = client.get("/api/v1/classification/types").json()
    families = {family["key"]: family for family in body["families"]}
    assert families["not_spending"]["kind"] == "none"
    ride = next(t for t in families["transport"]["types"] if t["key"] == "ride_hailing")
    assert ride["label_pt"] == "Transporte por app"


def test_a_type_maps_to_one_category_and_can_be_cleared(api):
    client, db, world = api
    rides = category(db, world, "Rides")
    car = category(db, world, "Car")

    first = client.put(
        "/api/v1/classification/mappings/ride_hailing",
        json={"category_id": str(rides.id)},
    )
    moved = client.put(
        "/api/v1/classification/mappings/ride_hailing",
        json={"category_id": str(car.id)},
    )
    assert first.status_code == moved.status_code == 200
    mappings = client.get("/api/v1/classification/mappings").json()["mappings"]
    assert mappings == [{"taxonomy_key": "ride_hailing", "category_id": str(car.id)}]

    cleared = client.put(
        "/api/v1/classification/mappings/ride_hailing", json={"category_id": None}
    )
    assert cleared.status_code == 204
    assert client.get("/api/v1/classification/mappings").json()["mappings"] == []


@pytest.mark.parametrize(
    "key, kind",
    [("salary", "expense"), ("own_transfer", "expense"), ("pharmacy", "income")],
)
def test_a_category_must_fit_the_type(api, key, kind):
    client, db, world = api
    target = category(db, world, f"Target {key}", kind=kind)
    response = client.put(
        f"/api/v1/classification/mappings/{key}", json={"category_id": str(target.id)}
    )
    assert response.status_code == 422, response.text


def test_unknown_types_and_other_users_categories_are_refused(api):
    client, db, world = api
    other = make_world(db, "classification-other@example.test")
    theirs = category(db, other, "Theirs")
    mine = category(db, world, "Mine")

    unknown = client.put(
        "/api/v1/classification/mappings/teleport", json={"category_id": str(mine.id)}
    )
    foreign = client.put(
        "/api/v1/classification/mappings/pharmacy",
        json={"category_id": str(theirs.id)},
    )
    assert unknown.status_code == foreign.status_code == 404


def test_starter_set_creates_categories_with_mappings_once(api):
    client, db, world = api
    created = client.post("/api/v1/classification/starter-set")
    assert created.status_code == 201, created.text

    expected = {
        key for g in STARTER_SET for c in g.categories for key in c.taxonomy_keys
    }
    keys = {m["taxonomy_key"] for m in created.json()["mappings"]}
    assert keys == expected
    names = {c.name for c in db.query(Category).filter_by(user_id=world.user.id)}
    assert {"Rides", "Pharmacy", "Salary"} <= names

    again = client.post("/api/v1/classification/starter-set")
    assert again.status_code == 422
