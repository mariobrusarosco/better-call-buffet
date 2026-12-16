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
from typing import Any, Callable, Dict, List, Optional, Tuple, cast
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
from app.domains.budgets.models import Budget, BudgetMonthSnapshot
from app.domains.categories.models import Category, CategoryGroup, Person
from app.domains.categories.schemas import PersonCreate
from app.domains.categories.service import CategoryService
from app.domains.classification.models import ClassificationEvent
from app.domains.classification.service import ClassificationService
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


@dataclass
class SeedContext:
    """What a profile builds with: the session, its user, a fixed random
    generator (the same profile always produces the same data) and the date
    the data is anchored to. Records are created through the services and
    remembered by name, so a profile refers to "Groceries", not to a UUID."""

    db: Session
    user_id: UUID
    today: date
    rng: random.Random
    categories: Dict[str, UUID] = field(default_factory=dict)
    groups: Dict[str, UUID] = field(default_factory=dict)
    people: Dict[str, UUID] = field(default_factory=dict)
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
        # A card's closing and due days, for the month its purchases count in
        self._card_days: Dict[str, Tuple[int, int]] = {}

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
        closing_day: Optional[int] = None,
    ) -> UUID:
        """A card. With `closing_day`, its purchases count in their invoice's
        month (see `competence`); without it, in their own date's month."""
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
        if closing_day is not None:
            self._card_days[name] = (closing_day, due_day)
        return self.cards[name]

    def competence(self, when: date, card: Optional[str] = None) -> date:
        """The month a row counts in. A card purchase counts in its invoice's
        month, the month the invoice is due, as the app counts an invoice. The
        invoice closes on the card's closing day: a purchase on or after it
        lands on the next one."""
        month = when.replace(day=1)
        if card is None or card not in self._card_days:
            return month
        closing_day, due_day = self._card_days[card]
        closes = month if when.day < closing_day else add_months(month, 1)
        # Due after closing: the same month, or the next one
        return closes if due_day > closing_day else add_months(closes, 1)

    def invoice_paid(self, when: date, card: str) -> bool:
        """Whether the invoice a purchase lands on was due before this month."""
        return self.competence(when, card) < self.today.replace(day=1)

    def starter_categories(self) -> None:
        """The starter set a new account can pick: its groups and categories."""
        ClassificationService(self.db).create_starter_set(self.user_id)
        for category in self.db.scalars(
            select(Category).where(Category.user_id == self.user_id)
        ):
            self.categories[cast(str, category.name)] = _id(category)
        for group in self.db.scalars(
            select(CategoryGroup).where(CategoryGroup.user_id == self.user_id)
        ):
            self.groups[cast(str, group.name)] = _id(group)

    def person(self, name: str) -> UUID:
        """Someone spending can be for, besides Me."""
        person = CategoryService(self.db).create_person(
            PersonCreate(name=name), self.user_id
        )
        self.people[name] = _id(person)
        return self.people[name]

    def _category(self, name: Optional[str]) -> Optional[UUID]:
        if name is None:
            return None
        if name not in self.categories:
            raise SeedError(f"No category named '{name}'")
        return self.categories[name]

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
        category: Optional[str] = None,
        vendor: Optional[str] = None,
        is_paid: bool = True,
        ignored: bool = False,
        to_account: Optional[str] = None,
        hour: Optional[int] = None,
        person: Optional[str] = None,
    ) -> Optional[Transaction]:
        """One transaction on an account or a card, for Me unless `person`
        says. Rows dated after `today` are skipped: seed data is history, not
        a forecast."""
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
                category_id=self._category(category),
                vendor_id=self.vendors[vendor] if vendor else None,
                person_id=self.people[person] if person else None,
                competence_month=self.competence(when, card),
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
        category: str,
        account: Optional[str] = None,
        card: Optional[str] = None,
    ) -> None:
        """A subscription plus every payment due up to `today`, each payment in
        `category`. Each payment is linked the way the app links one, which
        also moves the next due date forward, so the subscription ends up due
        after `today`."""
        subscription = self._subscriptions.create_subscription(
            SubscriptionCreate(
                name=name,
                amount=float(amount),
                billing_cycle=cycle,
                next_due_date=first_due,
                # Counted like the seed's transactions
                next_competence_month=self.competence(first_due, card),
                vendor_id=self.vendors[vendor],
                account_id=self.accounts[account] if account else None,
                credit_card_id=self.cards[card] if card else None,
            ),
            self.user_id,
        )
        due = cast(date, subscription.next_due_date)
        while due <= self.today:
            payment = self.transaction(
                due,
                amount,
                name,
                account=account,
                card=card,
                category=category,
                vendor=vendor,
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
        category: str,
        description: Optional[str] = None,
    ) -> None:
        """A purchase split into `count` monthly installments on a card. Each
        installment due up to `today` gets its card transaction (in
        `category`), linked to it;
        a plan with every installment linked is marked finished."""
        plan = self._installments.create_plan(
            InstallmentPlanCreate(
                name=name,
                description=description,
                total_amount=float(total),
                installment_count=count,
                start_date=start,
                # Counted like the seed's transactions
                first_competence_month=self.competence(start, card),
                credit_card_id=self.cards[card],
                vendor_id=self.vendors[vendor],
                category_id=cast(UUID, self._category(category)),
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
                category=category,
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

    # ---- Budgets ---------------------------------------------------------

    def budget(
        self,
        month: date,
        amount: Decimal,
        category: Optional[str] = None,
        group: Optional[str] = None,
        scope: str = "from_month",
    ) -> None:
        """A limit as if it had been set in `month`: from it on, or only in it
        (`scope`). No category and no group: the monthly total. Written
        straight to the table, because the API only takes the open month or
        later; ended months freeze the first time budgets are read."""
        target = "category" if category else "group" if group else "total"
        self.db.add(
            Budget(
                user_id=self.user_id,
                target=target,
                category_id=self._category(category),
                group_id=self.groups[group] if group else None,
                month=month.replace(day=1),
                scope=scope,
                amount=amount,
            )
        )
        self.db.flush()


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
        Budget.user_id,
        Broker.user_id,
        Account.user_id,
        Category.user_id,
        CategoryGroup.user_id,
        Vendor.user_id,
        Transaction.user_id,
        Subscription.user_id,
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
    db.execute(
        delete(ClassificationEvent).where(ClassificationEvent.user_id == user_id)
    )
    db.execute(delete(Transaction).where(Transaction.user_id == user_id))
    db.execute(
        delete(BudgetMonthSnapshot).where(BudgetMonthSnapshot.user_id == user_id)
    )
    db.execute(delete(Budget).where(Budget.user_id == user_id))
    db.execute(delete(Installment).where(Installment.plan_id.in_(plans)))
    db.execute(delete(InstallmentPlan).where(InstallmentPlan.user_id == user_id))
    db.execute(delete(Subscription).where(Subscription.user_id == user_id))
    db.execute(delete(Invoice).where(Invoice.user_id == user_id))
    db.execute(delete(Statement).where(Statement.user_id == user_id))
    db.execute(delete(CreditCard).where(CreditCard.user_id == user_id))
    db.execute(delete(BalancePoint).where(BalancePoint.account_id.in_(accounts)))
    db.execute(delete(Account).where(Account.user_id == user_id))
    db.execute(delete(Broker).where(Broker.user_id == user_id))
    # A vendor's aliases go with it.
    db.execute(delete(Vendor).where(Vendor.user_id == user_id))
    db.execute(delete(Category).where(Category.user_id == user_id))
    db.execute(delete(CategoryGroup).where(CategoryGroup.user_id == user_id))
    db.execute(delete(Person).where(Person.user_id == user_id))
    db.commit()
