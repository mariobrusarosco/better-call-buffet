"""Compare bank texts without caring about case, accents or punctuation."""

import re
import unicodedata


def fold(text: str) -> str:
    """Lowercase, no accents, words separated by single spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^0-9a-zA-Z]+", " ", text.lower())
    return " ".join(text.split())
