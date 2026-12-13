"""Bank texts as banks print them. Names, documents and accounts are made up."""

import pytest

from app.domains.classification.clean_text import clean_bank_text, fold


@pytest.mark.parametrize(
    "raw, text, fields",
    [
        # How it was paid is removed, and kept apart
        ("Paypal *Uber", "uber", {"payment_method": "paypal"}),
        ("Paypal *Uber do Brasi", "uber do brasi", {"payment_method": "paypal"}),
        ("Paypal*Paypal *Uber", "uber", {"payment_method": "paypal"}),
        ("Pg *Calvin Klein", "calvin klein", {"payment_method": "pagseguro"}),
        ("Dl *Uberrides", "uberrides", {"payment_method": "dlocal"}),
        ("Dl*Uberrides", "uberrides", {"payment_method": "dlocal"}),
        # Prefixes that name the business stay
        ("Openai *Chatgpt Subscr", "openai chatgpt subscr", {}),
        ("Anthropic* Claude Sub", "anthropic claude sub", {}),
        ("Estadao *Estadao", "estadao", {}),
        # A delivery app names the restaurant: the app is the vendor
        (
            "Ifd*Churrascaria do Bo",
            "ifood",
            {"vendor_hint": "iFood", "seller": "Churrascaria do Bo"},
        ),
        # A refund reads as the purchase it refunds
        ("Estorno Paypal *Uber", "uber", {"payment_method": "paypal"}),
        (
            "Estorno de Amazonmktplc*Lojax",
            "amazon lojax",
            {"marketplace": "Amazon", "seller": "Lojax"},
        ),
        ("Reembolso - Netflix.Com", "netflix com", {}),
        # A word that only starts like one is not a refund
        ("Estornos Teste Ltda", "estornos teste ltda", {}),
        # Marketplaces: who sold it, and on which marketplace
        (
            "Amazonmktplc*Ambientes - Parcela 12/12",
            "amazon ambientes",
            {"marketplace": "Amazon", "seller": "Ambientes", "installment": (12, 12)},
        ),
        (
            "Mercadolivre*Mercadol",
            "mercado livre",
            {"marketplace": "Mercado Livre", "seller": None},
        ),
        (
            "Mercadolivre*Lojaxyz",
            "mercado livre lojaxyz",
            {"marketplace": "Mercado Livre", "seller": "Lojaxyz"},
        ),
        # Installments, case and accents don't change the business
        ("Odontologia Magalhães - Parcela 3/10", "odontologia magalhaes", {}),
        ("ODONTOLOGIA MAGALHAES", "odontologia magalhaes", {}),
        ("Tokstok - Parcela 1/10", "tokstok", {"installment": (1, 10)}),
    ],
)
def test_business_texts(raw, text, fields):
    cleaned = clean_bank_text(raw)
    assert cleaned.text == text
    assert cleaned.counterparty == "business"
    for name, value in fields.items():
        assert getattr(cleaned, name) == value, name


@pytest.mark.parametrize(
    "raw, about",
    [
        ('IOF de "Cloudflare"', "cloudflare"),
        ('IOF de "Paypal *Freecodecam"', "freecodecam"),
        ("IOF de volta de Openai *Chatgpt Subscr", "openai chatgpt subscr"),
    ],
)
def test_a_fee_keeps_what_it_is_about(raw, about):
    cleaned = clean_bank_text(raw)
    assert (cleaned.special, cleaned.fee_for, cleaned.text) == ("fee", about, "iof")


@pytest.mark.parametrize(
    "raw, special, name, counterparty",
    [
        (
            "Transferência enviada pelo Pix Joana Teste Silva - •••.123.456-••",
            "transfer_out",
            "joana teste silva",
            "person",
        ),
        (
            "Transferência recebida pelo Pix JOAO EXEMPLO SOUZA - •••.654.321-•• "
            "- BANCO EXEMPLO S.A. (0000) Agência: 1 Conta: 1-0",
            "transfer_in",
            "joao exemplo souza",
            "person",
        ),
        (
            "Transferência enviada pelo Pix DROGARIA EXEMPLO LTDA "
            "(Transferência enviada)",
            "transfer_out",
            "drogaria exemplo ltda",
            "business",
        ),
        (
            "Transferência Recebida EXEMPLO TECNOLOGIA - 12.345.678 /0001-90 "
            "- BANCO EXEMPLO S.A. (0000)",
            "transfer_in",
            "exemplo tecnologia",
            "business",
        ),
        ("Transfer to Emergency Reserve", "transfer_out", "emergency reserve", None),
    ],
)
def test_transfers_say_who_and_which_way(raw, special, name, counterparty):
    cleaned = clean_bank_text(raw)
    assert (cleaned.special, cleaned.text, cleaned.counterparty) == (
        special,
        name,
        counterparty,
    )


def test_boletos_name_who_was_paid():
    cleaned = clean_bank_text("Pagamento de boleto efetuado CONDOMINIO EDIFICIO X")
    assert (cleaned.text, cleaned.payment_method) == ("condominio edificio x", "boleto")


@pytest.mark.parametrize(
    "raw, special",
    [
        ("Aplicação RDB", "investment"),
        ("Resgate RDB", "investment"),
        ("Pagamento de fatura", "card_bill_payment"),
        ("Pagamento recebido", "card_bill_payment"),
    ],
)
def test_not_spending(raw, special):
    assert clean_bank_text(raw).special == special


def test_fold_drops_case_accents_and_punctuation():
    assert fold("  Café   São-João *Ltda. ") == "cafe sao joao ltda"
