"""A full year of believable, made-up finances, for demos and screenshots.

Every bank, merchant and amount is fictional. The year ends in the month of
`today`, so the data stays current whenever it is seeded:

- Aurora Checking gets the salary and pays rent, utilities and the Aurora
  Platinum bill; Lumen Checking gets freelance income and pays the Lumen Gold
  bill. Bills and transfers to investments are ignored rows: they move the
  balance but stay out of spending, which already counts the card purchases.
- Card purchases count in their invoice's month (competência), as the app
  counts an invoice: Platinum closes on the 3rd and is due on the 10th, Gold
  closes on the 28th and is due on the 5th of the next month. Each bill pays
  the invoice due that month.
- Categories are the starter set a new account picks, so the type mappings
  are there and imports get suggestions from the first upload.
- Some spending is for Partner or Mother, and two purchases were refunded.
- Budgets: limits set in the first month, a cap on Food, a raise mid-year
  and limits for one month only (the July trip, December's gifts), so ended
  months have a carry. Those months freeze the first time budgets are read.
- Three investment accounts receive monthly contributions and get a
  month-end balance with some growth.
- Subscriptions and installment plans have every payment due so far linked,
  so the upcoming ones land after `today`.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List

from sqlalchemy import case, func, select

from app.core.utils.date import add_months
from app.db.seeds.base import (
    Profile,
    SeedContext,
    day_of,
    money,
    month_end,
    recent_months,
)
from app.domains.accounts.schemas import AccountType
from app.domains.subscriptions.schemas import BillingCycle
from app.domains.transactions.constants import MovementType
from app.domains.transactions.models import Transaction

AURORA = "Aurora Checking"
LUMEN = "Lumen Checking"
WALLET = "Wallet"
TREASURY = "Northstar Treasury"
STOCKS = "Northstar Stocks"
RESERVE = "Emergency Reserve"
PLATINUM = "Aurora Platinum"
GOLD = "Lumen Gold"
PARTNER = "Partner"
MOTHER = "Mother"

VENDORS = [
    "Brightwave Tech",
    "Ipê Properties",
    "City Power",
    "AquaServ",
    "Fibernet",
    "Mobilink",
    "Green Basket Market",
    "FreshCo Supermarket",
    "Bean & Leaf Café",
    "Nonna's Trattoria",
    "Sushi Kaze",
    "Taco Loco",
    "Urban Ride",
    "Fuel Point",
    "Vida Pharmacy",
    "PulseFit Gym",
    "Streamly",
    "Tunewave",
    "CloudVault",
    "PageTurner",
    "Happy Paws",
    "Northwind Store",
    "Cine Lux",
    "Bright Minds Academy",
    "SkyHigh Airlines",
    "Seaside Inn",
    "Casa Moderna",
    "Pixel Hub",
]


def build(ctx: SeedContext) -> None:
    months = recent_months(ctx.today, 12)
    # Accounts open the day before the first month, so every row counts.
    opened = months[0] - timedelta(days=1)

    _reference_data(ctx, opened)
    for month in months:
        _card_purchases(ctx, month)
    _trips_and_one_offs(ctx, months)
    _subscriptions(ctx, months[0])
    _installment_plans(ctx, months)
    for month in months:
        _account_movements(ctx, month, first_month=month == months[0])
    _investment_balances(ctx, months)
    _budgets(ctx, months)


def _reference_data(ctx: SeedContext, opened: date) -> None:
    ctx.broker("Aurora Bank", ["#6d28d9", "#ffffff"], "Everyday banking")
    ctx.broker("Lumen Bank", ["#ea580c", "#fff7ed"], "Digital bank")
    ctx.broker("Northstar Invest", ["#0369a1", "#e0f2fe"], "Investment broker")

    ctx.account(AURORA, "Aurora Bank", AccountType.CASH, Decimal("12000"), opened)
    ctx.account(LUMEN, "Lumen Bank", AccountType.CASH, Decimal("4500"), opened)
    ctx.account(WALLET, "Aurora Bank", AccountType.CASH, Decimal("250"), opened)
    ctx.account(
        TREASURY,
        "Northstar Invest",
        AccountType.INVESTMENT,
        Decimal("48000"),
        opened,
        "Government bonds",
    )
    ctx.account(
        STOCKS,
        "Northstar Invest",
        AccountType.INVESTMENT,
        Decimal("31000"),
        opened,
        "Stock portfolio",
    )
    ctx.account(
        RESERVE,
        "Lumen Bank",
        AccountType.INVESTMENT,
        Decimal("18000"),
        opened,
        "Six months of expenses",
    )

    ctx.card(PLATINUM, AURORA, "Visa", "4821", 10, Decimal("25000"), closing_day=3)
    ctx.card(GOLD, LUMEN, "Mastercard", "7390", 5, Decimal("12000"), closing_day=28)

    ctx.starter_categories()
    ctx.person(PARTNER)
    ctx.person(MOTHER)
    for name in VENDORS:
        ctx.vendor(name)


def _spread(ctx: SeedContext, month: date, count: int) -> List[date]:
    """`count` random days of `month`, in order."""
    days = sorted(ctx.rng.sample(range(1, 29), count))
    return [day_of(month, day) for day in days]


def _card_purchases(ctx: SeedContext, month: date) -> None:
    rng = ctx.rng

    def buy(when, low, high, description, card, category, vendor, person=None):
        ctx.transaction(
            when,
            money(rng.uniform(low, high)),
            description,
            card=card,
            category=category,
            vendor=vendor,
            # Invoices due in an earlier month are paid
            is_paid=ctx.invoice_paid(when, card),
            person=person,
        )

    for when in _spread(ctx, month, rng.randint(6, 8)):
        store = rng.choice(["Green Basket Market", "FreshCo Supermarket"])
        buy(when, 120, 520, store, PLATINUM, "Groceries", store)
    for when in _spread(ctx, month, rng.randint(4, 6)):
        place = rng.choice(["Nonna's Trattoria", "Sushi Kaze", "Taco Loco"])
        buy(when, 70, 260, place, PLATINUM, "Restaurants", place)
    for when in _spread(ctx, month, rng.randint(5, 9)):
        buy(
            when,
            14,
            32,
            "Bean & Leaf Café",
            PLATINUM,
            "Restaurants",
            "Bean & Leaf Café",
        )
    for when in _spread(ctx, month, rng.randint(6, 10)):
        buy(when, 16, 58, "Urban Ride", PLATINUM, "Rides", "Urban Ride")
    for when in _spread(ctx, month, 2):
        buy(when, 210, 320, "Fuel Point", PLATINUM, "Car", "Fuel Point")
    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(
            when,
            35,
            180,
            "Vida Pharmacy",
            PLATINUM,
            "Pharmacy",
            "Vida Pharmacy",
            MOTHER,
        )

    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(when, 90, 260, "Happy Paws", GOLD, "Pets", "Happy Paws")
    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(when, 60, 480, "Northwind Store", GOLD, "Shopping", "Northwind Store")
    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(
            when,
            45,
            120,
            "Cine Lux",
            GOLD,
            "Going out",
            "Cine Lux",
            rng.choice([None, PARTNER]),
        )

    if month.month == 12:
        for when, person in zip(
            _spread(ctx, month, 4), [PARTNER, MOTHER, None, PARTNER]
        ):
            buy(
                when,
                150,
                600,
                "Holiday gift",
                GOLD,
                "Gifts & donations",
                "Northwind Store",
                person,
            )


def _trips_and_one_offs(ctx: SeedContext, months: List[date]) -> None:
    by_number: Dict[int, date] = {month.month: month for month in months}

    def on(month_number: int, day: int) -> date:
        return day_of(by_number[month_number], day)

    def spend(when, amount, description, card, category, vendor, movement=None):
        ctx.transaction(
            when,
            Decimal(amount),
            description,
            movement or MovementType.EXPENSE,
            card=card,
            category=category,
            vendor=vendor,
            is_paid=ctx.invoice_paid(when, card),
        )

    spend(
        on(4, 11),
        "980.00",
        "Weekend at Seaside Inn",
        PLATINUM,
        "Travel",
        "Seaside Inn",
    )
    spend(
        on(5, 7),
        "690.00",
        "Data analysis course",
        GOLD,
        "Education",
        "Bright Minds Academy",
    )
    spend(
        on(6, 2),
        "2380.00",
        "Flights for the July trip",
        PLATINUM,
        "Travel",
        "SkyHigh Airlines",
    )
    spend(
        on(7, 18),
        "3150.00",
        "Seaside Inn, 6 nights",
        PLATINUM,
        "Travel",
        "Seaside Inn",
    )
    for day, amount in [(19, "186.40"), (21, "242.90"), (23, "158.00")]:
        spend(
            on(7, day),
            amount,
            "Dinner on the trip",
            PLATINUM,
            "Travel",
            "Taco Loco",
        )

    # Refunds: income in an expense category lowers that category's spending
    spend(
        on(5, 20),
        "189.90",
        "Refund: returned jacket",
        GOLD,
        "Shopping",
        "Northwind Store",
        MovementType.INCOME,
    )
    spend(
        on(9, 14),
        "32.40",
        "Refund: cancelled ride",
        PLATINUM,
        "Rides",
        "Urban Ride",
        MovementType.INCOME,
    )


def _subscriptions(ctx: SeedContext, first_month: date) -> None:
    monthly = BillingCycle.monthly
    ctx.subscription(
        "Streamly",
        Decimal("55.90"),
        monthly,
        day_of(first_month, 12),
        "Streamly",
        "Subscriptions",
        card=PLATINUM,
    )
    ctx.subscription(
        "Tunewave",
        Decimal("21.90"),
        monthly,
        day_of(first_month, 3),
        "Tunewave",
        "Subscriptions",
        card=GOLD,
    )
    ctx.subscription(
        "PulseFit Gym",
        Decimal("119.90"),
        monthly,
        day_of(first_month, 10),
        "PulseFit Gym",
        "Gym",
        account=LUMEN,
    )
    ctx.subscription(
        "Fibernet",
        Decimal("129.90"),
        monthly,
        day_of(first_month, 15),
        "Fibernet",
        "Bills",
        account=LUMEN,
    )
    ctx.subscription(
        "Mobilink",
        Decimal("79.90"),
        monthly,
        day_of(first_month, 20),
        "Mobilink",
        "Bills",
        account=AURORA,
    )
    ctx.subscription(
        "PageTurner Plus",
        Decimal("89.70"),
        BillingCycle.quarterly,
        day_of(first_month, 1),
        "PageTurner",
        "Education",
        card=GOLD,
    )
    ctx.subscription(
        "CloudVault",
        Decimal("119.90"),
        BillingCycle.yearly,
        day_of(add_months(first_month, 3), 20),
        "CloudVault",
        "Subscriptions",
        card=PLATINUM,
    )


def _installment_plans(ctx: SeedContext, months: List[date]) -> None:
    ctx.installment_plan(
        "Noise-cancelling headphones",
        Decimal("1794.00"),
        6,
        day_of(months[1], 14),
        PLATINUM,
        "Pixel Hub",
        "Electronics",
    )
    ctx.installment_plan(
        "Laptop",
        Decimal("9490.00"),
        10,
        day_of(months[3], 9),
        PLATINUM,
        "Pixel Hub",
        "Electronics",
        "For work and the data course",
    )
    ctx.installment_plan(
        "Living room sofa",
        Decimal("5400.00"),
        6,
        day_of(months[8], 22),
        GOLD,
        "Casa Moderna",
        "Home upkeep",
    )


def _card_total(ctx: SeedContext, card: str, month: date) -> Decimal:
    """What the card's invoice for `month` adds up to: purchases less refunds."""
    signed = case(
        (Transaction.movement_type == MovementType.INCOME.value, -Transaction.amount),
        else_=Transaction.amount,
    )
    total = ctx.db.scalar(
        select(func.sum(signed)).where(
            Transaction.credit_card_id == ctx.cards[card],
            Transaction.competence_month == month,
            Transaction.is_deleted.is_(False),
        )
    )
    return Decimal(total or 0)


def _account_movements(ctx: SeedContext, month: date, first_month: bool) -> None:
    rng = ctx.rng
    income = MovementType.INCOME

    ctx.transaction(
        day_of(month, 5),
        Decimal("14500"),
        "Salary",
        income,
        account=AURORA,
        category="Salary",
        vendor="Brightwave Tech",
    )
    if month.month == 12:
        ctx.transaction(
            day_of(month, 18),
            Decimal("14500"),
            "13th salary",
            income,
            account=AURORA,
            category="Salary",
            vendor="Brightwave Tech",
        )
    if rng.random() < 0.85:
        ctx.transaction(
            day_of(month, rng.randint(16, 26)),
            money(rng.uniform(2500, 5200)),
            "Freelance project",
            income,
            account=LUMEN,
            category="Extra income",
        )

    ctx.transaction(
        day_of(month, 8),
        Decimal("4200"),
        "Rent",
        account=AURORA,
        category="Rent",
        vendor="Ipê Properties",
    )
    ctx.transaction(
        day_of(month, 12),
        money(rng.uniform(180, 340)),
        "Electricity",
        account=AURORA,
        category="Bills",
        vendor="City Power",
    )
    ctx.transaction(
        day_of(month, 14),
        money(rng.uniform(85, 140)),
        "Water",
        account=AURORA,
        category="Bills",
        vendor="AquaServ",
    )

    # Card bills: the invoice due this month, paid from the card's account. The
    # first month's invoice holds purchases from before the seeded year, so a
    # typical amount is used.
    for card, account, due_day, typical in [
        (PLATINUM, AURORA, 10, Decimal("5600")),
        (GOLD, LUMEN, 5, Decimal("1100")),
    ]:
        bill = typical if first_month else _card_total(ctx, card, month)
        if bill > 0:
            ctx.transaction(
                day_of(month, due_day),
                bill,
                f"{card} bill",
                account=account,
                ignored=True,
            )

    # Money moving between the user's own accounts: out of checking (ignored
    # in spending), into the investment.
    contributions = [
        (AURORA, TREASURY, Decimal("3000"), 6),
        (LUMEN, RESERVE, Decimal("500"), 11),
    ]
    if month.month % 2 == 0:
        contributions.append((AURORA, STOCKS, Decimal("1500"), 7))
    for source, target, amount, day in contributions:
        when = day_of(month, day)
        ctx.transaction(
            when,
            amount,
            f"Transfer to {target}",
            MovementType.TRANSFER,
            account=source,
            to_account=target,
            ignored=True,
        )
        ctx.transaction(
            when,
            amount,
            f"Contribution from {source}",
            MovementType.INVESTMENT,
            account=target,
        )

    if month.month % 3 == 0:
        when = day_of(month, 2)
        ctx.transaction(
            when, Decimal("400"), "ATM withdrawal", account=AURORA, ignored=True
        )
        ctx.transaction(
            when, Decimal("400"), "ATM withdrawal", income, account=WALLET, ignored=True
        )
    for when in _spread(ctx, month, rng.randint(3, 5)):
        snack = rng.choice(
            [
                ("Street market", "Groceries"),
                ("Coffee to go", "Restaurants"),
                ("Bus fare", "Public transit"),
            ]
        )
        ctx.transaction(
            when,
            money(rng.uniform(8, 35)),
            snack[0],
            account=WALLET,
            category=snack[1],
        )


def _investment_balances(ctx: SeedContext, months: List[date]) -> None:
    """Month-end balances: last month's, plus this month's contributions,
    plus growth. Only months that have already ended get one."""
    balances = {
        TREASURY: Decimal("48000"),
        STOCKS: Decimal("31000"),
        RESERVE: Decimal("18000"),
    }
    for month in months:
        closing = month_end(month)
        if closing >= ctx.today:
            break
        for account in balances:
            contributed = ctx.db.scalar(
                select(func.sum(Transaction.amount)).where(
                    Transaction.account_id == ctx.accounts[account],
                    Transaction.movement_type == MovementType.INVESTMENT.value,
                    func.date(Transaction.date) >= month,
                    func.date(Transaction.date) <= closing,
                )
            )
            growth = {
                TREASURY: 0.0085,
                STOCKS: ctx.rng.gauss(0.009, 0.035),
                RESERVE: 0.008,
            }[account]
            base = balances[account] + Decimal(contributed or 0)
            balances[account] = money(float(base) * (1 + growth))
            ctx.closing_balance(account, closing, balances[account])


def _budgets(ctx: SeedContext, months: List[date]) -> None:
    """Limits set early in the year, then adjusted as it went. They start in
    the second month: the first month's invoices hold purchases from before
    the seeded year, so it would show a leftover that never happened."""
    first = months[1]
    for category, amount in [
        ("Rent", "4200"),
        ("Bills", "650"),
        ("Groceries", "2000"),
        ("Restaurants", "900"),
        ("Rides", "350"),
        ("Car", "600"),
        ("Pharmacy", "200"),
        ("Gym", "120"),
        ("Shopping", "400"),
        ("Electronics", "1000"),
        ("Subscriptions", "100"),
        ("Going out", "150"),
        ("Travel", "100"),
        ("Education", "100"),
        ("Pets", "300"),
    ]:
        ctx.budget(first, Decimal(amount), category=category)
    # Food is capped as a whole, below what its categories add up to later on
    ctx.budget(first, Decimal("3000"), group="Food")
    by_number = {month.month: month for month in months}
    # Eating out kept going over, so it was raised from July on
    ctx.budget(by_number[7], Decimal("1100"), category="Restaurants")
    # The July trip and December's gifts, for the month their invoices count
    # in only
    trip = ctx.competence(day_of(by_number[7], 18), PLATINUM)
    ctx.budget(trip, Decimal("4500"), category="Travel", scope="only_month")
    gifts = ctx.competence(day_of(by_number[12], 10), GOLD)
    ctx.budget(gifts, Decimal("1500"), category="Gifts & donations", scope="only_month")
    # The sofa's installments, from when it was bought
    ctx.budget(months[8], Decimal("900"), category="Home upkeep")


PROFILE = Profile(
    name="demo",
    email="demo@example.com",
    full_name="Demo User",
    description="A full year of made-up finances across banks, cards and investments",
    build=build,
)
