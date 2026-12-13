from enum import Enum

# The only currency totals are reported in. Accounts in another one are listed
# apart and never added in: nothing converts between currencies yet.
BASE_CURRENCY = "BRL"

# Closings are monthly, so a balance goes stale a few days past a month.
STALE_AFTER_DAYS = 35


class NetWorthScope(str, Enum):
    """What a figure covers, so a screen can't present a partial one as the
    whole picture. See ADR 012, section 8."""

    INVESTMENTS = "investments"


class NetWorthGroupKey(str, Enum):
    INVESTMENTS = "investments"


class BridgeLineKey(str, Enum):
    DEPOSITS = "deposits"
    MARKET_GROWTH = "market_growth"
    OPENING_BALANCES = "opening_balances"
    UNEXPLAINED = "unexplained"
