import pytest

from app.domains.classification.clean_text import clean_bank_text
from app.domains.classification.vendor_match import VendorMatcher
from app.domains.vendors.models import Vendor, VendorAlias
from tests.domains.sample_world import close_session, make_world, open_session


@pytest.fixture
def db():
    connection, outer, session = open_session()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


@pytest.fixture
def world(db):
    world = make_world(db, "vendor-match@example.test")
    world.vendors = {}
    for name, aliases in {
        "Uber": ["uber do brasil", "uberrides"],
        "Amazon": ["amazon"],
        "Amazon Prime": ["amazon prime"],
        "Drogasil": [],
    }.items():
        vendor = Vendor(user_id=world.user.id, name=name)
        db.add(vendor)
        db.flush()
        world.vendors[name] = vendor
        for alias in aliases:
            db.add(VendorAlias(user_id=world.user.id, vendor_id=vendor.id, alias=alias))
    db.flush()
    return world


def match(db, world, raw, ai_name=None):
    return VendorMatcher(db, world.user.id).match(clean_bank_text(raw), ai_name)


@pytest.mark.parametrize(
    "raw, vendor_name, expected, kind",
    [
        # The bank cut the name short
        ("Paypal *Uber do Brasi", None, "Uber", "alias"),
        ("Dl *Uberrides", None, "Uber", "alias"),
        # The alias was the cut one
        ("Uberridesbr", None, "Uber", "alias"),
        # The longest alias wins
        ("Amazon Prime - Parcela 8/12", None, "Amazon Prime", "alias"),
        ("Amazon - Parcela 7/10", None, "Amazon", "alias"),
        # No alias: the AI's name matches a vendor
        ("Raia Drogasil 123", "drogasil", "Drogasil", "name"),
    ],
)
def test_matches_a_known_vendor(db, world, raw, vendor_name, expected, kind):
    found = match(db, world, raw, vendor_name)
    assert (found.vendor.name, found.match) == (expected, kind)


def test_the_users_alias_wins_over_the_ais_name(db, world):
    found = match(db, world, "Paypal *Uber do Brasi", "Uber Eats")
    assert (found.vendor.name, found.match) == ("Uber", "alias")


def test_proposes_a_new_vendor_by_the_ais_name(db, world):
    found = match(db, world, "Nutricar Loja 3", "Nutricar")
    assert (found.vendor, found.proposed_name, found.match) == (None, "Nutricar", "new")


def test_short_texts_do_not_match_by_being_cut(db, world):
    assert match(db, world, "Ube").match is None


def test_a_fee_has_no_vendor_even_if_the_ai_names_one(db, world):
    assert match(db, world, 'IOF de "Uber do Brasil"', "Uber").match is None


def test_a_person_has_no_vendor_when_the_ai_names_none(db, world):
    raw = "Transferência enviada pelo Pix Joana Teste - •••.123.456-••"
    assert match(db, world, raw).match is None


def test_another_users_aliases_are_ignored(db, world):
    other = make_world(db, "vendor-match-other@example.test")
    theirs = Vendor(user_id=other.user.id, name="Zelo")
    db.add(theirs)
    db.flush()
    db.add(VendorAlias(user_id=other.user.id, vendor_id=theirs.id, alias="zelo net"))
    db.flush()

    found = match(db, world, "Zelo Net", "Zelo")
    assert (found.vendor, found.match) == (None, "new")


def test_a_cut_text_that_fits_two_vendors_matches_none(db, world):
    db.add(
        VendorAlias(
            user_id=world.user.id,
            vendor_id=world.vendors["Drogasil"].id,
            alias="uberrich store",
        )
    )
    db.flush()
    matcher = VendorMatcher(db, world.user.id)
    # "uberrides" (Uber) and "uberrich store" (Drogasil) both start this way
    assert matcher.match(clean_bank_text("Uberri"), None).match is None
    assert matcher.match(clean_bank_text("Uberric"), None).vendor.name == "Drogasil"
