"""A small account for quick checks: one bank, one checking account, one card,
and last month plus this month of everyday spending."""

from decimal import Decimal

from app.db.seeds.base import Profile, SeedContext, day_of, money, recent_months
from app.domains.accounts.schemas import AccountType
from app.domains.subscriptions.schemas import BillingCycle
from app.domains.transactions.constants import MovementType


def build(ctx: SeedContext) -> None:
    months = recent_months(ctx.today, 2)
    opened = day_of(months[0], 1)

    ctx.broker("Aurora Bank", ["#6d28d9", "#ffffff"], "Everyday banking")
    ctx.account(
        "Aurora Checking", "Aurora Bank", AccountType.CASH, Decimal("5000"), opened
    )
    ctx.card("Aurora Platinum", "Aurora Checking", "Visa", "4821", 10, Decimal("8000"))

    ctx.starter_categories()
    for name in ["Brightwave Tech", "Green Basket Market", "Nonna's Trattoria"]:
        ctx.vendor(name)
    ctx.vendor("Streamly", "https://streamly.example.com")

    for month in months:
        ctx.transaction(
            day_of(month, 5),
            Decimal("6500"),
            "Salary",
            MovementType.INCOME,
            account="Aurora Checking",
            category="Salary",
            vendor="Brightwave Tech",
        )
        ctx.transaction(
            day_of(month, 8),
            Decimal("2100"),
            "Rent",
            account="Aurora Checking",
            category="Rent",
        )
        for day in (3, 11, 19, 26):
            ctx.transaction(
                day_of(month, day),
                money(ctx.rng.uniform(90, 340)),
                "Green Basket Market",
                card="Aurora Platinum",
                category="Groceries",
                vendor="Green Basket Market",
            )
        ctx.transaction(
            day_of(month, 14),
            money(ctx.rng.uniform(70, 180)),
            "Dinner at Nonna's",
            card="Aurora Platinum",
            category="Restaurants",
            vendor="Nonna's Trattoria",
        )

    ctx.subscription(
        "Streamly",
        Decimal("39.90"),
        BillingCycle.monthly,
        day_of(months[0], 12),
        vendor="Streamly",
        category="Subscriptions",
        card="Aurora Platinum",
    )


PROFILE = Profile(
    name="starter",
    email="starter@example.com",
    full_name="Starter User",
    description="One bank, account and card with two months of everyday spending",
    build=build,
)
