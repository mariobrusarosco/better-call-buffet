from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.error_handlers import NotFoundError, ValidationError
from app.core.logging_config import get_logger
from app.core.utils.date import add_months
from app.domains.credit_cards.schemas import CreditCardFilters
from app.domains.credit_cards.service import CreditCardService
from app.domains.installments.models import (
    Installment,
    InstallmentPlan,
    InstallmentPlanStatus,
    InstallmentStatus,
)
from app.domains.installments.repository import InstallmentRepository
from app.domains.installments.schemas import (
    InstallmentFilters,
    InstallmentPlanCreate,
    InstallmentPlanListMeta,
    InstallmentPlanListResponse,
    InstallmentPlanResponse,
    InstallmentPlanUpdate,
    InstallmentResponse,
    InstallmentUpdate,
)
from app.domains.subscriptions.schemas import (
    UpcomingPaymentResponse,
    UpcomingPaymentsListResponse,
)
from app.domains.vendors.service import VendorService

logger = get_logger(__name__)


class InstallmentService:
    def __init__(self, db: Session):
        self.db = db
        self.repository = InstallmentRepository(db)
        self.vendor_service = VendorService(db)
        self.credit_card_service = CreditCardService(db)

    def create_plan(
        self, plan_data: InstallmentPlanCreate, user_id: UUID
    ) -> InstallmentPlan:
        """
        Atomically creates an Installment Plan and all its projected Installments.
        """
        # 1. Validate Ownership
        if plan_data.vendor_id:
            self.vendor_service.get_vendor(plan_data.vendor_id, user_id)

        if plan_data.credit_card_id:
            self._ensure_credit_card_owned(plan_data.credit_card_id, user_id)

        self._check_category(plan_data.category_id, user_id)

        # 2. Create the Plan record
        plan = InstallmentPlan(
            user_id=user_id,
            name=plan_data.name,
            description=plan_data.description,
            total_amount=plan_data.total_amount,
            installment_count=plan_data.installment_count,
            start_date=plan_data.start_date,
            first_competence_month=plan_data.first_competence_month,
            status=InstallmentPlanStatus.active,
            vendor_id=plan_data.vendor_id,
            credit_card_id=plan_data.credit_card_id,
            category_id=plan_data.category_id,
        )

        created_plan = self.repository.create_plan(plan)

        # 3. Generate Installments
        installments = self._generate_installments(created_plan)
        self.repository.create_installments_bulk(installments)

        # Refresh to include the relationship
        return self.repository.get_plan_by_id(created_plan.id, user_id)

    def _generate_installments(self, plan: InstallmentPlan) -> List[Installment]:
        """
        Math engine to split the total amount and generate dates.
        Handles rounding remainders by adding the difference to the last installment.
        """
        installments = []
        count = plan.installment_count
        total = Decimal(str(plan.total_amount))

        # Calculate base amount (truncated to 2 decimal places)
        base_amount = (total / count).quantize(Decimal("0.01"), rounding="ROUND_DOWN")

        # Calculate remainder
        remainder = total - (base_amount * count)

        for i in range(1, count + 1):
            installment_amount = base_amount
            # Add remainder to the last installment
            if i == count:
                installment_amount += remainder

            # Date rollover logic: Each installment is 1 month after the previous
            # Starting from the purchase month (Installment 1 is usually in the month of purchase)
            due_date = add_months(plan.start_date, i - 1)
            # Each installment counts a month after the one before it
            first_month = cast(Optional[date], plan.first_competence_month)
            competence_month = add_months(first_month, i - 1) if first_month else None

            installment = Installment(
                plan_id=plan.id,
                number=i,
                amount=installment_amount,
                due_date=due_date,
                competence_month=competence_month,
                status=InstallmentStatus.pending,
            )
            installments.append(installment)

        return installments

    def get_plan(self, plan_id: UUID, user_id: UUID) -> InstallmentPlan:
        plan = self.repository.get_plan_by_id(plan_id, user_id)
        if not plan:
            raise NotFoundError(
                message="Installment Plan not found",
                error_code="INSTALLMENT_PLAN_NOT_FOUND",
            )
        return plan

    def get_installment(self, installment_id: UUID, user_id: UUID) -> Installment:
        installment = self.repository.get_installment_by_id(installment_id, user_id)
        if not installment:
            raise NotFoundError(
                message="Installment not found", error_code="INSTALLMENT_NOT_FOUND"
            )
        return installment

    def update_installment(
        self, installment_id: UUID, data: InstallmentUpdate, user_id: UUID
    ) -> Installment:
        installment = self.get_installment(installment_id, user_id)

        update_data = data.model_dump(exclude_unset=True)
        for key, value in update_data.items():
            if key == "status" and value is not None:
                setattr(installment, key, InstallmentStatus(value.value))
            else:
                setattr(installment, key, value)

        updated = self.repository.update_installment(installment)
        if "status" in update_data:
            self._sync_plan_status(cast(UUID, updated.plan_id), user_id)
        return updated

    def update_plan(
        self, plan_id: UUID, data: InstallmentPlanUpdate, user_id: UUID
    ) -> InstallmentPlan:
        plan = self.get_plan(plan_id, user_id)
        update_data = data.model_dump(exclude_unset=True)

        if update_data.get("vendor_id"):
            try:
                self.vendor_service.get_vendor(update_data["vendor_id"], user_id)
            except NotFoundError:
                raise ValidationError(
                    message=f"Vendor with ID {update_data['vendor_id']} not found.",
                    error_code="VENDOR_NOT_FOUND",
                )

        if update_data.get("credit_card_id"):
            self._ensure_credit_card_owned(update_data["credit_card_id"], user_id)

        if update_data.get("category_id"):
            self._check_category(update_data["category_id"], user_id)

        for key, value in update_data.items():
            setattr(plan, key, value)

        self.repository.update_plan(plan)
        return self.get_plan(plan_id, user_id)

    def _check_category(self, category_id: UUID, user_id: UUID) -> None:
        """The user's own expense category: installments are spending."""
        # Local import: the categories service reaches the budgets domain
        from app.domains.categories.service import CategoryService

        category = CategoryService(self.db).get_category(category_id, user_id)
        if category.kind != "expense":
            raise ValidationError(
                message="A plan's installments count in an expense category",
                error_code="PLAN_CATEGORY_EXPENSE_ONLY",
            )

    def _ensure_credit_card_owned(self, credit_card_id: UUID, user_id: UUID) -> None:
        # The lookup returns None (it doesn't raise) for a card that is missing
        # or belongs to another user, so the result must be checked.
        filters = CreditCardFilters(credit_card_id=credit_card_id)
        card = self.credit_card_service.get_user_unique_credit_card_with_filters(
            user_id, filters
        )
        if card is None:
            raise ValidationError(
                message=f"Credit card with ID {credit_card_id} not found.",
                error_code="CREDIT_CARD_NOT_FOUND",
            )

    def delete_plan(self, plan_id: UUID, user_id: UUID) -> None:
        plan = self.get_plan(plan_id, user_id)
        # SQLAlchemy Cascade handles the deletion of individual installments
        self.repository.delete_plan(plan)

    def list_plans(
        self, user_id: UUID, filters: Optional[InstallmentFilters] = None
    ) -> InstallmentPlanListResponse:
        plans, total = self.repository.get_plans_with_filters(user_id, filters)

        # Calculate pagination metadata
        per_page = filters.per_page if filters else 20
        page = filters.page if filters else 1
        total_pages = (total + per_page - 1) // per_page

        meta = InstallmentPlanListMeta(
            total=total,
            page=page,
            per_page=per_page,
            has_next=page < total_pages,
            has_previous=page > 1,
        )

        # Convert to responses (including eager relationships)
        data = [InstallmentPlanResponse.from_orm(p) for p in plans]

        return InstallmentPlanListResponse(data=data, meta=meta)

    def link_transaction(
        self, installment_id: UUID, transaction_id: UUID, user_id: UUID
    ) -> Installment:
        """
        Links a real transaction to a projected installment.

        The transaction keeps its own vendor; the plan's is never copied onto
        it.
        """
        # Local import to avoid circular dependency
        from app.domains.transactions.schemas import TransactionUpdate
        from app.domains.transactions.service import TransactionService

        transaction_service = TransactionService(self.db)

        # 1. Get and Validate Installment
        installment = self.repository.get_installment_by_id(installment_id, user_id)
        if not installment:
            raise NotFoundError(
                message="Installment not found", error_code="INSTALLMENT_NOT_FOUND"
            )

        # 2. Verify Transaction ownership
        transaction = transaction_service.get_account_transaction_by_id(
            transaction_id, user_id
        )

        # 3. Update Transaction (Link to installment, mark paid)
        update_data = TransactionUpdate(
            installment_id=installment_id,
            is_paid=True,
        )
        transaction_service.update_transaction(transaction_id, user_id, update_data)

        # 4. Update Installment Status and Sync Amount
        installment.status = InstallmentStatus.linked
        installment.transaction_id = transaction_id
        installment.amount = transaction.amount  # Sync with reality

        updated = self.repository.update_installment(installment)
        self._sync_plan_status(cast(UUID, updated.plan_id), user_id)
        return updated

    def _sync_plan_status(self, plan_id: UUID, user_id: UUID) -> None:
        """Keep a plan's status aligned with whether all its installments are linked."""
        plan = self.repository.get_plan_by_id(plan_id, user_id)
        if not plan or plan.status == InstallmentPlanStatus.cancelled:
            return

        installments = self.repository.get_installments_by_plan_id(plan_id)
        if not installments:
            return

        all_linked = all(
            item.status == InstallmentStatus.linked for item in installments
        )
        target_status = (
            InstallmentPlanStatus.finished
            if all_linked
            else InstallmentPlanStatus.active
        )
        if plan.status != target_status:
            setattr(plan, "status", target_status)
            self.repository.update_plan(plan)

    def get_upcoming_installments(
        self, user_id: UUID, start_date: date, end_date: date
    ) -> UpcomingPaymentsListResponse:
        """Projects all pending installments within a given timeframe."""
        installments = self.repository.get_pending_installments_in_range(
            user_id, start_date, end_date
        )

        projected = [
            UpcomingPaymentResponse(
                id=i.id,
                name=f"{i.plan.name} ({i.number}/{i.plan.installment_count})",
                vendor=i.plan.vendor,
                amount=float(i.amount),
                due_date=i.due_date,
                source_type="installment",
            )
            for i in installments
        ]

        return UpcomingPaymentsListResponse(data=projected, total=len(projected))
