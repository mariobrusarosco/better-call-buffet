"""Building blocks shared by every seed profile.

A profile owns one user, picked by email, and seeding never reads or writes
any other user's rows. Every record goes through the domain services, the same
code the API runs, so business rules apply to seed data too: passwords are
hashed, an account gets its opening balance point, an installment plan
generates its installments, and linking a subscription payment moves its next
due date forward.
"""

import random
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, cast
from uuid import UUID

from sqlalchemy import delete, exists, select, update
from sqlalchemy.orm import Session

from app.core.utils.date import add_months
from app.domains.accounts.models import Account
from app.domains.accounts.schemas import AccountCreateIn, AccountType
from app.domains.accounts.service import AccountService
from app.domains.balance_points.models import BalancePoint
from app.domains.balance_points.service import BalancePointService
from app.domains.brokers.models import Broker
from app.domains.brokers.schemas import BrokerIn
from app.domains.brokers.service import BrokersService
from app.domains.cashflow.views.models import CashflowView
from app.domains.cashflow.views.schemas import (
    CashflowViewCreate,
    CashflowViewGroupCreate,
)
from app.domains.cashflow.views.service import CashflowViewService
from app.domains.credit_cards.models import CreditCard
from app.domains.credit_cards.schemas import CreditCardIn
from app.domains.credit_cards.service import CreditCardService
from app.domains.installments.models import Installment, InstallmentPlan
from app.domains.installments.schemas import (
    InstallmentPlanCreate,
    InstallmentPlanStatus,
    InstallmentPlanUpdate,
)
from app.domains.installments.service import InstallmentService
from app.domains.invoices.models import Invoice
from app.domains.statements.models import Statement
from app.domains.subscriptions.models import Subscription
from app.domains.subscriptions.schemas import BillingCycle, SubscriptionCreate
from app.domains.subscriptions.service import SubscriptionService
from app.domains.tags.models import Tag
from app.domains.tags.schemas import TagCreate
from app.domains.tags.service import TagService
from app.domains.transactions.constants import MovementType
from app.domains.transactions.models import Transaction
from app.domains.transactions.schemas import TransactionIn
from app.domains.transactions.service import TransactionService
from app.domains.users.models import User
from app.domains.users.schemas import UserIn
from app.domains.users.service import UserService
from app.domains.vendors.models import Vendor
from app.domains.vendors.schemas import VendorCreate
from app.domains.vendors.service import VendorService


class SeedError(Exception):
    """A seed can't run as asked. The message says why and what to do."""


def recent_months(today: date, count: int) -> List[date]:
    """The first day of the last `count` months, oldest first, ending with
    `today`'s month."""
    current = today.replace(day=1)
    return [add_months(current, offset) for offset in range(1 - count, 1)]


def day_of(month: date, day: int) -> date:
    """`day` in `month`, or the month's last day when it is shorter."""
    last_day = monthrange(month.year, month.month)[1]
    return month.replace(day=min(day, last_day))


def month_end(month: date) -> date:
    return day_of(month, 31)


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


def _id(record: Any) -> UUID:
    """A loaded record's id. The models declare columns the pre-2.0 way, so
    mypy sees `Column[UUID]` where the value is a UUID."""
    return cast(UUID, record.id)


@dataclass(frozen=True)
class Profile:
    """A named set of seed data owned by one user."""

    name: str
    email: str
    full_name: str
    description: str
    build: Callable[["SeedContext"], None]


@dataclass(frozen=True)
class ViewGroup:
    """One group of a cashflow view: tags (by name), groups inside it, or both."""

    name: str
    tags: Sequence[str] = ()
    groups: Sequence["ViewGroup"] = ()
    match: str = "any"


@dataclass
class SeedContext:
    """What a profile builds with: the session, its user, a fixed random
    generator (the same profile always produces the same data) and the date
    the data is anchored to. Records are created through the services and
    remembered by name, so a profile refers to "groceries", not to a UUID."""

    db: Session
    user_id: UUID
    today: date
    rng: random.Random
    tags: Dict[str, UUID] = field(default_factory=dict)
    vendors: Dict[str, UUID] = field(default_factory=dict)
    brokers: Dict[str, UUID] = field(default_factory=dict)
    accounts: Dict[str, UUID] = field(default_factory=dict)
    cards: Dict[str, UUID] = field(default_factory=dict)
    created_transactions: int = 0

    def __post_init__(self) -> None:
        self._transactions = TransactionService(self.db)
        self._subscriptions = SubscriptionService(self.db)
        self._installments = InstallmentService(self.db)
        self._balance_points = BalancePointService(self.db)
        # A transaction carries the broker of its account or card.
        self._account_brokers: Dict[str, UUID] = {}
        self._card_brokers: Dict[str, UUID] = {}

    # ---- Reference data --------------------------------------------------

    def broker(self, name: str, colors: List[str], description: str) -> UUID:
        broker = BrokersService(self.db).create_broker(
            BrokerIn(name=name, colors=colors, description=description), self.user_id
        )
        self.brokers[name] = _id(broker)
        return self.brokers[name]

    def account(
        self,
        name: str,
        broker: str,
        account_type: AccountType,
        opening_balance: Decimal,
        opening_date: date,
        description: Optional[str] = None,
    ) -> UUID:
        account = AccountService(self.db).create_account(
            AccountCreateIn(
                name=name,
                description=description,
                type=account_type,
                broker_id=self.brokers[broker],
                balance=float(opening_balance),
                opening_date=opening_date,
            ),
            self.user_id,
        )
        self.accounts[name] = _id(account)
        self._account_brokers[name] = self.brokers[broker]
        return self.accounts[name]

    def card(
        self,
        name: str,
        account: str,
        brand: str,
        last_four_digits: str,
        due_day: int,
        credit_limit: Decimal,
    ) -> UUID:
        card = CreditCardService(self.db).create_credit_card(
            CreditCardIn(
                account_id=self.accounts[account],
                name=name,
                brand=brand,
                last_four_digits=last_four_digits,
                due_day=due_day,
                credit_limit=float(credit_limit),
            ),
            self.user_id,
        )
        self.cards[name] = _id(card)
        self._card_brokers[name] = self._account_brokers[account]
        return self.cards[name]

    def tag(self, name: str, icon: str, color: str) -> UUID:
        tag = TagService(self.db).create_tag(
            TagCreate(
                name=name,
                display_order=len(self.tags),
                icon=icon,
                bg_color=color,
                icon_color=color,
            ),
            self.user_id,
        )
        self.tags[name] = _id(tag)
        return self.tags[name]

    def vendor(self, name: str, website: Optional[str] = None) -> UUID:
        vendor = VendorService(self.db).create_vendor(
            VendorCreate(name=name, website=website), self.user_id
        )
        self.vendors[name] = _id(vendor)
        return self.vendors[name]

    # ---- Money movements -------------------------------------------------

    def transaction(
        self,
        when: date,
        amount: Decimal,
        description: str,
        movement: MovementType = MovementType.EXPENSE,
        account: Optional[str] = None,
        card: Optional[str] = None,
        tags: Sequence[str] = (),
        vendor: Optional[str] = None,
        is_paid: bool = True,
        ignored: bool = False,
        to_account: Optional[str] = None,
        hour: Optional[int] = None,
    ) -> Optional[Transaction]:
        """One transaction on an account or a card. Rows dated after `today`
        are skipped: seed data is history, not a forecast."""
        if when > self.today:
            return None
        if card is not None and account is None:
            account_id = None
            broker_id = self._card_brokers[card]
        elif account is not None and card is None:
            account_id = self.accounts[account]
            broker_id = self._account_brokers[account]
        else:
            raise SeedError(f"'{description}' needs exactly one account or card")
        at = datetime.combine(
            when, time(hour if hour is not None else self.rng.randint(8, 21))
        )
        transaction = self._transactions.create_transaction(
            TransactionIn(
                date=at,
                amount=float(amount),
                description=description,
                movement_type=movement,
                account_id=account_id,
                credit_card_id=self.cards[card] if card else None,
                from_account_id=account_id if to_account else None,
                to_account_id=self.accounts[to_account] if to_account else None,
                broker_id=broker_id,
                is_paid=is_paid,
                ignored=ignored,
                tag_ids=[self.tags[name] for name in tags],
                vendor_id=self.vendors[vendor] if vendor else None,
            ),
            self.user_id,
        )
        self.created_transactions += 1
        return transaction

    def closing_balance(self, account: str, on: date, balance: Decimal) -> None:
        """The balance the bank or broker shows at the end of `on`."""
        self._balance_points.save_closing(
            self.accounts[account], self.user_id, on, balance
        )

    def subscription(
        self,
        name: str,
        amount: Decimal,
        cycle: BillingCycle,
        first_due: date,
        vendor: str,
        tags: Sequence[str],
        account: Optional[str] = None,
        card: Optional[str] = None,
    ) -> None:
        """A subscription plus every payment due up to `today`. Each payment
        is linked the way the app links one, which also moves the next due
        date forward, so the subscription ends up due after `today`."""
        subscription = self._subscriptions.create_subscription(
            SubscriptionCreate(
                name=name,
                amount=float(amount),
                billing_cycle=cycle,
                next_due_date=first_due,
                vendor_id=self.vendors[vendor],
                account_id=self.accounts[account] if account else None,
                credit_card_id=self.cards[card] if card else None,
                tag_ids=[self.tags[tag] for tag in tags],
            ),
            self.user_id,
        )
        due = cast(date, subscription.next_due_date)
        while due <= self.today:
            payment = self.transaction(
                due, amount, name, account=account, card=card, tags=tags, vendor=vendor
            )
            assert payment is not None
            subscription = self._subscriptions.link_payment(
                _id(subscription), _id(payment), self.user_id
            )
            due = cast(date, subscription.next_due_date)

    def installment_plan(
        self,
        name: str,
        total: Decimal,
        count: int,
        start: date,
        card: str,
        vendor: str,
        tags: Sequence[str],
        description: Optional[str] = None,
    ) -> None:
        """A purchase split into `count` monthly installments on a card. Each
        installment due up to `today` gets its card transaction, linked to it;
        a plan with every installment linked is marked finished."""
        plan = self._installments.create_plan(
            InstallmentPlanCreate(
                name=name,
                description=description,
                total_amount=float(total),
                installment_count=count,
                start_date=start,
                credit_card_id=self.cards[card],
                vendor_id=self.vendors[vendor],
                tag_ids=[self.tags[tag] for tag in tags],
            ),
            self.user_id,
        )
        installments = sorted(plan.installments, key=lambda item: item.number)
        linked = 0
        for installment in installments:
            payment = self.transaction(
                cast(date, installment.due_date),
                Decimal(str(installment.amount)),
                f"{name} ({installment.number}/{count})",
                card=card,
                tags=tags,
                vendor=vendor,
                is_paid=False,
            )
            if payment is None:
                break
            self._installments.link_transaction(
                _id(installment), _id(payment), self.user_id
            )
            linked += 1
        if linked == count:
            self._installments.update_plan(
                _id(plan),
                InstallmentPlanUpdate(status=InstallmentPlanStatus.finished),
                self.user_id,
            )

    def cashflow_view(
        self, name: str, groups: Sequence[ViewGroup], display_order: int
    ) -> None:
        CashflowViewService(self.db).create_view(
            CashflowViewCreate(
                name=name,
                groups=[self._view_group(group) for group in groups],
                display_order=display_order,
            ),
            self.user_id,
        )

    def _view_group(self, group: ViewGroup) -> CashflowViewGroupCreate:
        return CashflowViewGroupCreate(
            name=group.name,
            match=group.match if group.tags else None,
            tag_ids=[self.tags[tag] for tag in group.tags],
            groups=[self._view_group(child) for child in group.groups],
        )


# ---- The profile's user ------------------------------------------------------


def find_or_create_user(
    db: Session, profile: Profile, password: Optional[str]
) -> Tuple[User, bool]:
    """The profile's user, and whether it was just created. An existing one
    is reused as is: its password is never read or changed. A new one needs
    `password`."""
    users = UserService(db)
    user = users.get_user_by_email(profile.email)
    if user is not None:
        return user, False
    if not password:
        raise SeedError(
            f"{profile.email} doesn't exist yet. Set SEED_USER_PASSWORD "
            "(8+ characters) so it can be created."
        )
    try:
        user = users.create_user(
            UserIn(email=profile.email, password=password, full_name=profile.full_name)
        )
        return user, True
    except ValueError as error:
        raise SeedError(str(error)) from error


def user_has_data(db: Session, user_id: UUID) -> bool:
    owned = [
        Broker.user_id,
        Account.user_id,
        Tag.user_id,
        Vendor.user_id,
        Transaction.user_id,
        Subscription.user_id,
        CashflowView.user_id,
    ]
    return any(db.scalar(select(exists().where(column == user_id))) for column in owned)


def reset_user_data(db: Session, user_id: UUID) -> None:
    """Delete everything `user_id` owns, keeping the user (and its sign-in).
    Every statement is filtered by this user, children before parents."""
    accounts = select(Account.id).where(Account.user_id == user_id)
    plans = select(InstallmentPlan.id).where(InstallmentPlan.user_id == user_id)

    # A card points at its latest transaction; let go of it first.
    db.execute(
        update(CreditCard)
        .where(CreditCard.user_id == user_id)
        .values(last_transaction_id=None)
    )
    db.execute(delete(Transaction).where(Transaction.user_id == user_id))
    db.execute(delete(Installment).where(Installment.plan_id.in_(plans)))
    db.execute(delete(InstallmentPlan).where(InstallmentPlan.user_id == user_id))
    db.execute(delete(Subscription).where(Subscription.user_id == user_id))
    db.execute(delete(Invoice).where(Invoice.user_id == user_id))
    db.execute(delete(Statement).where(Statement.user_id == user_id))
    db.execute(delete(CreditCard).where(CreditCard.user_id == user_id))
    db.execute(delete(BalancePoint).where(BalancePoint.account_id.in_(accounts)))
    db.execute(delete(Account).where(Account.user_id == user_id))
    db.execute(delete(Broker).where(Broker.user_id == user_id))
    db.execute(delete(Vendor).where(Vendor.user_id == user_id))
    db.execute(delete(Tag).where(Tag.user_id == user_id))
    db.execute(delete(CashflowView).where(CashflowView.user_id == user_id))
    db.commit()
