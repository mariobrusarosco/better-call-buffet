"""A full year of believable, made-up finances, for demos and screenshots.

Every bank, merchant and amount is fictional. The year ends in the month of
`today`, so the data stays current whenever it is seeded:

- Aurora Checking gets the salary and pays rent, utilities and the Aurora
  Platinum bill; Lumen Checking gets freelance income and pays the Lumen Gold
  bill. Bills and transfers to investments are ignored rows: they move the
  balance but stay out of cashflow, which already counts the card purchases.
- Three investment accounts receive monthly contributions and get a
  month-end balance with some growth.
- Subscriptions and installment plans have every payment due so far linked,
  so the upcoming ones land after `today`.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List

from sqlalchemy import func, select

from app.core.utils.date import add_months
from app.db.seeds.base import (
    Profile,
    SeedContext,
    ViewGroup,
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

TAGS = [
    ("groceries", "shopping-cart", "emerald"),
    ("restaurants", "utensils", "orange"),
    ("coffee", "coffee", "amber"),
    ("housing", "house", "sky"),
    ("utilities", "zap", "amber"),
    ("internet & phone", "wifi", "blue"),
    ("transport", "car", "slate"),
    ("fuel", "fuel", "red"),
    ("health", "heart-pulse", "rose"),
    ("fitness", "dumbbell", "lime"),
    ("shopping", "shopping-bag", "fuchsia"),
    ("gifts", "gift", "rose"),
    ("entertainment", "film", "violet"),
    ("streaming", "tv", "violet"),
    ("travel", "plane", "teal"),
    ("pets", "paw-print", "orange"),
    ("education", "graduation-cap", "blue"),
    ("salary", "briefcase", "emerald"),
    ("freelance", "laptop", "teal"),
    ("investments", "trending-up", "emerald"),
]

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
    _cashflow_views(ctx)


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

    ctx.card(PLATINUM, AURORA, "Visa", "4821", 10, Decimal("25000"))
    ctx.card(GOLD, LUMEN, "Mastercard", "7390", 5, Decimal("12000"))

    for name, icon, color in TAGS:
        ctx.tag(name, icon, color)
    for name in VENDORS:
        ctx.vendor(name)


def _spread(ctx: SeedContext, month: date, count: int) -> List[date]:
    """`count` random days of `month`, in order."""
    days = sorted(ctx.rng.sample(range(1, 29), count))
    return [day_of(month, day) for day in days]


def _card_purchases(ctx: SeedContext, month: date) -> None:
    rng = ctx.rng
    # Purchases of past invoices are paid; this month's invoice is still open.
    is_paid = month < ctx.today.replace(day=1)

    def buy(when, low, high, description, card, tags, vendor):
        ctx.transaction(
            when,
            money(rng.uniform(low, high)),
            description,
            card=card,
            tags=tags,
            vendor=vendor,
            is_paid=is_paid,
        )

    for when in _spread(ctx, month, rng.randint(6, 8)):
        store = rng.choice(["Green Basket Market", "FreshCo Supermarket"])
        buy(when, 120, 520, store, PLATINUM, ["groceries"], store)
    for when in _spread(ctx, month, rng.randint(4, 6)):
        place = rng.choice(["Nonna's Trattoria", "Sushi Kaze", "Taco Loco"])
        buy(when, 70, 260, place, PLATINUM, ["restaurants"], place)
    for when in _spread(ctx, month, rng.randint(5, 9)):
        buy(when, 14, 32, "Bean & Leaf Café", PLATINUM, ["coffee"], "Bean & Leaf Café")
    for when in _spread(ctx, month, rng.randint(6, 10)):
        buy(when, 16, 58, "Urban Ride", PLATINUM, ["transport"], "Urban Ride")
    for when in _spread(ctx, month, 2):
        buy(when, 210, 320, "Fuel Point", PLATINUM, ["fuel"], "Fuel Point")
    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(when, 35, 180, "Vida Pharmacy", PLATINUM, ["health"], "Vida Pharmacy")

    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(when, 90, 260, "Happy Paws", GOLD, ["pets"], "Happy Paws")
    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(when, 60, 480, "Northwind Store", GOLD, ["shopping"], "Northwind Store")
    for when in _spread(ctx, month, rng.randint(1, 2)):
        buy(when, 45, 120, "Cine Lux", GOLD, ["entertainment"], "Cine Lux")

    if month.month == 12:
        for when in _spread(ctx, month, 4):
            buy(
                when,
                150,
                600,
                "Holiday gift",
                GOLD,
                ["gifts", "shopping"],
                "Northwind Store",
            )


def _trips_and_one_offs(ctx: SeedContext, months: List[date]) -> None:
    by_number: Dict[int, date] = {month.month: month for month in months}

    def on(month_number: int, day: int) -> date:
        return day_of(by_number[month_number], day)

    def spend(when, amount, description, card, tags, vendor):
        ctx.transaction(
            when,
            Decimal(amount),
            description,
            card=card,
            tags=tags,
            vendor=vendor,
            is_paid=when < ctx.today.replace(day=1),
        )

    spend(
        on(4, 11),
        "980.00",
        "Weekend at Seaside Inn",
        PLATINUM,
        ["travel"],
        "Seaside Inn",
    )
    spend(
        on(5, 7),
        "690.00",
        "Data analysis course",
        GOLD,
        ["education"],
        "Bright Minds Academy",
    )
    spend(
        on(6, 2),
        "2380.00",
        "Flights for the July trip",
        PLATINUM,
        ["travel"],
        "SkyHigh Airlines",
    )
    spend(
        on(7, 18),
        "3150.00",
        "Seaside Inn, 6 nights",
        PLATINUM,
        ["travel"],
        "Seaside Inn",
    )
    for day, amount in [(19, "186.40"), (21, "242.90"), (23, "158.00")]:
        spend(
            on(7, day),
            amount,
            "Dinner on the trip",
            PLATINUM,
            ["travel", "restaurants"],
            "Taco Loco",
        )


def _subscriptions(ctx: SeedContext, first_month: date) -> None:
    monthly = BillingCycle.monthly
    ctx.subscription(
        "Streamly",
        Decimal("55.90"),
        monthly,
        day_of(first_month, 12),
        "Streamly",
        ["streaming"],
        card=PLATINUM,
    )
    ctx.subscription(
        "Tunewave",
        Decimal("21.90"),
        monthly,
        day_of(first_month, 3),
        "Tunewave",
        ["streaming"],
        card=GOLD,
    )
    ctx.subscription(
        "PulseFit Gym",
        Decimal("119.90"),
        monthly,
        day_of(first_month, 10),
        "PulseFit Gym",
        ["fitness"],
        account=LUMEN,
    )
    ctx.subscription(
        "Fibernet",
        Decimal("129.90"),
        monthly,
        day_of(first_month, 15),
        "Fibernet",
        ["internet & phone"],
        account=LUMEN,
    )
    ctx.subscription(
        "Mobilink",
        Decimal("79.90"),
        monthly,
        day_of(first_month, 20),
        "Mobilink",
        ["internet & phone"],
        account=AURORA,
    )
    ctx.subscription(
        "PageTurner Plus",
        Decimal("89.70"),
        BillingCycle.quarterly,
        day_of(first_month, 1),
        "PageTurner",
        ["education"],
        card=GOLD,
    )
    ctx.subscription(
        "CloudVault",
        Decimal("119.90"),
        BillingCycle.yearly,
        day_of(add_months(first_month, 3), 20),
        "CloudVault",
        ["streaming"],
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
        ["shopping"],
    )
    ctx.installment_plan(
        "Laptop",
        Decimal("9490.00"),
        10,
        day_of(months[3], 9),
        PLATINUM,
        "Pixel Hub",
        ["education"],
        "For work and the data course",
    )
    ctx.installment_plan(
        "Living room sofa",
        Decimal("5400.00"),
        6,
        day_of(months[8], 22),
        GOLD,
        "Casa Moderna",
        ["housing"],
    )


def _card_total(ctx: SeedContext, card: str, month: date) -> Decimal:
    """What the card's invoice for `month` adds up to."""
    total = ctx.db.scalar(
        select(func.sum(Transaction.amount)).where(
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
        tags=["salary"],
        vendor="Brightwave Tech",
    )
    if month.month == 12:
        ctx.transaction(
            day_of(month, 18),
            Decimal("14500"),
            "13th salary",
            income,
            account=AURORA,
            tags=["salary"],
            vendor="Brightwave Tech",
        )
    if rng.random() < 0.85:
        ctx.transaction(
            day_of(month, rng.randint(16, 26)),
            money(rng.uniform(2500, 5200)),
            "Freelance project",
            income,
            account=LUMEN,
            tags=["freelance"],
        )

    ctx.transaction(
        day_of(month, 8),
        Decimal("4200"),
        "Rent",
        account=AURORA,
        tags=["housing"],
        vendor="Ipê Properties",
    )
    ctx.transaction(
        day_of(month, 12),
        money(rng.uniform(180, 340)),
        "Electricity",
        account=AURORA,
        tags=["utilities"],
        vendor="City Power",
    )
    ctx.transaction(
        day_of(month, 14),
        money(rng.uniform(85, 140)),
        "Water",
        account=AURORA,
        tags=["utilities"],
        vendor="AquaServ",
    )

    # Card bills: last month's invoice, paid from the card's account. Before
    # the first month there is no seeded invoice, so a typical one is used.
    previous = add_months(month, -1)
    for card, account, due_day, typical in [
        (PLATINUM, AURORA, 10, Decimal("5600")),
        (GOLD, LUMEN, 5, Decimal("1100")),
    ]:
        bill = typical if first_month else _card_total(ctx, card, previous)
        if bill > 0:
            ctx.transaction(
                day_of(month, due_day),
                bill,
                f"{card} bill",
                account=account,
                ignored=True,
            )

    # Money moving between the user's own accounts: out of checking (ignored
    # in cashflow), into the investment.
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
            tags=["investments"],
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
                ("Street market", ["groceries"]),
                ("Coffee to go", ["coffee"]),
                ("Bus fare", ["transport"]),
            ]
        )
        ctx.transaction(
            when, money(rng.uniform(8, 35)), snack[0], account=WALLET, tags=snack[1]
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


def _cashflow_views(ctx: SeedContext) -> None:
    ctx.cashflow_view(
        "Monthly budget",
        [
            ViewGroup(
                "Essentials",
                groups=[
                    ViewGroup(
                        "Home", tags=["housing", "utilities", "internet & phone"]
                    ),
                    ViewGroup("Groceries", tags=["groceries"]),
                    ViewGroup("Health", tags=["health", "fitness"]),
                ],
            ),
            ViewGroup(
                "Lifestyle",
                groups=[
                    ViewGroup("Eating out", tags=["restaurants", "coffee"]),
                    ViewGroup("Fun", tags=["entertainment", "streaming"]),
                    ViewGroup("Shopping", tags=["shopping", "gifts"]),
                ],
            ),
            ViewGroup("Getting around", tags=["transport", "fuel"]),
        ],
        display_order=0,
    )
    ctx.cashflow_view(
        "Travel, pets & learning",
        [
            ViewGroup("Travel", tags=["travel"]),
            ViewGroup("Pets", tags=["pets"]),
            ViewGroup("Learning", tags=["education"]),
        ],
        display_order=1,
    )


PROFILE = Profile(
    name="demo",
    email="demo@example.com",
    full_name="Demo User",
    description="A full year of made-up finances across banks, cards and investments",
    build=build,
)
