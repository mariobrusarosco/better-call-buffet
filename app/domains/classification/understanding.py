"""Read import rows: who the business is and what type of purchase it is.

For each row, in order: the cleaned text alone (transfers, fees, investments),
the shared cache, the AI (rows never seen before, in batches), then the invoice
parser's keyword rules. Rows about a person never go to the cache or the AI.
"""

import hashlib
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Sequence, cast

import structlog
from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.domains.classification.clean_text import CleanedText, clean_bank_text, fold
from app.domains.classification.models import RowKnowledge
from app.domains.classification.taxonomy import (
    FAMILIES,
    KEYWORD_KEYS,
    TAXONOMY_VERSION,
    TYPES_BY_KEY,
)
from app.domains.invoices.parsing.classify import category_key_for

logger = structlog.get_logger(__name__)

AI_BATCH_SIZE = 50
ReadingSource = Literal["text", "cache", "ai", "keywords"]

# What the cleaned text alone says
_SPECIAL_TYPES = {
    "fee": "bank_fees",
    "investment": "investment",
    "card_bill_payment": "card_bill_payment",
}


@dataclass(frozen=True)
class RowUnderstanding:
    cleaned: CleanedText
    vendor_name: Optional[str]
    # A type or family key; null when nothing could tell
    type_key: Optional[str]
    source: Optional[ReadingSource]


@dataclass(frozen=True)
class _Reading:
    vendor_name: Optional[str]
    type_key: Optional[str]


def knowledge_key(clean_text: str) -> str:
    return hashlib.sha256(clean_text.encode("utf-8")).hexdigest()


def _type_list() -> str:
    return "\n".join(
        f"{type_.key}: {family.label_en} / {type_.label_en}"
        for family in FAMILIES
        for type_ in family.types
    )


# What an AI writes when it means "nothing"
_EMPTY_NAMES = {"", "null", "none", "n a", "unknown"}


def _vendor_name(value: Optional[str]) -> Optional[str]:
    name = (value or "").strip()[:100]
    return None if fold(name) in _EMPTY_NAMES else name


def _fallback_vendor(cleaned: CleanedText) -> Optional[str]:
    if cleaned.vendor_hint or cleaned.marketplace:
        return cleaned.vendor_hint or cleaned.marketplace
    return cleaned.display.title() if cleaned.display else None


class RowReader:
    def __init__(
        self,
        db: Session,
        ai_client: Optional[DeprecatedAIClient] = None,
        ai_enabled: bool = True,
        use_cache: bool = True,
        remember: bool = True,
        model: Optional[str] = None,
    ):
        self.db = db
        self.ai_client = ai_client if ai_enabled else None
        # None: the AI client's own model
        self.model = model
        # A replay of new AI instructions reads every text afresh (use_cache off),
        # and no replay writes what it read (remember off)
        self.use_cache = use_cache
        self.remember = remember

    async def read(self, descriptions: Sequence[str]) -> List[RowUnderstanding]:
        cleaned = [clean_bank_text(description) for description in descriptions]
        results: List[Optional[RowUnderstanding]] = [
            self._from_text(row) for row in cleaned
        ]

        # Business rows: the same text is read once, whoever imports it
        pending = {
            row.text: row
            for row, result in zip(cleaned, results)
            if result is None and row.text
        }
        known = self._cached(list(pending)) if self.use_cache else {}
        unknown = [text for text in pending if text not in known]
        read_by_ai: Dict[str, _Reading] = {}
        if unknown and self.ai_client:
            read_by_ai = await self._ask_ai(unknown)
            known.update(read_by_ai)

        for index, row in enumerate(cleaned):
            if results[index] is not None:
                continue
            reading = known.get(row.text)
            if reading:
                results[index] = RowUnderstanding(
                    cleaned=row,
                    vendor_name=reading.vendor_name or _fallback_vendor(row),
                    type_key=reading.type_key,
                    source="ai" if row.text in read_by_ai else "cache",
                )
            else:
                results[index] = self._from_keywords(row, descriptions[index])
        return [result for result in results if result is not None]

    def _from_text(self, row: CleanedText) -> Optional[RowUnderstanding]:
        """Rows the cleaned text already explains, or that must not leave here."""
        if row.special in _SPECIAL_TYPES:
            return RowUnderstanding(row, None, _SPECIAL_TYPES[row.special], "text")
        if row.special in ("transfer_in", "transfer_out"):
            outgoing = row.special == "transfer_out"
            if row.counterparty == "person":
                key = "sent_to_person" if outgoing else "received_from_person"
                return RowUnderstanding(row, None, key, "text")
            if row.counterparty is None:
                # "Transfer to Emergency Reserve": no document, an own account
                return RowUnderstanding(row, None, "own_transfer", "text")
        return None

    def _from_keywords(self, row: CleanedText, raw: str) -> RowUnderstanding:
        keyword = category_key_for(row.text) or category_key_for(
            clean_bank_text(raw).text
        )
        type_key = KEYWORD_KEYS.get(keyword) if keyword else None
        return RowUnderstanding(
            cleaned=row,
            vendor_name=_fallback_vendor(row),
            type_key=type_key,
            source="keywords" if type_key else None,
        )

    def _cached(self, texts: List[str]) -> Dict[str, _Reading]:
        if not texts:
            return {}
        rows = (
            self.db.query(RowKnowledge)
            .filter(
                RowKnowledge.key.in_([knowledge_key(text) for text in texts]),
                RowKnowledge.taxonomy_version == TAXONOMY_VERSION,
            )
            .all()
        )
        return {
            # Older entries may hold the word "null" as a name
            cast(str, row.clean_text): _Reading(
                _vendor_name(cast(Optional[str], row.vendor_name)),
                cast(Optional[str], row.type_key),
            )
            for row in rows
        }

    async def _ask_ai(self, texts: List[str]) -> Dict[str, _Reading]:
        assert self.ai_client is not None
        type_list = _type_list()
        found: Dict[str, _Reading] = {}
        for start in range(0, len(texts), AI_BATCH_SIZE):
            end = start + AI_BATCH_SIZE
            batch = texts[start:end]
            response = await self.ai_client.understand_rows(
                batch, type_list, model=self.model
            )
            if not response.success:
                logger.warning("AI could not read rows", error=response.error)
                continue
            for reading in response.readings:
                if not 0 <= reading.index < len(batch):
                    continue
                text = batch[reading.index]
                type_key = (
                    reading.type_key if reading.type_key in TYPES_BY_KEY else None
                )
                vendor_name = _vendor_name(reading.vendor_name)
                found[text] = _Reading(vendor_name, type_key)
                if not self.remember:
                    continue
                # merge: another import may have read the same text meanwhile
                self.db.merge(
                    RowKnowledge(
                        key=knowledge_key(text),
                        clean_text=text[:255],
                        vendor_name=vendor_name,
                        type_key=type_key,
                        taxonomy_version=TAXONOMY_VERSION,
                        model=response.model,
                    )
                )
        if self.remember:
            self.db.commit()
        return found
