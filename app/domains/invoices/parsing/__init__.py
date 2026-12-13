"""Bank-agnostic credit-card invoice parsing.

The parser reads generic patterns instead of one layout per bank:

- ``tokens``: money and dates in any common format (1.234,56 / 1,234.56,
  -R$ 5,00 / 5,00- / (5.00) / 5,00 C, 12/10, 10/12/26, 12 OUT, Oct 12).
- ``locales``: words per language (months, summary labels, section headers,
  refund/fee/payment words, category hints). Add a language there.
- ``rules``: summary fields and "date, description, amount" rows, including
  two-column layouts and future-installment sections.
- ``classify``: kind (purchase, refund, payment, fee...), movement type,
  installments, card digits and a category suggestion that prefers the
  user's own tags.
- ``reconcile``: checks the rows against the declared total.
- ``pipeline``: rules first; AI only when the rules cannot explain the total.
"""

from .extraction import ExtractedDocument, InvoiceParsingError, extract_pdf
from .locales import SUPPORTED_LANGUAGES, detect_language
from .pipeline import AIInvoiceParser, parse_ai_payload, parse_invoice
from .rules import parse_with_rules

__all__ = [
    "AIInvoiceParser",
    "ExtractedDocument",
    "InvoiceParsingError",
    "SUPPORTED_LANGUAGES",
    "detect_language",
    "extract_pdf",
    "parse_ai_payload",
    "parse_invoice",
    "parse_with_rules",
]
