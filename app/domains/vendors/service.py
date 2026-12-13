from typing import List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.error_handlers import NotFoundError, ValidationError
from app.core.logging_config import get_logger
from app.domains.categories.repository import CategoryRepository
from app.domains.vendors.models import Vendor, VendorAlias
from app.domains.vendors.repository import VendorRepository
from app.domains.vendors.schemas import (
    VendorCreate,
    VendorFilters,
    VendorListMeta,
    VendorListResponse,
    VendorUpdate,
    VendorUsageResponse,
)

logger = get_logger(__name__)


class VendorService:
    def __init__(self, db: Session):
        self.db = db
        self.repository = VendorRepository(db)

    def create_vendor(self, vendor_data: VendorCreate, user_id: UUID) -> Vendor:
        # Check for duplicates
        if self.repository.get_by_name(vendor_data.name, user_id):
            raise ValidationError(
                message=f"Vendor with name '{vendor_data.name}' already exists.",
                error_code="VENDOR_ALREADY_EXISTS",
            )

        vendor = Vendor(
            name=vendor_data.name,
            logo_url=vendor_data.logo_url,
            website=vendor_data.website,
            user_id=user_id,
        )
        return self.repository.create(vendor)

    def get_vendor(self, vendor_id: UUID, user_id: UUID) -> Vendor:
        vendor = self.repository.get_by_id(vendor_id, user_id)
        if not vendor:
            raise NotFoundError(
                message=f"Vendor with ID {vendor_id} not found",
                error_code="VENDOR_NOT_FOUND",
            )
        return vendor

    def update_vendor(
        self, vendor_id: UUID, vendor_data: VendorUpdate, user_id: UUID
    ) -> Vendor:
        vendor = self.get_vendor(vendor_id, user_id)

        # Check name uniqueness if name is changing
        if (
            vendor_data.name
            and vendor_data.name != vendor.name
            and self.repository.get_by_name(vendor_data.name, user_id)
        ):
            raise ValidationError(
                message=f"Vendor with name '{vendor_data.name}' already exists.",
                error_code="VENDOR_ALREADY_EXISTS",
            )

        update_data = vendor_data.model_dump(exclude_unset=True)
        if update_data.get("usual_category_id") and not CategoryRepository(
            self.db
        ).get_category(update_data["usual_category_id"], user_id):
            raise NotFoundError(
                message="Category not found", error_code="CATEGORY_NOT_FOUND"
            )
        for key, value in update_data.items():
            setattr(vendor, key, value)
        # Autopilot fills rows with the usual category: no category, no autopilot
        if vendor.usual_category_id is None:
            if update_data.get("autopilot"):
                raise ValidationError(
                    message="Pick a usual category before turning on autopilot",
                    error_code="AUTOPILOT_NEEDS_CATEGORY",
                )
            vendor.autopilot = False

        return self.repository.update(vendor)

    def list_aliases(self, vendor_id: UUID, user_id: UUID) -> List[VendorAlias]:
        self.get_vendor(vendor_id, user_id)
        return (
            self.db.query(VendorAlias)
            .filter(VendorAlias.vendor_id == vendor_id, VendorAlias.user_id == user_id)
            .order_by(VendorAlias.alias)
            .all()
        )

    def delete_alias(self, vendor_id: UUID, alias_id: UUID, user_id: UUID) -> None:
        """Forget a bank text, e.g. one matched to the wrong vendor."""
        alias = (
            self.db.query(VendorAlias)
            .filter(
                VendorAlias.id == alias_id,
                VendorAlias.vendor_id == vendor_id,
                VendorAlias.user_id == user_id,
            )
            .first()
        )
        if not alias:
            raise NotFoundError(message="Alias not found", error_code="ALIAS_NOT_FOUND")
        self.db.delete(alias)
        self.db.commit()

    def delete_vendor(self, vendor_id: UUID, user_id: UUID) -> None:
        vendor = self.get_vendor(vendor_id, user_id)
        # TODO: Add check for linked subscriptions/transactions when those features exist
        self.repository.delete(vendor)

    def get_vendors(
        self, user_id: UUID, filters: Optional[VendorFilters] = None
    ) -> VendorListResponse:
        if filters is None:
            filters = VendorFilters()

        # Validate pagination
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        vendors, total_count = self.repository.get_all_with_filters(user_id, filters)

        # Calculate pagination metadata
        total_pages = (total_count + filters.per_page - 1) // filters.per_page
        has_next = filters.page < total_pages
        has_previous = filters.page > 1

        vendor_responses = [VendorUsageResponse.model_validate(v) for v in vendors]

        meta = VendorListMeta(
            total=total_count,
            page=filters.page,
            per_page=filters.per_page,
            has_next=has_next,
            has_previous=has_previous,
        )

        return VendorListResponse(data=vendor_responses, meta=meta)
