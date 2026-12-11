from typing import Literal

# What an invoice row represents. The movement type stored on a transaction is
# derived from it: purchases, fees, interest and taxes are expenses; refunds,
# cashback and other credits are income; payments of a previous invoice are
# transfers and are kept apart from the invoice's own rows.
InvoiceRowKind = Literal[
    "purchase",
    "refund",
    "cashback",
    "payment",
    "fee",
    "interest",
    "tax",
    "credit",
]

# Where a suggested category came from.
CategorySource = Literal["user_tag", "rule", "ai"]

# Languages the parser has lexicons and AI prompts for. "auto" detects one.
InvoiceLanguage = Literal["auto", "pt", "en"]
