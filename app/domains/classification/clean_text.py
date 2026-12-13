"""Turn a bank text into what it says, before anything is looked up.

"Paypal *Uber do Brasi - Parcela 2/10" and "PAYPAL *UBER" are the same
business: the cleaned text drops how it was paid, the installment and case and
accents, so both look up the same vendor and the same cached reading.

Prefixes mean different things, so they are handled apart:

- How it was paid ("Paypal *", "Pg *", "Dl *"): removed, kept as payment method.
- Who sold it on a marketplace ("AmazonMktplc*Loja", "Mercadolivre*Loja"):
  split into marketplace and seller.
- A delivery app that names the restaurant ("Ifd*Churrascaria"): the app is the
  vendor, the restaurant is the seller.
- A fee about another purchase ('IOF de "Cloudflare"'): a fee; the purchase
  it is about is kept apart.
- Pix, transfers, boletos, investments: what moved and to whom.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, Optional, Tuple

Special = Literal[
    "fee", "transfer_in", "transfer_out", "investment", "card_bill_payment"
]
Counterparty = Literal["business", "person"]


@dataclass(frozen=True)
class CleanedText:
    # Folded (lowercase, no accents, no punctuation): what lookups use
    text: str
    # The same words with their case, to propose a vendor name
    display: str
    payment_method: Optional[str] = None
    marketplace: Optional[str] = None
    seller: Optional[str] = None
    # A vendor the prefix names ("Ifd*" is iFood)
    vendor_hint: Optional[str] = None
    special: Optional[Special] = None
    counterparty: Optional[Counterparty] = None
    # What a fee is about ('IOF de "Cloudflare"' is about "cloudflare")
    fee_for: Optional[str] = None
    installment: Optional[Tuple[int, int]] = None


# Prefix (folded, without "*") -> payment method. Removed from the text.
PAYMENT_PREFIXES = {
    "paypal": "paypal",
    "pp": "paypal",
    "pg": "pagseguro",
    "pagseguro": "pagseguro",
    "dl": "dlocal",
    "ebanx": "ebanx",
    "mp": "mercadopago",
    "mercadopago": "mercadopago",
}
# Prefix -> marketplace. What follows is the seller.
MARKETPLACE_PREFIXES = {
    "amazonmktplc": "Amazon",
    "amazon br": "Amazon",
    "mercadolivre": "Mercado Livre",
}
# Prefix -> the vendor it names. What follows is the seller.
VENDOR_PREFIXES = {"ifd": "iFood"}

_INSTALLMENT = re.compile(
    r"\s*-?\s*\bparc(?:ela)?s?\.?\s*(\d{1,2})\s*(?:/|de)\s*(\d{1,2})\s*$", re.I
)
# A refund names what it refunds: it reads as that purchase
_REFUND = re.compile(r"^\s*(?:estorno|reembolso|refund)\b\s*(?:de\s+|-\s*)?(.+)$", re.I)
_FEE = re.compile(r'^\s*iof\s+de\s+(?:volta\s+de\s+)?"?(.+?)"?\s*$', re.I)
_PIX = re.compile(
    r"^\s*transfer[eê]ncia\s+(enviada|recebida)(?:\s+pelo\s+pix)?\s+(.+)$", re.I
)
_TRANSFER_EN = re.compile(r"^\s*transfer\s+(to|from)\s+(.+)$", re.I)
_BOLETO = re.compile(r"^\s*pagamento\s+de\s+boleto\s+efetuado\s+(.+)$", re.I)
_INVESTMENT = re.compile(r"^\s*(aplica[cç][aã]o|resgate)\b", re.I)
_CARD_BILL = re.compile(
    r"^\s*(pagamento\s+(de\s+)?fatura|pagamento\s+recebido|pgto\s+fatura)\b", re.I
)
# A CPF masked by the bank: •••.123.456-••
_MASKED_CPF = re.compile(r"[•*]{3}\.\d{3}\.\d{3}-[•*]{2}")
# A CNPJ, whole or cut after the root: 12.345.678/0001-90 or 12.345.678
_CNPJ = re.compile(r"\b\d{2}\.\d{3}\.\d{3}(?:\s*/\s*\d{4}-\d{2})?\b")
_COMPANY_WORDS = re.compile(
    r"\b(ltda|s\.?\s?a\.?|eireli|me|epp|mei|comercio|servicos|agencia|\.com)\b",
    re.I,
)


def fold(text: str) -> str:
    """Lowercase, no accents, words separated by single spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^0-9a-zA-Z]+", " ", text.lower())
    return " ".join(text.split())


def _tidy(text: str) -> str:
    """Case kept; "*" and repeated spaces gone."""
    return " ".join(text.replace("*", " ").split()).strip(" -")


def _cleaned(display: str, **fields) -> CleanedText:
    display = _tidy(display)
    return CleanedText(text=fold(display), display=display, **fields)


def _split_prefix(text: str) -> Tuple[Optional[str], str]:
    """ "Paypal *Uber" -> ("paypal", "Uber"). No "*": (None, text)."""
    head, star, rest = text.partition("*")
    if not star:
        return None, text
    return fold(head), rest.strip()


def _counterparty(text: str) -> Tuple[str, Counterparty]:
    """The name in a Pix or transfer text, and whether it is a person.

    Banks mask a person's CPF and print a company's CNPJ; company names carry
    words like LTDA.
    """
    name = re.split(r"\s+-\s+|\s*\(", text, maxsplit=1)[0]
    if _MASKED_CPF.search(text) and not _COMPANY_WORDS.search(name):
        return name, "person"
    if _CNPJ.search(text) or _COMPANY_WORDS.search(name):
        return name, "business"
    return name, "person"


def clean_bank_text(raw: str) -> CleanedText:
    text = raw.strip()

    installment = None
    match = _INSTALLMENT.search(text)
    if match:
        installment = (int(match.group(1)), int(match.group(2)))
        text = text[: match.start()]

    refund = _REFUND.match(text)
    if refund:
        return clean_bank_text(refund.group(1))

    fee = _FEE.match(text)
    if fee:
        about = clean_bank_text(fee.group(1))
        return _cleaned(
            "IOF", special="fee", fee_for=about.text, installment=installment
        )

    if _CARD_BILL.match(text):
        return _cleaned(text, special="card_bill_payment")
    if _INVESTMENT.match(text):
        return _cleaned(text, special="investment")

    pix = _PIX.match(text)
    if pix:
        direction = "transfer_out" if fold(pix.group(1)) == "enviada" else "transfer_in"
        name, counterparty = _counterparty(pix.group(2))
        return _cleaned(
            name,
            special=direction,
            counterparty=counterparty,
            payment_method="pix" if "pix" in fold(text) else None,
        )
    transfer = _TRANSFER_EN.match(text)
    if transfer:
        direction = "transfer_out" if fold(transfer.group(1)) == "to" else "transfer_in"
        return _cleaned(transfer.group(2), special=direction)

    boleto = _BOLETO.match(text)
    if boleto:
        return _cleaned(
            boleto.group(1),
            payment_method="boleto",
            counterparty="business",
            installment=installment,
        )

    payment_method = None
    # "Paypal*Paypal *Uber": a payment prefix can repeat
    while True:
        prefix, rest = _split_prefix(text)
        if prefix not in PAYMENT_PREFIXES:
            break
        payment_method = PAYMENT_PREFIXES[prefix]
        text = rest

    prefix, rest = _split_prefix(text)
    if prefix in MARKETPLACE_PREFIXES:
        marketplace = MARKETPLACE_PREFIXES[prefix]
        seller = _tidy(rest)
        # "Mercadolivre*Mercadol": the marketplace sold it itself
        if fold(seller) and fold(marketplace).replace(" ", "").startswith(
            fold(seller).replace(" ", "")
        ):
            seller = ""
        return _cleaned(
            f"{marketplace} {seller}",
            payment_method=payment_method,
            marketplace=marketplace,
            seller=seller or None,
            counterparty="business",
            installment=installment,
        )
    if prefix in VENDOR_PREFIXES:
        vendor = VENDOR_PREFIXES[prefix]
        return _cleaned(
            vendor,
            payment_method=payment_method,
            vendor_hint=vendor,
            seller=_tidy(rest) or None,
            counterparty="business",
            installment=installment,
        )
    # "Estadao *Estadao": the same word on both sides of the "*"
    if prefix and fold(rest).startswith(prefix):
        text = rest

    return _cleaned(
        text,
        payment_method=payment_method,
        counterparty="business",
        installment=installment,
    )
