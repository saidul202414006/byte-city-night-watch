"""Unit tests for the Night Watch feature engine (src/night_watch/features.py).

Owner: A3 (Arif-Sadik). Covers all 8 built-in facts and every `f.*` feature
keyword from the Rule Language §2 table, including window boundaries, current
event inclusion, join keys, distinct typing, floor division and defaults.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from night_watch.features import compute_facts
from night_watch.models import StoredEvent

TZ = timezone(timedelta(hours=6))
BASE = datetime(2026, 12, 10, 23, 30, 0, tzinfo=TZ)


def at(minutes_before: int) -> datetime:
    return BASE - timedelta(minutes=minutes_before)


def stored(
    seq: int,
    event_type: str,
    minutes_before: int,
    payload: dict[str, Any],
    decision: str = "APPROVE",
) -> StoredEvent:
    return StoredEvent(
        seq=seq,
        type=event_type,
        ts=at(minutes_before),
        payload=payload,
        decision=decision,
    )


def current(event_type: str, **fields: Any) -> dict[str, Any]:
    return {"type": event_type, "ts": BASE.isoformat(), **fields}


def customer(
    customer_id: str = "C-1",
    avg_monthly_out: int = 30000,
    home_geo: str = "Rajshahi",
) -> dict[str, Any]:
    return {
        "id": customer_id,
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 100,
        "last_active_days": 1,
        "avg_monthly_out": avg_monthly_out,
        "home_geo": home_geo,
    }


def facts(
    event: dict[str, Any],
    required: set[str],
    history: list[StoredEvent] | None = None,
    balance: int | None = None,
    fraud: set[str] | None = None,
    benadd: dict[tuple[str, str], datetime] | None = None,
) -> dict[str, Any]:
    return compute_facts(
        current_event=event,
        history=history or [],
        required_facts=set(required),
        account_balance=balance,
        confirmed_fraud_payees=fraud or set(),
        last_beneficiary_add_ts=benadd or {},
    )


def test_empty_required_returns_empty() -> None:
    assert facts(current("TRANSFER"), set()) == {}


def test_unknown_and_event_paths_are_not_computed() -> None:
    event = current(
        "TRANSFER",
        account_id="A-1",
        amount=100,
        customer=customer(),
        counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": None},
        geo="Rajshahi",
    )
    result = facts(event, {"f.not_a_feature", "event.amount", "account.balance"}, balance=10)
    assert result == {"account.balance": 10}


# ---------------------------------------------------------------------------
# Built-in facts
# ---------------------------------------------------------------------------


def test_account_balance_money_out_only() -> None:
    money_out = current("TRANSFER", account_id="A-1", amount=100, customer=customer())
    assert facts(money_out, {"account.balance"}, balance=500) == {"account.balance": 500}
    login = current("LOGIN", customer=customer())
    assert facts(login, {"account.balance"}, balance=500) == {"account.balance": None}


def test_txn_hour_dhaka() -> None:
    event = current("MFS_CASHOUT", account_id="A-1", amount=5, customer=customer())
    assert facts(event, {"txn.hour"}) == {"txn.hour": 23}
    utc = {"type": "TRANSFER", "ts": "2026-12-10T18:00:00+00:00", "account_id": "A-1"}
    assert facts(utc, {"txn.hour"}) == {"txn.hour": 0}
    assert facts(current("LOGIN"), {"txn.hour"}) == {"txn.hour": None}


def test_txn_geo_is_home() -> None:
    home = current(
        "TRANSFER",
        account_id="A-1",
        geo="Rajshahi",
        customer=customer(home_geo="Rajshahi"),
    )
    away = current(
        "MFS_CASHOUT",
        account_id="A-1",
        geo="Dhaka",
        customer=customer(home_geo="Rajshahi"),
    )
    card = current("CARD_TXN", account_id="A-1", card_id="K-1", customer=customer())
    assert facts(home, {"txn.geo_is_home"}) == {"txn.geo_is_home": True}
    assert facts(away, {"txn.geo_is_home"}) == {"txn.geo_is_home": False}
    assert facts(card, {"txn.geo_is_home"}) == {"txn.geo_is_home": None}


def test_txn_amount_pct_of_monthly_avg() -> None:
    event = current(
        "TRANSFER",
        account_id="A-1",
        amount=15000,
        customer=customer(avg_monthly_out=30000),
    )
    assert facts(event, {"txn.amount_pct_of_monthly_avg"}) == {
        "txn.amount_pct_of_monthly_avg": 50
    }
    zero_avg = current(
        "TRANSFER",
        account_id="A-1",
        amount=15000,
        customer=customer(avg_monthly_out=0),
    )
    assert facts(zero_avg, {"txn.amount_pct_of_monthly_avg"}) == {
        "txn.amount_pct_of_monthly_avg": 1500000
    }
    assert facts(current("LOGIN"), {"txn.amount_pct_of_monthly_avg"}) == {
        "txn.amount_pct_of_monthly_avg": None
    }


def test_counterparty_is_new() -> None:
    new = current("TRANSFER", counterparty={"account_id": "X-1", "first_seen": None})
    old = current("TRANSFER", counterparty={"account_id": "X-1", "first_seen": "2026-12-01"})
    assert facts(new, {"counterparty.is_new"}) == {"counterparty.is_new": True}
    assert facts(old, {"counterparty.is_new"}) == {"counterparty.is_new": False}
    assert facts(current("MFS_CASHOUT"), {"counterparty.is_new"}) == {
        "counterparty.is_new": None
    }


def test_counterparty_first_seen_days() -> None:
    event = current("TRANSFER", counterparty={"account_id": "X-1", "first_seen": "2026-12-01"})
    assert facts(event, {"counterparty.first_seen_days"}) == {
        "counterparty.first_seen_days": 9
    }
    same_day = current(
        "TRANSFER", counterparty={"account_id": "X-1", "first_seen": "2026-12-10"}
    )
    assert facts(same_day, {"counterparty.first_seen_days"}) == {
        "counterparty.first_seen_days": 0
    }
    null_seen = current(
        "TRANSFER", counterparty={"account_id": "X-1", "first_seen": None}
    )
    assert facts(null_seen, {"counterparty.first_seen_days"}) == {
        "counterparty.first_seen_days": None
    }


def test_counterparty_confirmed_fraud() -> None:
    event = current("TRANSFER", counterparty={"account_id": "X-7"})
    assert facts(event, {"counterparty.confirmed_fraud"}, fraud={"X-7"}) == {
        "counterparty.confirmed_fraud": True
    }
    assert facts(event, {"counterparty.confirmed_fraud"}, fraud={"X-9"}) == {
        "counterparty.confirmed_fraud": False
    }
    assert facts(current("LOGIN"), {"counterparty.confirmed_fraud"}) == {
        "counterparty.confirmed_fraud": None
    }


def test_counterparty_mins_since_beneficiary_add() -> None:
    event = current(
        "TRANSFER",
        customer=customer("C-1"),
        counterparty={"account_id": "X-1"},
    )
    benadd = {("C-1", "X-1"): at(30)}
    assert facts(event, {"counterparty.mins_since_beneficiary_add"}, benadd=benadd) == {
        "counterparty.mins_since_beneficiary_add": 30
    }
    assert facts(event, {"counterparty.mins_since_beneficiary_add"}) == {
        "counterparty.mins_since_beneficiary_add": None
    }


# ---------------------------------------------------------------------------
# Plain window counts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("keyword", "counter_type", "key_field", "minutes"),
    [
        ("f.bills_20m", "BILL_PAY", "account_id", 20),
        ("f.card_30m", "CARD_TXN", "card_id", 30),
        ("f.card_cnt_5m", "CARD_TXN", "card_id", 5),
        ("f.card_count_10m", "CARD_TXN", "card_id", 10),
        ("f.card_txn_15m", "CARD_TXN", "card_id", 15),
        ("f.cashouts_10m", "MFS_CASHOUT", "account_id", 10),
    ],
)
def test_plain_count_window(
    keyword: str,
    counter_type: str,
    key_field: str,
    minutes: int,
) -> None:
    history = [
        stored(1, counter_type, minutes, {key_field: "K"}),
        stored(2, counter_type, 1, {key_field: "K"}),
        stored(3, counter_type, minutes + 1, {key_field: "K"}),
        stored(4, counter_type, 1, {key_field: "OTHER"}),
        stored(5, "LOGIN", 1, {key_field: "K"}),
    ]
    current_type = "CARD_TXN" if key_field == "card_id" else "TRANSFER"
    event = current(current_type, **{key_field: "K"})
    assert facts(event, {keyword}, history) == {keyword: 2}


def test_cash_count_60m_uses_customer_id() -> None:
    history = [
        stored(1, "MFS_CASHOUT", 10, {"customer": {"id": "C-1"}}),
        stored(2, "MFS_CASHOUT", 60, {"customer": {"id": "C-1"}}),
        stored(3, "MFS_CASHOUT", 61, {"customer": {"id": "C-1"}}),
        stored(4, "MFS_CASHOUT", 10, {"customer": {"id": "C-2"}}),
    ]
    event = current("TRANSFER", customer=customer("C-1"))
    assert facts(event, {"f.cash_count_60m"}, history) == {"f.cash_count_60m": 2}


@pytest.mark.parametrize(
    ("keyword", "minutes"),
    [
        ("f.out_count_10m", 10),
        ("f.out_count_15m", 15),
        ("f.out_count_20m", 20),
        ("f.out_count_25m", 25),
        ("f.out_count_30m", 30),
        ("f.out_cnt_60m", 60),
    ],
)
def test_out_count_windows(keyword: str, minutes: int) -> None:
    history = [
        stored(1, "TRANSFER", minutes, {"account_id": "A-1"}),
        stored(2, "BILL_PAY", 1, {"account_id": "A-1"}),
        stored(3, "MFS_CASHOUT", minutes + 1, {"account_id": "A-1"}),
        stored(4, "CARD_TXN", 1, {"account_id": "A-2"}),
        stored(5, "LOGIN", 1, {"account_id": "A-1"}),
    ]
    event = current("TRANSFER", account_id="A-1", amount=999)
    assert facts(event, {keyword}, history) == {keyword: 2}


# ---------------------------------------------------------------------------
# Filtered window counts
# ---------------------------------------------------------------------------


def test_dev_big_60m() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"device_id": "D-1", "amount": 10000}),
        stored(2, "MFS_CASHOUT", 20, {"device_id": "D-1", "amount": 9999}),
        stored(3, "TRANSFER", 30, {"device_id": "D-1", "amount": 20000}),
        stored(4, "TRANSFER", 10, {"device_id": "D-2", "amount": 50000}),
        stored(5, "TRANSFER", 61, {"device_id": "D-1", "amount": 50000}),
        stored(6, "LOGIN", 10, {"device_id": "D-1", "amount": 50000}),
    ]
    event = current("TRANSFER", device_id="D-1")
    assert facts(event, {"f.dev_big_60m"}, history) == {"f.dev_big_60m": 2}


def test_dev_fail_30m() -> None:
    history = [
        stored(1, "LOGIN", 10, {"device_id": "D-1", "success": False}),
        stored(2, "LOGIN", 30, {"device_id": "D-1", "success": False}),
        stored(3, "LOGIN", 10, {"device_id": "D-1", "success": True}),
        stored(4, "LOGIN", 10, {"device_id": "D-2", "success": False}),
        stored(5, "LOGIN", 31, {"device_id": "D-1", "success": False}),
        stored(6, "TRANSFER", 10, {"device_id": "D-1", "success": False}),
    ]
    event = current("LOGIN", device_id="D-1")
    assert facts(event, {"f.dev_fail_30m"}, history) == {"f.dev_fail_30m": 2}


@pytest.mark.parametrize(
    ("keyword", "minutes"),
    [
        ("f.failed_logins_20m", 20),
        ("f.failed_logins_30m", 30),
        ("f.failed_logins_45m", 45),
        ("f.failed_logins_60m", 60),
    ],
)
def test_failed_logins_windows(keyword: str, minutes: int) -> None:
    history = [
        stored(1, "LOGIN", minutes, {"customer": {"id": "C-1"}, "success": False}),
        stored(2, "LOGIN", 1, {"customer": {"id": "C-1"}, "success": False}),
        stored(3, "LOGIN", 1, {"customer": {"id": "C-1"}, "success": True}),
        stored(4, "LOGIN", 1, {"customer": {"id": "C-2"}, "success": False}),
        stored(5, "LOGIN", minutes + 1, {"customer": {"id": "C-1"}, "success": False}),
        stored(6, "TRANSFER", 1, {"customer": {"id": "C-1"}, "success": False}),
    ]
    event = current("TRANSFER", customer=customer("C-1"))
    assert facts(event, {keyword}, history) == {keyword: 2}


def test_failed_25m() -> None:
    history = [
        stored(1, "LOGIN", 25, {"customer": {"id": "C-1"}, "success": False}),
        stored(2, "LOGIN", 24, {"customer": {"id": "C-1"}, "success": False}),
        stored(3, "LOGIN", 26, {"customer": {"id": "C-1"}, "success": False}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.failed_25m"}, history) == {"f.failed_25m": 2}


def test_small_card_10m() -> None:
    history = [
        stored(1, "CARD_TXN", 1, {"card_id": "K-1", "amount": 100}),
        stored(2, "CARD_TXN", 2, {"card_id": "K-1", "amount": 101}),
        stored(3, "CARD_TXN", 3, {"card_id": "K-1", "amount": 1}),
        stored(4, "CARD_TXN", 4, {"card_id": "K-2", "amount": 50}),
        stored(5, "CARD_TXN", 11, {"card_id": "K-1", "amount": 50}),
    ]
    event = current("CARD_TXN", card_id="K-1")
    assert facts(event, {"f.small_card_10m"}, history) == {"f.small_card_10m": 2}


# ---------------------------------------------------------------------------
# Distinct window counts
# ---------------------------------------------------------------------------


def test_agents_90m_distinct_and_current() -> None:
    history = [
        stored(1, "MFS_CASHOUT", 10, {"account_id": "A-1", "agent_id": "AG-1"}),
        stored(2, "MFS_CASHOUT", 20, {"account_id": "A-1", "agent_id": "AG-2"}),
        stored(3, "MFS_CASHOUT", 30, {"account_id": "A-1", "agent_id": "AG-1"}),
        stored(4, "MFS_CASHOUT", 25, {"account_id": "A-2", "agent_id": "AG-3"}),
        stored(5, "MFS_CASHOUT", 91, {"account_id": "A-1", "agent_id": "AG-9"}),
    ]
    event = current("MFS_CASHOUT", account_id="A-1", agent_id="AG-3")
    assert facts(event, {"f.agents_90m"}, history) == {"f.agents_90m": 3}


def test_agents_90m_distinguishes_types() -> None:
    history = [
        stored(1, "MFS_CASHOUT", 10, {"account_id": "A-1", "agent_id": 1}),
        stored(2, "MFS_CASHOUT", 11, {"account_id": "A-1", "agent_id": "1"}),
    ]
    event = current("MFS_CASHOUT", account_id="A-1", agent_id=1)
    assert facts(event, {"f.agents_90m"}, history) == {"f.agents_90m": 2}


def test_cp_senders_30m_includes_current_distinct_accounts() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"counterparty": {"account_id": "X-1"}, "account_id": "A-1"}),
        stored(2, "TRANSFER", 20, {"counterparty": {"account_id": "X-1"}, "account_id": "A-2"}),
        stored(3, "TRANSFER", 25, {"counterparty": {"account_id": "X-1"}, "account_id": "A-1"}),
        stored(4, "TRANSFER", 10, {"counterparty": {"account_id": "X-2"}, "account_id": "A-3"}),
        stored(5, "TRANSFER", 31, {"counterparty": {"account_id": "X-1"}, "account_id": "A-4"}),
    ]
    event = current(
        "TRANSFER",
        counterparty={"account_id": "X-1"},
        account_id="A-4",
        amount=100,
    )
    assert facts(event, {"f.cp_senders_30m"}, history) == {"f.cp_senders_30m": 3}


def test_cp_senders_missing_join_key_is_none() -> None:
    event = current("TRANSFER", account_id="A-1")
    assert facts(event, {"f.cp_senders_30m"}) == {"f.cp_senders_30m": None}


def test_dev_people_60m_distinct_customers() -> None:
    history = [
        stored(1, "LOGIN", 10, {"device_id": "D-1", "customer": {"id": "C-1"}}),
        stored(2, "TRANSFER", 20, {"device_id": "D-1", "customer": {"id": "C-2"}}),
        stored(3, "LOGIN", 30, {"device_id": "D-1", "customer": {"id": "C-1"}}),
        stored(4, "LOGIN", 10, {"device_id": "D-2", "customer": {"id": "C-3"}}),
        stored(5, "LOGIN", 61, {"device_id": "D-1", "customer": {"id": "C-4"}}),
    ]
    event = current("LOGIN", device_id="D-1")
    assert facts(event, {"f.dev_people_60m"}, history) == {"f.dev_people_60m": 2}


def test_devices_60m_distinct_devices() -> None:
    history = [
        stored(1, "LOGIN", 10, {"customer": {"id": "C-1"}, "device_id": "D-1"}),
        stored(2, "LOGIN", 20, {"customer": {"id": "C-1"}, "device_id": "D-2"}),
        stored(3, "LOGIN", 30, {"customer": {"id": "C-1"}, "device_id": "D-1"}),
        stored(4, "LOGIN", 10, {"customer": {"id": "C-2"}, "device_id": "D-3"}),
        stored(5, "LOGIN", 61, {"customer": {"id": "C-1"}, "device_id": "D-4"}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.devices_60m"}, history) == {"f.devices_60m": 2}


def test_payers_60m_excludes_current() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"counterparty": {"account_id": "X-1"}, "account_id": "A-1"}),
        stored(2, "TRANSFER", 20, {"counterparty": {"account_id": "X-1"}, "account_id": "A-2"}),
        stored(3, "TRANSFER", 30, {"counterparty": {"account_id": "X-1"}, "account_id": "A-1"}),
        stored(4, "TRANSFER", 61, {"counterparty": {"account_id": "X-1"}, "account_id": "A-3"}),
    ]
    event = current(
        "TRANSFER",
        counterparty={"account_id": "X-1"},
        account_id="A-4",
        amount=100,
    )
    assert facts(event, {"f.payers_60m"}, history) == {"f.payers_60m": 2}


def test_senders_15m_includes_current() -> None:
    history = [
        stored(1, "TRANSFER", 15, {"counterparty": {"account_id": "X-1"}, "account_id": "A-1"}),
        stored(2, "TRANSFER", 5, {"counterparty": {"account_id": "X-1"}, "account_id": "A-2"}),
        stored(3, "TRANSFER", 16, {"counterparty": {"account_id": "X-1"}, "account_id": "A-3"}),
    ]
    event = current(
        "TRANSFER",
        counterparty={"account_id": "X-1"},
        account_id="A-3",
        amount=100,
    )
    assert facts(event, {"f.senders_15m"}, history) == {"f.senders_15m": 3}


def test_senders_to_cp_60m_includes_current() -> None:
    history = [
        stored(1, "TRANSFER", 60, {"counterparty": {"account_id": "X-1"}, "account_id": "A-1"}),
        stored(2, "TRANSFER", 61, {"counterparty": {"account_id": "X-1"}, "account_id": "A-2"}),
    ]
    event = current(
        "TRANSFER",
        counterparty={"account_id": "X-1"},
        account_id="A-2",
        amount=100,
    )
    assert facts(event, {"f.senders_to_cp_60m"}, history) == {"f.senders_to_cp_60m": 2}


# ---------------------------------------------------------------------------
# Max window features
# ---------------------------------------------------------------------------


def test_card_max_120m_includes_current() -> None:
    history = [
        stored(1, "CARD_TXN", 10, {"card_id": "K-1", "amount": 500}),
        stored(2, "CARD_TXN", 60, {"card_id": "K-1", "amount": 900}),
        stored(3, "CARD_TXN", 121, {"card_id": "K-1", "amount": 5000}),
        stored(4, "CARD_TXN", 10, {"card_id": "K-2", "amount": 9999}),
    ]
    event = current("CARD_TXN", card_id="K-1", amount=700)
    assert facts(event, {"f.card_max_120m"}, history) == {"f.card_max_120m": 900}
    bigger = current("CARD_TXN", card_id="K-1", amount=950)
    assert facts(bigger, {"f.card_max_120m"}, history) == {"f.card_max_120m": 950}


def test_card_max_30m_excludes_current_and_defaults_none() -> None:
    history = [
        stored(1, "CARD_TXN", 10, {"card_id": "K-1", "amount": 500}),
        stored(2, "CARD_TXN", 31, {"card_id": "K-1", "amount": 9999}),
    ]
    event = current("CARD_TXN", card_id="K-1", amount=1000)
    assert facts(event, {"f.card_max_30m"}, history) == {"f.card_max_30m": 500}
    assert facts(event, {"f.card_max_30m"}) == {"f.card_max_30m": None}


def test_cash_max_45m() -> None:
    history = [
        stored(1, "MFS_CASHOUT", 10, {"account_id": "A-1", "amount": 100}),
        stored(2, "MFS_CASHOUT", 45, {"account_id": "A-1", "amount": 250}),
        stored(3, "MFS_CASHOUT", 46, {"account_id": "A-1", "amount": 999}),
        stored(4, "MFS_CASHOUT", 10, {"account_id": "A-2", "amount": 999}),
    ]
    event = current("MFS_CASHOUT", account_id="A-1", amount=9999)
    assert facts(event, {"f.cash_max_45m"}, history) == {"f.cash_max_45m": 250}


def test_tr_max_60m() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"account_id": "A-1", "amount": 100}),
        stored(2, "TRANSFER", 60, {"account_id": "A-1", "amount": 400}),
        stored(3, "TRANSFER", 61, {"account_id": "A-1", "amount": 9000}),
        stored(4, "MFS_CASHOUT", 10, {"account_id": "A-1", "amount": 9000}),
    ]
    event = current("TRANSFER", account_id="A-1", amount=9999)
    assert facts(event, {"f.tr_max_60m"}, history) == {"f.tr_max_60m": 400}


# ---------------------------------------------------------------------------
# Sum window features
# ---------------------------------------------------------------------------


def test_cust_amt_60m_skips_missing_amounts_and_current() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"customer": {"id": "C-1"}, "amount": 100}),
        stored(2, "LOGIN", 20, {"customer": {"id": "C-1"}}),
        stored(3, "TRANSFER", 20, {"customer": {"id": "C-2"}, "amount": 200}),
        stored(4, "TRANSFER", 60, {"customer": {"id": "C-1"}, "amount": 50}),
        stored(5, "TRANSFER", 61, {"customer": {"id": "C-1"}, "amount": 500}),
    ]
    event = current("TRANSFER", customer=customer("C-1"), amount=1000)
    assert facts(event, {"f.cust_amt_60m"}, history) == {"f.cust_amt_60m": 150}


def test_out_new_sum_90m_missing_or_null_first_seen() -> None:
    history = [
        stored(
            1,
            "TRANSFER",
            10,
            {"account_id": "A-1", "amount": 100, "counterparty": {"first_seen": None}},
        ),
        stored(
            2,
            "TRANSFER",
            20,
            {"account_id": "A-1", "amount": 200, "counterparty": {}},
        ),
        stored(
            3,
            "TRANSFER",
            30,
            {
                "account_id": "A-1",
                "amount": 400,
                "counterparty": {"first_seen": "2026-12-01"},
            },
        ),
        stored(4, "MFS_CASHOUT", 10, {"account_id": "A-1", "amount": 900}),
        stored(
            5,
            "TRANSFER",
            91,
            {"account_id": "A-1", "amount": 900, "counterparty": {"first_seen": None}},
        ),
    ]
    event = current("TRANSFER", account_id="A-1", amount=1000)
    assert facts(event, {"f.out_new_sum_90m"}, history) == {"f.out_new_sum_90m": 300}


def test_out_sum_30m_inc_includes_current() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"account_id": "A-1", "amount": 100}),
        stored(2, "CARD_TXN", 30, {"account_id": "A-1", "amount": 50}),
        stored(3, "BILL_PAY", 31, {"account_id": "A-1", "amount": 900}),
        stored(4, "MFS_CASHOUT", 10, {"account_id": "A-2", "amount": 900}),
    ]
    event = current("TRANSFER", account_id="A-1", amount=200)
    assert facts(event, {"f.out_sum_30m_inc"}, history) == {"f.out_sum_30m_inc": 350}


@pytest.mark.parametrize(
    ("keyword", "minutes"),
    [
        ("f.out_sum_15m", 15),
        ("f.out_sum_30m", 30),
        ("f.out_sum_60m", 60),
        ("f.out_sum_90m", 90),
    ],
)
def test_out_sum_windows_exclude_current(keyword: str, minutes: int) -> None:
    history = [
        stored(1, "TRANSFER", minutes, {"account_id": "A-1", "amount": 100}),
        stored(2, "MFS_CASHOUT", 1, {"account_id": "A-1", "amount": 25}),
        stored(3, "CARD_TXN", minutes + 1, {"account_id": "A-1", "amount": 900}),
        stored(4, "BILL_PAY", 1, {"account_id": "A-2", "amount": 900}),
    ]
    event = current("TRANSFER", account_id="A-1", amount=1000)
    assert facts(event, {keyword}, history) == {keyword: 125}


# ---------------------------------------------------------------------------
# Latest-value features
# ---------------------------------------------------------------------------


def test_last_memo_latest_earlier_transfer() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"account_id": "A-1", "memo": "old"}),
        stored(2, "TRANSFER", 5, {"account_id": "A-1", "memo": "new"}),
        stored(3, "MFS_CASHOUT", 1, {"account_id": "A-1", "memo": "cash"}),
        stored(4, "TRANSFER", 2, {"account_id": "A-2", "memo": "other"}),
    ]
    event = current("TRANSFER", account_id="A-1")
    assert facts(event, {"f.last_memo"}, history) == {"f.last_memo": "new"}
    assert facts(event, {"f.last_memo"}) == {"f.last_memo": None}


def test_last_memo_none_when_latest_has_no_memo() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"account_id": "A-1", "memo": "old"}),
        stored(2, "TRANSFER", 5, {"account_id": "A-1"}),
    ]
    event = current("TRANSFER", account_id="A-1")
    assert facts(event, {"f.last_memo"}, history) == {"f.last_memo": None}


def test_last_out_memo_mixes_transfer_and_cashout() -> None:
    history = [
        stored(1, "TRANSFER", 10, {"account_id": "A-1", "memo": "transfer"}),
        stored(2, "MFS_CASHOUT", 5, {"account_id": "A-1", "memo": "cash"}),
        stored(3, "BILL_PAY", 1, {"account_id": "A-1", "memo": "bill"}),
    ]
    event = current("TRANSFER", account_id="A-1")
    assert facts(event, {"f.last_out_memo"}, history) == {"f.last_out_memo": "cash"}


def test_last_reset_method() -> None:
    history = [
        stored(1, "PASSWORD_RESET", 10, {"customer": {"id": "C-1"}, "method": "SMS_OTP"}),
        stored(2, "PASSWORD_RESET", 5, {"customer": {"id": "C-1"}, "method": "CALL_CENTER"}),
        stored(3, "PASSWORD_RESET", 1, {"customer": {"id": "C-2"}, "method": "OTHER"}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.last_reset_method"}, history) == {
        "f.last_reset_method": "CALL_CENTER"
    }


def test_new_device() -> None:
    history = [
        stored(1, "DEVICE_CHANGE", 10, {"customer": {"id": "C-1"}, "new_device_id": "D-1"}),
        stored(2, "DEVICE_CHANGE", 5, {"customer": {"id": "C-1"}, "new_device_id": "D-2"}),
        stored(3, "DEVICE_CHANGE", 1, {"customer": {"id": "C-2"}, "new_device_id": "D-9"}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.new_device"}, history) == {"f.new_device": "D-2"}


# ---------------------------------------------------------------------------
# Minutes-since features
# ---------------------------------------------------------------------------


def test_mins_since_device_change() -> None:
    history = [
        stored(1, "DEVICE_CHANGE", 45, {"customer": {"id": "C-1"}}),
        stored(2, "DEVICE_CHANGE", 10, {"customer": {"id": "C-2"}}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.mins_since_device_change"}, history) == {
        "f.mins_since_device_change": 45
    }


def test_mins_since_fail_ignores_successful_login() -> None:
    history = [
        stored(1, "LOGIN", 20, {"customer": {"id": "C-1"}, "success": False}),
        stored(2, "LOGIN", 1, {"customer": {"id": "C-1"}, "success": True}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.mins_since_fail"}, history) == {"f.mins_since_fail": 20}
    assert facts(event, {"f.mins_since_fail"}) == {"f.mins_since_fail": None}


def test_mins_since_login_ignores_failed_login() -> None:
    history = [
        stored(1, "LOGIN", 7, {"customer": {"id": "C-1"}, "success": True}),
        stored(2, "LOGIN", 1, {"customer": {"id": "C-1"}, "success": False}),
    ]
    event = current("TRANSFER", customer=customer("C-1"))
    assert facts(event, {"f.mins_since_login"}, history) == {"f.mins_since_login": 7}


def test_mins_since_out_all_outgoing_types() -> None:
    history = [
        stored(1, "TRANSFER", 30, {"account_id": "A-1"}),
        stored(2, "BILL_PAY", 12, {"account_id": "A-1"}),
        stored(3, "LOGIN", 1, {"account_id": "A-1"}),
    ]
    event = current("TRANSFER", account_id="A-1")
    assert facts(event, {"f.mins_since_out"}, history) == {"f.mins_since_out": 12}


def test_mins_since_reset() -> None:
    history = [
        stored(1, "PASSWORD_RESET", 33, {"customer": {"id": "C-1"}}),
        stored(2, "PASSWORD_RESET", 5, {"customer": {"id": "C-2"}}),
    ]
    event = current("LOGIN", customer=customer("C-1"))
    assert facts(event, {"f.mins_since_reset"}, history) == {"f.mins_since_reset": 33}


def test_mins_since_sim_swap() -> None:
    history = [
        stored(1, "SIM_SWAP", 15, {"customer": {"id": "C-1"}}),
        stored(2, "SIM_SWAP", 5, {"customer": {"id": "C-2"}}),
    ]
    event = current("TRANSFER", customer=customer("C-1"))
    assert facts(event, {"f.mins_since_sim_swap"}, history) == {
        "f.mins_since_sim_swap": 15
    }


# ---------------------------------------------------------------------------
# Missing-join-key behavior across feature families
# ---------------------------------------------------------------------------


def test_missing_join_key_returns_none() -> None:
    event = current("TRANSFER", amount=100, customer=customer("C-1"))
    result = facts(
        event,
        {
            "f.card_30m",
            "f.cashouts_10m",
            "f.out_cnt_60m",
            "f.senders_15m",
            "f.dev_people_60m",
        },
    )
    assert result == {
        "f.card_30m": None,
        "f.cashouts_10m": None,
        "f.out_cnt_60m": None,
        "f.senders_15m": None,
        "f.dev_people_60m": None,
    }
