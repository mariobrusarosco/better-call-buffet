"""Read the text of every PDF page."""

import io
from dataclasses import dataclass, field
from typing import List

import pdfplumber


class InvoiceParsingError(ValueError):
    """The invoice could not be understood well enough to import it."""


@dataclass
class ExtractedDocument:
    pages: List[str]
    warnings: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.pages)

    @property
    def labelled_text(self) -> str:
        """Page-labelled text, so the AI knows where each page starts."""
        return "\n".join(
            f"=== PAGE {number} ===\n{page}"
            for number, page in enumerate(self.pages, 1)
        )

    @classmethod
    def from_text(cls, *pages: str) -> "ExtractedDocument":
        return cls(list(pages))


def extract_pdf(content: bytes) -> ExtractedDocument:
    """Text of each page. Unreadable pages become warnings, not failures."""
    try:
        pdf = pdfplumber.open(io.BytesIO(content))
    except Exception as exc:
        raise InvoiceParsingError("Could not open the PDF file.") from exc

    pages: List[str] = []
    warnings: List[str] = []
    with pdf:
        for number, page in enumerate(pdf.pages, 1):
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
                warnings.append(f"Page {number} could not be read and was skipped.")
            else:
                if not text.strip() and (page.images or page.chars):
                    warnings.append(
                        f"Page {number} has no text layer (scanned image?) "
                        "and was skipped."
                    )
            pages.append(text)

    if not any(page.strip() for page in pages):
        raise InvoiceParsingError(
            "The PDF has no readable text. A text-based PDF (not a scan) is required."
        )
    return ExtractedDocument(pages, warnings)
