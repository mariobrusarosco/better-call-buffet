"""Text helpers shared by the invoice parser."""

import re
import unicodedata
from functools import lru_cache

_SPACES = re.compile(r"\s+")
# Characters PDFs use in place of a plain hyphen-minus.
_DASHES = str.maketrans({"−": "-", "–": "-", "—": "-"})


@lru_cache(maxsize=4096)
def _fold_char(char: str) -> str:
    decomposed = unicodedata.normalize("NFKD", char)
    base = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    if len(base) == 1:
        return base
    lowered = char.lower()
    return lowered if len(lowered) == 1 else " "


def fold(text: str) -> str:
    """Lowercase and strip accents, keeping every character at the same index.

    Matching runs on the folded text; the same spans then slice the original
    text, so descriptions keep their original spelling.
    """
    return "".join(_fold_char(char) for char in text)


def clean_line(line: str) -> str:
    """Normalize dashes and whitespace the way PDF extraction varies them."""
    return _SPACES.sub(" ", line.translate(_DASHES)).strip()


def phrase_pattern(phrase: str) -> str:
    """A literal phrase whose spaces also match `*`, `.`, `/`, `_` and `-` runs.

    "uber eats" matches "UBER EATS", "UBEREATS" and "UBER *EATS".
    """
    words = [re.escape(word) for word in phrase.split()]
    return r"[\s*./_-]*".join(words)
