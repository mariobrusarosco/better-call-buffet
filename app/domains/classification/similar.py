"""The user's saved transactions most like an import row (ADR 016).

Each saved transaction's description is embedded once and kept in
transaction_embeddings. Before a lookup, any of the user's transactions with
no embedding of its current description (new, or edited since) gets one, so
whatever path saved a transaction, it is found by the next import.

The search is exact: one user's transactions are few enough to compare them
all, and an approximate index could miss the one row that matters.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import List, Optional, Sequence, cast
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.domains.categories.models import Category
from app.domains.classification.models import TransactionEmbedding
from app.domains.transactions.models import Transaction
from app.domains.vendors.models import Vendor

logger = structlog.get_logger(__name__)

# Texts per embeddings request (the API takes up to 2048)
EMBED_BATCH = 500
# Similar saved transactions given to the AI with each row
NEIGHBORS = 8
TEXT_LIMIT = 500


@dataclass(frozen=True)
class SimilarRow:
    description: str
    amount: Decimal
    movement_type: str
    category: Optional[str]
    vendor: Optional[str]
    ignored: bool
    date: Optional[datetime]
    # Who the user saved it for; None is Me
    person_id: Optional[UUID]
    # Cosine distance: 0 is the same text
    distance: float


def _text(description: Optional[str]) -> str:
    return (description or "").strip()[:TEXT_LIMIT]


class SimilarTransactions:
    def __init__(
        self,
        db: Session,
        ai_client: Optional[DeprecatedAIClient],
        model: Optional[str],
        remember: bool = True,
    ):
        self.db = db
        self.ai_client = ai_client
        # None: no embeddings, so no similar rows
        self.model = model
        # False: new embeddings are only flushed (the caller rolls back)
        self.remember = remember

    async def find(
        self,
        user_id: UUID,
        texts: Sequence[str],
        exclude: Optional[Sequence[Optional[UUID]]] = None,
        k: int = NEIGHBORS,
    ) -> List[List[SimilarRow]]:
        """For each text, the user's k most similar saved transactions, nearest
        first. `exclude[i]` leaves one transaction out for text i (a replay
        must not show a row its own answer)."""
        empty: List[List[SimilarRow]] = [[] for _ in texts]
        if not texts or not self.model or not self.ai_client:
            return empty
        try:
            await self._embed_saved(user_id)
            vectors = await self._embed([_text(text) for text in texts])
        except Exception as error:
            # Still classified, only without the user's similar rows
            logger.warning("Similar transactions unavailable", error=str(error))
            return empty
        return [
            self._nearest(user_id, vector, exclude[i] if exclude else None, k)
            for i, vector in enumerate(vectors)
        ]

    async def _embed(self, texts: List[str]) -> List[List[float]]:
        assert self.ai_client is not None and self.model is not None
        vectors: List[List[float]] = []
        for start in range(0, len(texts), EMBED_BATCH):
            batch = texts[start : start + EMBED_BATCH]  # noqa: E203
            vectors += await self.ai_client.embed(batch, self.model)
        return vectors

    async def _embed_saved(self, user_id: UUID) -> None:
        """Embed the user's transactions whose embedding is missing or stale."""
        rows = (
            self.db.query(
                Transaction.id,
                Transaction.description,
                TransactionEmbedding.text,
                TransactionEmbedding.model,
            )
            .outerjoin(
                TransactionEmbedding,
                TransactionEmbedding.transaction_id == Transaction.id,
            )
            .filter(Transaction.user_id == user_id, Transaction.is_deleted.isnot(True))
            .all()
        )
        stale = [
            (transaction_id, _text(description))
            for transaction_id, description, text, model in rows
            if _text(description)
            and (text != _text(description) or model != self.model)
        ]
        if not stale:
            return
        vectors = await self._embed([text for _, text in stale])
        for (transaction_id, text), vector in zip(stale, vectors):
            self.db.merge(
                TransactionEmbedding(
                    transaction_id=transaction_id,
                    user_id=user_id,
                    text=text,
                    model=self.model,
                    embedding=vector,
                    created_at=datetime.utcnow(),
                )
            )
        if self.remember:
            self.db.commit()
        else:
            self.db.flush()
        logger.info("Embedded saved transactions", count=len(stale))

    def _nearest(
        self,
        user_id: UUID,
        vector: List[float],
        exclude: Optional[UUID],
        k: int,
    ) -> List[SimilarRow]:
        distance = TransactionEmbedding.embedding.cosine_distance(vector)
        query = (
            self.db.query(
                Transaction.description,
                Transaction.amount,
                Transaction.movement_type,
                Transaction.ignored,
                Transaction.date,
                Transaction.person_id,
                Category.name,
                Vendor.name,
                distance.label("distance"),
            )
            .join(
                TransactionEmbedding,
                TransactionEmbedding.transaction_id == Transaction.id,
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .outerjoin(Vendor, Vendor.id == Transaction.vendor_id)
            .filter(
                TransactionEmbedding.user_id == user_id,
                TransactionEmbedding.model == self.model,
                Transaction.is_deleted.isnot(True),
            )
        )
        if exclude is not None:
            query = query.filter(Transaction.id != exclude)
        return [
            SimilarRow(
                description=cast(str, description),
                amount=cast(Decimal, amount),
                movement_type=str(getattr(movement, "value", movement)),
                category=category,
                vendor=vendor,
                ignored=bool(ignored),
                date=when,
                person_id=person,
                distance=float(gap),
            )
            for (
                description,
                amount,
                movement,
                ignored,
                when,
                person,
                category,
                vendor,
                gap,
            ) in query.order_by(distance)
            .limit(k)
            .all()
        ]
