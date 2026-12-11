from typing import List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.accounts.models import Account
from app.domains.credit_cards.models import CreditCard
from app.domains.credit_cards.repository import CreditCardRepository
from app.domains.credit_cards.schemas import (
    CreditCardFilters,
    CreditCardIn,
    CreditCardUpdate,
)


class AccountNotFoundError(Exception):
    pass


class AccountAccessDeniedError(Exception):
    pass


class CreditCardNotFoundError(Exception):
    pass


class CreditCardAccessDeniedError(Exception):
    pass


class CreditCardNameConflictError(Exception):
    pass


class CreditCardService:
    def __init__(self, db: Session):
        self.db = db
        self.repository = CreditCardRepository(db)

    def get_user_unique_credit_card_with_filters(
        self, user_id: UUID, filters: Optional[CreditCardFilters] = None
    ) -> Optional[CreditCard]:
        if filters is None:
            filters = CreditCardFilters(
                is_deleted=False
            )  # Don't show deleted by default

        return self.repository.get_user_unique_credit_card_with_filters(
            user_id, filters
        )

    def get_user_credit_cards_filtered(
        self, user_id: UUID, filters: Optional[CreditCardFilters] = None
    ) -> List[CreditCard]:
        # Set default filters if none provided
        if filters is None:
            filters = CreditCardFilters(
                is_deleted=False
            )  # Don't show deleted by default

        return self.repository.get_user_credit_cards_with_filters(user_id, filters)

    def create_credit_card(
        self, credit_card_data: CreditCardIn, user_id: UUID
    ) -> CreditCard:
        account = (
            self.db.query(Account)
            .filter(Account.id == credit_card_data.account_id)
            .first()
        )
        if not account:
            raise AccountNotFoundError(
                f"Account {credit_card_data.account_id} not found"
            )

        if str(account.user_id) != str(user_id):
            raise AccountAccessDeniedError(
                f"User {user_id} does not own account {credit_card_data.account_id}"
            )

        # Create credit card with all required fields including derived ones
        credit_card_dict = credit_card_data.model_dump()
        credit_card_dict.update({"broker_id": account.broker_id, "user_id": user_id})
        credit_card = CreditCard(**credit_card_dict)

        self.db.add(credit_card)
        self.db.commit()
        self.db.refresh(credit_card)

        return credit_card

    def update_credit_card(
        self, credit_card_id: UUID, update_data: CreditCardUpdate, user_id: UUID
    ) -> CreditCard:
        credit_card = self.repository.get_user_unique_credit_card_with_filters(
            user_id, CreditCardFilters(credit_card_id=credit_card_id)
        )
        if not credit_card:
            raise CreditCardNotFoundError(f"Credit card {credit_card_id} not found")

        changes = update_data.model_dump(exclude_unset=True)

        new_name = changes.get("name")
        if (
            new_name
            and new_name != credit_card.name
            and self.repository.name_taken_in_account(
                new_name,
                credit_card.account_id,
                credit_card.broker_id,
                exclude_id=credit_card.id,
            )
        ):
            raise CreditCardNameConflictError(
                f"A credit card named '{new_name}' already exists in this account"
            )

        return self.repository.update_credit_card(credit_card, changes)
