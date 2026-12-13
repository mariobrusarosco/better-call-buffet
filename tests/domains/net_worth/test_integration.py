from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.domains.accounts.models import Account
from app.domains.balance_points.models import BalancePoint
from app.domains.brokers.models import Broker
from app.domains.users.models import User


def amounts_of(body):
    return {line["key"]: line["amount"] for line in body["lines"]}


# ---- GET /net_worth -------------------------------------------------------------


def test_net_worth_adds_up_the_investment_accounts(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    previdencia = world.create_account("Previdência", 500.00)
    world.save_balance(previdencia, "2023-01-31", 550.00)
    world.save_balance(renda_fixa, "2023-01-31", 1100.00)

    body = world.get_ok(as_of="2023-01-31")

    assert body["as_of"] == "2023-01-31"
    assert body["scope"] == "investments"
    assert body["currency"] == "BRL"
    assert body["net_worth"] == "1650.00"
    assert body["assets"]["total"] == "1650.00"
    (group,) = body["assets"]["groups"]
    assert group["key"] == "investments"
    assert group["total"] == "1650.00"
    assert [(line["id"], line["amount"]) for line in group["lines"]] == [
        (renda_fixa, "1100.00"),  # largest first
        (previdencia, "550.00"),
    ]
    assert body["liabilities"] == {"total": "0.00", "groups": []}
    assert body["other_currencies"] == []


def test_cash_accounts_stay_out_of_the_first_release(world):
    world.create_account("Renda Fixa", 1000.00)
    world.create_account("Nu Conta", 5000.00, account_type="cash")

    assert world.get_ok(as_of="2023-01-31")["net_worth"] == "1000.00"


def test_net_worth_defaults_to_today(world):
    world.create_account("Renda Fixa", 1000.00)

    body = world.get_ok()

    assert body["as_of"] == date.today().isoformat()
    assert body["net_worth"] == "1000.00"


def test_net_worth_can_look_back(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.add_transaction(renda_fixa, "income", 500.00, "2023-01-10")
    world.save_balance(renda_fixa, "2023-01-31", 1600.00)

    # The deposit is in; January's closing hasn't happened yet.
    assert world.get_ok(as_of="2023-01-15")["net_worth"] == "1500.00"


def test_a_line_says_when_its_balance_was_last_seen(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.save_balance(renda_fixa, "2023-01-31", 1100.00)

    fresh = world.get_ok(as_of="2023-03-07")["assets"]["groups"][0]["lines"][0]
    stale = world.get_ok(as_of="2023-03-08")["assets"]["groups"][0]["lines"][0]

    assert fresh["last_observed_on"] == "2023-01-31"
    assert fresh["is_stale"] is False
    assert stale["is_stale"] is True


def test_an_account_that_was_never_observed_is_stale(world):
    account = world.create_account_without_balance_points("Sem saldo")
    world.add_transaction(account, "income", 200.00, "2023-01-10")

    (line,) = world.get_ok(as_of="2023-01-31")["assets"]["groups"][0]["lines"]

    assert line["amount"] == "200.00"
    assert line["last_observed_on"] is None
    assert line["is_stale"] is True


def test_an_account_holding_nothing_is_not_listed(world):
    world.create_account("Vazia", 0.00)

    body = world.get_ok(as_of="2023-01-31")

    assert body["net_worth"] == "0.00"
    assert body["assets"] == {"total": "0.00", "groups": []}


def test_closing_an_account_does_not_rewrite_the_past(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.save_balance(renda_fixa, "2023-01-31", 1100.00)

    world.update_account(renda_fixa, is_active=False)

    assert world.get_ok(as_of="2023-01-31")["net_worth"] == "1100.00"
    history = world.get_ok("/history", date_from="2023-01-01", date_to="2023-01-31")
    assert history["data"][0]["net_worth"] == "1100.00"


def test_a_deleted_account_never_counts(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)

    world.update_account(renda_fixa, is_deleted=True)

    assert world.get_ok(as_of="2023-01-31")["net_worth"] == "0.00"


def test_another_users_accounts_stay_out(world):
    stranger = User(
        email="net-worth-stranger@example.test",
        full_name="Stranger",
        hashed_password="not-used",
    )
    world.db.add(stranger)
    world.db.flush()
    broker = Broker(user_id=stranger.id, name="Other", colors=["#000000"])
    world.db.add(broker)
    world.db.flush()
    account = Account(
        user_id=stranger.id, broker_id=broker.id, name="Theirs", type="investment"
    )
    world.db.add(account)
    world.db.flush()
    world.db.add(
        BalancePoint(
            account_id=account.id, date=date(2022, 12, 31), balance=Decimal("999.00")
        )
    )
    world.db.commit()

    assert world.get_ok(as_of="2023-01-31")["net_worth"] == "0.00"


def test_other_currencies_are_listed_apart_and_never_added_in(world):
    world.create_account("Renda Fixa", 1000.00)
    nomad = world.create_account("Nomad", 300.00, currency="USD")

    body = world.get_ok(as_of="2023-01-31")

    assert body["net_worth"] == "1000.00"
    (line,) = body["other_currencies"]
    assert (line["id"], line["currency"], line["amount"]) == (nomad, "USD", "300.00")
    period = {"date_from": "2023-01-01", "date_to": "2023-01-31"}
    assert world.get_ok("/history", **period)["data"][0]["net_worth"] == "1000.00"
    assert world.get_ok("/bridge", **period)["ended_with"] == "1000.00"


def test_a_future_date_is_rejected(world):
    tomorrow = date.today() + timedelta(days=1)

    assert world.get(as_of=tomorrow.isoformat()).status_code == 422


# ---- GET /net_worth/history -----------------------------------------------------


def test_history_has_one_point_per_month_end(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.save_balance(renda_fixa, "2023-01-31", 1100.00)
    world.save_balance(renda_fixa, "2023-02-28", 1150.00)

    body = world.get_ok("/history", date_from="2023-01-01", date_to="2023-02-28")

    assert body["data"] == [
        {
            "month": "2023-01",
            "date": "2023-01-31",
            "assets": "1100.00",
            "liabilities": "0.00",
            "net_worth": "1100.00",
        },
        {
            "month": "2023-02",
            "date": "2023-02-28",
            "assets": "1150.00",
            "liabilities": "0.00",
            "net_worth": "1150.00",
        },
    ]
    assert body["meta"] == {"total": 2, "scope": "investments", "currency": "BRL"}


def test_a_month_cut_short_ends_on_date_to(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.add_transaction(renda_fixa, "income", 50.00, "2023-02-05")
    world.add_transaction(renda_fixa, "income", 70.00, "2023-02-20")

    body = world.get_ok("/history", date_from="2023-02-01", date_to="2023-02-10")

    assert [(p["date"], p["net_worth"]) for p in body["data"]] == [
        ("2023-02-10", "1050.00")
    ]


def test_history_stops_today(world):
    world.create_account("Renda Fixa", 1000.00)
    today = date.today()

    body = world.get_ok(
        "/history",
        date_from=today.isoformat(),
        date_to=(today + timedelta(days=90)).isoformat(),
    )

    assert [point["date"] for point in body["data"]] == [today.isoformat()]


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2023-03-01", "date_to": "2023-02-01"},
        {"date_from": "2999-01-01", "date_to": "2999-02-01"},
        {"date_from": "2023-03-01"},
    ],
    ids=["backwards", "future", "incomplete"],
)
@pytest.mark.parametrize("path", ["/history", "/bridge"])
def test_a_bad_range_is_rejected(world, path, params):
    assert world.get(path, **params).status_code == 422


# ---- GET /net_worth/bridge ------------------------------------------------------


def test_the_bridge_splits_what_went_in_from_what_the_market_added(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.add_transaction(renda_fixa, "income", 400.00, "2023-01-15")
    world.add_transaction(renda_fixa, "expense", 100.00, "2023-01-20")
    world.save_balance(renda_fixa, "2023-01-31", 1350.00)

    body = world.get_ok("/bridge", date_from="2023-01-01", date_to="2023-01-31")

    assert body["date_from"] == "2023-01-01"
    assert body["date_to"] == "2023-01-31"
    assert body["scope"] == "investments"
    assert body["currency"] == "BRL"
    assert body["started_with"] == "1000.00"
    assert body["ended_with"] == "1350.00"
    assert body["change"] == "350.00"
    assert [line["key"] for line in body["lines"]] == [
        "deposits",
        "market_growth",
        "opening_balances",
        "unexplained",
    ]
    assert amounts_of(body) == {
        "deposits": "300.00",
        "market_growth": "50.00",
        "opening_balances": "0.00",
        "unexplained": "0.00",
    }


def test_an_ignored_deposit_is_still_a_deposit(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    world.add_transaction(renda_fixa, "income", 400.00, "2023-01-15", ignored=True)
    world.save_balance(renda_fixa, "2023-01-31", 1450.00)

    body = world.get_ok("/bridge", date_from="2023-01-01", date_to="2023-01-31")

    assert amounts_of(body)["deposits"] == "400.00"
    assert amounts_of(body)["market_growth"] == "50.00"


def test_an_account_opened_inside_the_range_is_not_a_gain(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00, opening_date="2023-01-10")
    world.save_balance(renda_fixa, "2023-01-31", 1010.00)

    body = world.get_ok("/bridge", date_from="2023-01-01", date_to="2023-01-31")

    assert body["started_with"] == "0.00"
    assert amounts_of(body) == {
        "deposits": "0.00",
        "market_growth": "10.00",
        "opening_balances": "1000.00",
        "unexplained": "0.00",
    }


@pytest.mark.parametrize(
    "date_from, date_to",
    [
        ("2022-12-31", "2023-03-31"),  # the whole life of both accounts
        ("2023-01-01", "2023-03-31"),  # from the first closing on
        ("2023-02-01", "2023-02-28"),  # exactly one month
        ("2023-01-10", "2023-02-14"),  # starts and ends between closings
        ("2023-02-15", "2023-03-10"),  # a deposit before the range's first closing
        ("2023-03-20", "2023-03-25"),  # nothing happens
    ],
)
def test_the_lines_always_add_up_to_the_change(world, date_from, date_to):
    renda_fixa = world.create_account("Renda Fixa", 1000.00)
    previdencia = world.create_account("Previdência", 500.00)
    world.add_transaction(renda_fixa, "income", 200.00, "2023-01-20")
    world.add_transaction(renda_fixa, "expense", 30.00, "2023-02-10")
    world.add_transaction(renda_fixa, "income", 90.00, "2023-02-20")
    world.add_transaction(previdencia, "income", 40.00, "2023-03-05", ignored=True)
    for account, closings in [
        (renda_fixa, [("2023-01-31", 1215.00), ("2023-02-28", 1300.00)]),
        (previdencia, [("2023-01-31", 505.00), ("2023-03-15", 560.00)]),
    ]:
        for day, balance in closings:
            world.save_balance(account, day, balance)

    body = world.get_ok("/bridge", date_from=date_from, date_to=date_to)

    lines = sum(Decimal(line["amount"]) for line in body["lines"])
    assert Decimal(body["started_with"]) + lines == Decimal(body["ended_with"])
    assert amounts_of(body)["unexplained"] == "0.00"


def test_a_row_dated_before_the_opening_shows_up_as_unexplained(world):
    renda_fixa = world.create_account("Renda Fixa", 1000.00, opening_date="2023-01-10")
    world.add_transaction(renda_fixa, "income", 200.00, "2023-01-05")
    world.save_balance(renda_fixa, "2023-01-31", 1300.00)

    body = world.get_ok("/bridge", date_from="2023-01-01", date_to="2023-01-31")

    assert amounts_of(body)["unexplained"] == "-200.00"
