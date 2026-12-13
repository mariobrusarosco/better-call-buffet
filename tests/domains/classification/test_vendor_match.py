import pytest

from app.domains.classification.clean_text import clean_bank_text
from app.domains.classification.understanding import RowUnderstanding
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


def row(raw, vendor_name=None):
    return RowUnderstanding(clean_bank_text(raw), vendor_name, None, None)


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
        # No alias: the reader's name matches a vendor
        ("Raia Drogasil 123", "drogasil", "Drogasil", "name"),
    ],
)
def test_matches_a_known_vendor(db, world, raw, vendor_name, expected, kind):
    match = VendorMatcher(db, world.user.id).match(row(raw, vendor_name))
    assert (match.vendor.name, match.match) == (expected, kind)


def test_proposes_a_new_vendor_by_the_readers_name(db, world):
    match = VendorMatcher(db, world.user.id).match(row("Nutricar Loja 3", "Nutricar"))
    assert (match.vendor, match.proposed_name, match.match) == (None, "Nutricar", "new")


def test_short_texts_do_not_match_by_being_cut(db, world):
    match = VendorMatcher(db, world.user.id).match(row("Ube", None))
    assert match.match is None


@pytest.mark.parametrize(
    "raw",
    [
        'IOF de "Uber do Brasil"',
        "Transferência enviada pelo Pix Joana Teste - •••.123.456-••",
    ],
)
def test_fees_and_people_have_no_vendor(db, world, raw):
    match = VendorMatcher(db, world.user.id).match(row(raw, "Uber"))
    assert match.match is None


def test_another_users_aliases_are_ignored(db, world):
    other = make_world(db, "vendor-match-other@example.test")
    theirs = Vendor(user_id=other.user.id, name="Zelo")
    db.add(theirs)
    db.flush()
    db.add(VendorAlias(user_id=other.user.id, vendor_id=theirs.id, alias="zelo net"))
    db.flush()

    match = VendorMatcher(db, world.user.id).match(row("Zelo Net", "Zelo"))
    assert (match.vendor, match.match) == (None, "new")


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
    assert matcher.match(row("Uberri", None)).match is None
    assert matcher.match(row("Uberric", None)).vendor.name == "Drogasil"
