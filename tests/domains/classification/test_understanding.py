"""Reading rows: text rules, the shared cache, the AI and the keyword fallback."""

import asyncio

import pytest

from app.core.ai.models.responses import RowReading, RowUnderstandingResponse
from app.domains.classification.models import RowKnowledge
from app.domains.classification.taxonomy import TAXONOMY_VERSION
from app.domains.classification.understanding import RowReader, knowledge_key
from tests.domains.sample_world import close_session, open_session


@pytest.fixture
def db():
    connection, outer, session = open_session()
    # The cache is shared by every user: start from an empty one (rolled back)
    session.query(RowKnowledge).delete()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


class FakeAI:
    def __init__(self, answers=None, success=True):
        self.answers = answers or {}
        self.success = success
        self.calls = []

    async def understand_rows(self, rows, type_list, model=None):
        self.calls.append(list(rows))
        readings = [
            RowReading(index=i, vendor_name=name, type_key=key)
            for i, row in enumerate(rows)
            for name, key in [self.answers.get(row, (None, None))]
        ]
        return RowUnderstandingResponse(
            provider="fake",
            model="fake-1",
            success=self.success,
            readings=readings if self.success else [],
            error=None if self.success else "down",
        )


def read(db, descriptions, ai=None, ai_enabled=True):
    return asyncio.run(RowReader(db, ai, ai_enabled).read(descriptions))


def test_text_rules_need_no_ai(db):
    ai = FakeAI()
    rows = read(
        db,
        [
            'IOF de "Cloudflare"',
            "Aplicação RDB",
            "Transferência enviada pelo Pix Joana Teste - •••.123.456-••",
            "Transfer to Emergency Reserve",
        ],
        ai,
    )
    assert [(r.type_key, r.source) for r in rows] == [
        ("bank_fees", "text"),
        ("investment", "text"),
        ("sent_to_person", "text"),
        ("own_transfer", "text"),
    ]
    assert ai.calls == []


def test_ai_reads_each_new_text_once_and_the_cache_remembers(db):
    ai = FakeAI({"uber do brasi": ("Uber", "ride_hailing")})

    first = read(db, ["Paypal *Uber do Brasi", "PAYPAL *UBER DO BRASI"], ai)
    again = read(db, ["Paypal *Uber do Brasi"], ai)

    assert ai.calls == [["uber do brasi"]]
    assert [(r.vendor_name, r.type_key, r.source) for r in first] == [
        ("Uber", "ride_hailing", "ai"),
        ("Uber", "ride_hailing", "ai"),
    ]
    assert (again[0].type_key, again[0].source) == ("ride_hailing", "cache")
    assert first[0].cleaned.payment_method == "paypal"


def test_unknown_type_keys_from_the_ai_are_dropped(db):
    ai = FakeAI({"zelo net": ("Zelo", "teleportation")})
    [row] = read(db, ["Zelo Net"], ai)
    assert (row.vendor_name, row.type_key) == ("Zelo", None)


def test_readings_from_an_old_type_list_are_read_again(db):
    db.add(
        RowKnowledge(
            key=knowledge_key("nutricar"),
            clean_text="nutricar",
            vendor_name="Nutricar",
            type_key="supermarket",
            taxonomy_version=TAXONOMY_VERSION - 1,
            model="old",
        )
    )
    db.flush()
    ai = FakeAI({"nutricar": ("Nutricar", "convenience_store")})

    [row] = read(db, ["Nutricar"], ai)

    assert ai.calls == [["nutricar"]]
    assert row.type_key == "convenience_store"


@pytest.mark.parametrize(
    "ai_enabled, ai", [(False, None), (True, FakeAI(success=False))]
)
def test_keywords_when_ai_is_off_or_fails(db, ai_enabled, ai):
    rows = read(db, ["Drogaria Exemplo", "Xpto Qwerty"], ai, ai_enabled)
    assert rows[0].source == "keywords"
    assert rows[0].type_key is not None
    assert (rows[1].type_key, rows[1].source) == (None, None)
    assert rows[1].vendor_name == "Xpto Qwerty"


def test_person_rows_never_reach_the_ai_or_the_cache(db):
    ai = FakeAI()
    read(db, ["Transferência recebida pelo Pix Joao Exemplo - •••.654.321-••"], ai)
    assert ai.calls == []
    assert db.query(RowKnowledge).count() == 0


def test_the_word_null_is_no_vendor(db):
    ai = FakeAI({"grpqa": ("null", None), "free visa": ("None", None)})
    grpqa, visa = read(db, ["Pagamento de boleto efetuado GRPQA", "Free Visa"], ai)
    # No name from the AI: the row's own text stands in, never "null"
    assert grpqa.vendor_name == "Grpqa"
    assert visa.vendor_name == "Free Visa"
    cached = db.get(RowKnowledge, knowledge_key("grpqa"))
    assert cached.vendor_name is None
