"""Save an import review: vendors, what the user taught, and the transactions.

Vendors, aliases, teaching and autopilot are written in a savepoint and
committed with the transactions, so a failed insert leaves none of them
behind. Rows are validated one by one, as bulk create does; when no row is
saved the savepoint is rolled back and nothing is kept. Events are written
afterwards: they record what happened, they are not the data.
"""

from typing import Dict, List, Optional, cast
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.error_handlers import NotFoundError, ValidationError
from app.domains.categories.repository import CategoryRepository
from app.domains.classification.models import ClassificationEvent
from app.domains.classification.schemas import (
    CreatedVendor,
    ReviewRow,
    SaveReviewRequest,
    SaveReviewResponse,
)
from app.domains.classification.text import fold
from app.domains.installments.models import Installment, InstallmentPlan
from app.domains.installments.service import InstallmentService
from app.domains.transactions.schemas import TransactionBulkIn, TransactionBulkRequest
from app.domains.transactions.service import TransactionService
from app.domains.vendors.models import Vendor, VendorAlias

_BULK_FIELDS = set(TransactionBulkIn.model_fields)


def _outcome(row: ReviewRow) -> str:
    suggested = row.suggestion.category_id if row.suggestion else None
    if suggested is None:
        return "manual"
    if row.category_id == suggested:
        return "accepted"
    return "changed" if row.category_id else "dismissed"


class ReviewService:
    def __init__(self, db: Session):
        self.db = db

    def save(self, request: SaveReviewRequest, user_id: UUID) -> SaveReviewResponse:
        vendors: Dict[UUID, Vendor] = {}
        created: List[Vendor] = []
        # Before anything is written: a bad link would leave rows saved unlinked
        self._check_installments(request, user_id)
        # Undone if no row is saved
        savepoint = self.db.begin_nested()
        vendor_ids = [
            self._resolve_vendor(row, user_id, vendors, created) for row in request.rows
        ]
        self.db.flush()

        for row, vendor_id in zip(request.rows, vendor_ids):
            if vendor_id:
                self._learn_alias(user_id, vendor_id, fold(row.description))
            self._teach(row, vendor_id, vendors, user_id)
        for vendor_id in request.autopilot_vendor_ids:
            vendor = self._vendor(vendor_id, user_id, vendors)
            if vendor.usual_category_id is None:
                raise ValidationError(
                    message=f"{vendor.name} needs a usual category for autopilot",
                    error_code="AUTOPILOT_NEEDS_CATEGORY",
                )
            vendor.autopilot = True  # type: ignore[assignment]
        self.db.flush()

        bulk = TransactionBulkRequest(
            transactions=[
                TransactionBulkIn(
                    **{
                        **row.model_dump(include=_BULK_FIELDS),
                        "vendor_id": vendor_id,
                    }
                )
                for row, vendor_id in zip(request.rows, vendor_ids)
            ]
        )
        result = TransactionService(self.db).create_transactions_bulk_with_validation(
            bulk, user_id
        )
        if result.total_successful == 0:
            # Nothing saved: forget the vendors and teaching too. A failed
            # insert has already rolled the whole session back.
            if savepoint.is_active:
                savepoint.rollback()
            return SaveReviewResponse(**result.model_dump(), created_vendors=[])
        self.db.commit()

        installments = InstallmentService(self.db)
        for row, saved in zip(request.rows, result.results):
            if row.installment_id and saved.success and saved.transaction_id:
                installments.link_transaction(
                    row.installment_id, saved.transaction_id, user_id
                )

        self._record(request, result.results, vendor_ids, user_id)
        return SaveReviewResponse(
            **result.model_dump(),
            created_vendors=[
                CreatedVendor(id=cast(UUID, v.id), name=cast(str, v.name))
                for v in created
                if self.db.get(Vendor, v.id) is not None
            ],
        )

    def _check_installments(self, request: SaveReviewRequest, user_id: UUID) -> None:
        """Each installment a row links is the user's, open, and only once."""
        ids = [row.installment_id for row in request.rows if row.installment_id]
        if not ids:
            return
        if len(set(ids)) != len(ids):
            raise ValidationError(
                message="Two rows pay the same installment",
                error_code="INSTALLMENT_LINKED_TWICE",
            )
        installments = (
            self.db.query(Installment)
            .join(InstallmentPlan, InstallmentPlan.id == Installment.plan_id)
            .filter(Installment.id.in_(ids), InstallmentPlan.user_id == user_id)
            .all()
        )
        # Open: no payment linked, even if it was marked paid by hand
        if len(installments) != len(ids) or any(i.paid_by for i in installments):
            raise ValidationError(
                message="An installment already has a payment",
                error_code="INSTALLMENT_ALREADY_PAID",
            )

    def _vendor(
        self, vendor_id: UUID, user_id: UUID, vendors: Dict[UUID, Vendor]
    ) -> Vendor:
        if vendor_id not in vendors:
            vendor = (
                self.db.query(Vendor)
                .filter(Vendor.id == vendor_id, Vendor.user_id == user_id)
                .first()
            )
            if not vendor:
                raise NotFoundError(
                    message=f"Vendor {vendor_id} not found",
                    error_code="VENDOR_NOT_FOUND",
                )
            vendors[vendor_id] = vendor
        return vendors[vendor_id]

    def _resolve_vendor(
        self,
        row: ReviewRow,
        user_id: UUID,
        vendors: Dict[UUID, Vendor],
        created: List[Vendor],
    ) -> Optional[UUID]:
        if not row.vendor:
            return None
        if row.vendor.id:
            return cast(UUID, self._vendor(row.vendor.id, user_id, vendors).id)
        name = (row.vendor.new_name or "").strip()
        # The same new name on several rows, or a vendor that exists already
        for known in vendors.values():
            if fold(cast(str, known.name)) == fold(name):
                return cast(UUID, known.id)
        vendor: Optional[Vendor] = (
            self.db.query(Vendor)
            .filter(Vendor.user_id == user_id, func.lower(Vendor.name) == name.lower())
            .first()
        )
        if vendor is None:
            vendor = Vendor(user_id=user_id, name=name)
            self.db.add(vendor)
            self.db.flush()
            created.append(vendor)
        vendors[cast(UUID, vendor.id)] = vendor
        return cast(UUID, vendor.id)

    def _learn_alias(self, user_id: UUID, vendor_id: UUID, alias: str) -> None:
        if not alias:
            return
        existing = (
            self.db.query(VendorAlias)
            .filter(VendorAlias.user_id == user_id, VendorAlias.alias == alias)
            .first()
        )
        if existing:
            # The user just said this text is this vendor
            existing.vendor_id = vendor_id  # type: ignore[assignment]
        else:
            self.db.add(
                VendorAlias(user_id=user_id, vendor_id=vendor_id, alias=alias[:255])
            )
        self.db.flush()

    def _teach(
        self,
        row: ReviewRow,
        vendor_id: Optional[UUID],
        vendors: Dict[UUID, Vendor],
        user_id: UUID,
    ) -> None:
        if not row.teach or row.teach == "once" or not row.category_id:
            return
        if row.teach == "vendor":
            if not vendor_id:
                raise ValidationError(
                    message="Pick a vendor to teach its usual category",
                    error_code="TEACH_NEEDS_VENDOR",
                )
            if not CategoryRepository(self.db).get_category(row.category_id, user_id):
                raise NotFoundError(
                    message="Category not found", error_code="CATEGORY_NOT_FOUND"
                )
            vendor = vendors[vendor_id]
            vendor.usual_category_id = row.category_id  # type: ignore[assignment]

    def _record(self, request, results, vendor_ids, user_id: UUID) -> None:
        for row, result, vendor_id in zip(request.rows, results, vendor_ids):
            if not result.success or result.already_exists:
                continue
            suggestion = row.suggestion
            self.db.add(
                ClassificationEvent(
                    user_id=user_id,
                    transaction_id=result.transaction_id,
                    import_kind=request.import_ref.kind,
                    import_id=request.import_ref.id,
                    vendor_id=vendor_id,
                    suggested_category_id=(
                        suggestion.category_id if suggestion else None
                    ),
                    final_category_id=row.category_id,
                    source=suggestion.source if suggestion else None,
                    confidence=suggestion.confidence if suggestion else None,
                    outcome=_outcome(row),
                )
            )
        self.db.commit()
