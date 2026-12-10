"""Built-in facts and rolling-window feature computation.

Owner: A3 (Arif-Sadik).
Interface contract: docs/contract.md §6.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Sequence

from night_watch.models import MONEY_OUT_TYPES, StoredEvent

DHANIA_TZ = timezone(timedelta(hours=6))


class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:
        return "<missing>"


_MISSING = _Missing()


_T_TRANSFER = frozenset({"TRANSFER"})
_T_MFS = frozenset({"MFS_CASHOUT"})
_T_CARD = frozenset({"CARD_TXN"})
_T_BILL = frozenset({"BILL_PAY"})
_T_LOGIN = frozenset({"LOGIN"})
_T_RESET = frozenset({"PASSWORD_RESET"})
_T_DEVICE_CHANGE = frozenset({"DEVICE_CHANGE"})
_T_SIM_SWAP = frozenset({"SIM_SWAP"})
_T_OUT = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=DHANIA_TZ)
    return dt


def _parse_ts(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _ensure_aware(value)
    if isinstance(value, str):
        try:
            return _ensure_aware(datetime.fromisoformat(value))
        except ValueError:
            return None
    return None


def _get_path(obj: Any, *path: str) -> Any:
    cur = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return _MISSING
        cur = cur[key]
    return cur


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _present(value: Any) -> bool:
    return value is not _MISSING and value is not None


def _join_key(obj: dict[str, Any], path: tuple[str, ...]) -> Any:
    value = _get_path(obj, *path)
    return _MISSING if not _present(value) else value


def _amount_at_least(payload: dict[str, Any], threshold: int) -> bool:
    amount = _get_path(payload, "amount")
    return _is_int(amount) and amount >= threshold


def _amount_at_most(payload: dict[str, Any], threshold: int) -> bool:
    amount = _get_path(payload, "amount")
    return _is_int(amount) and amount <= threshold


def _success_is_false(payload: dict[str, Any]) -> bool:
    return _get_path(payload, "success") is False


def _success_is_true(payload: dict[str, Any]) -> bool:
    return _get_path(payload, "success") is True


def _first_seen_missing(payload: dict[str, Any]) -> bool:
    first_seen = _get_path(payload, "counterparty", "first_seen")
    return first_seen is _MISSING or first_seen is None


@dataclass(slots=True)
class _Context:
    event: dict[str, Any]
    history: Sequence[StoredEvent]
    t: datetime | None
    balance: int | None
    confirmed_fraud_payees: set[str]
    last_beneficiary_add_ts: dict[tuple[str, str], datetime]
    etype: Any


def _count_window(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    minutes: int,
    predicate: Callable[[dict[str, Any]], bool] | None = None,
    include_current: bool = False,
) -> int | None:
    current_key = _join_key(ctx.event, key_path)
    if current_key is _MISSING or ctx.t is None:
        return None
    lower = ctx.t - timedelta(minutes=minutes)
    count = 0
    for past in ctx.history:
        if past.type not in types:
            continue
        if _join_key(past.payload, key_path) != current_key:
            continue
        past_ts = _ensure_aware(past.ts)
        if not (lower <= past_ts <= ctx.t):
            continue
        if predicate is not None and not predicate(past.payload):
            continue
        count += 1
    if include_current and ctx.etype in types:
        if predicate is None or predicate(ctx.event):
            count += 1
    return count


def _distinct_window(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    value_path: tuple[str, ...],
    minutes: int,
    include_current: bool = False,
) -> int | None:
    current_key = _join_key(ctx.event, key_path)
    if current_key is _MISSING or ctx.t is None:
        return None
    lower = ctx.t - timedelta(minutes=minutes)
    seen: set[tuple[type, Any]] = set()
    for past in ctx.history:
        if past.type not in types:
            continue
        if _join_key(past.payload, key_path) != current_key:
            continue
        past_ts = _ensure_aware(past.ts)
        if not (lower <= past_ts <= ctx.t):
            continue
        value = _get_path(past.payload, *value_path)
        if not _present(value):
            continue
        seen.add((type(value), value))
    if include_current and ctx.etype in types:
        value = _get_path(ctx.event, *value_path)
        if _present(value):
            seen.add((type(value), value))
    return len(seen)


def _max_window(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    minutes: int,
    include_current: bool = False,
) -> int | None:
    current_key = _join_key(ctx.event, key_path)
    if current_key is _MISSING or ctx.t is None:
        return None
    lower = ctx.t - timedelta(minutes=minutes)
    best: int | None = None
    for past in ctx.history:
        if past.type not in types:
            continue
        if _join_key(past.payload, key_path) != current_key:
            continue
        past_ts = _ensure_aware(past.ts)
        if not (lower <= past_ts <= ctx.t):
            continue
        amount = _get_path(past.payload, "amount")
        if not _is_int(amount):
            continue
        if best is None or amount > best:
            best = amount
    if include_current and ctx.etype in types:
        amount = _get_path(ctx.event, "amount")
        if _is_int(amount) and (best is None or amount > best):
            best = amount
    return best


def _sum_window(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    minutes: int,
    include_current: bool = False,
    predicate: Callable[[dict[str, Any]], bool] | None = None,
) -> int | None:
    current_key = _join_key(ctx.event, key_path)
    if current_key is _MISSING or ctx.t is None:
        return None
    lower = ctx.t - timedelta(minutes=minutes)
    total = 0
    for past in ctx.history:
        if past.type not in types:
            continue
        if _join_key(past.payload, key_path) != current_key:
            continue
        past_ts = _ensure_aware(past.ts)
        if not (lower <= past_ts <= ctx.t):
            continue
        if predicate is not None and not predicate(past.payload):
            continue
        amount = _get_path(past.payload, "amount")
        if not _is_int(amount):
            continue
        total += amount
    if include_current and ctx.etype in types:
        if predicate is None or predicate(ctx.event):
            amount = _get_path(ctx.event, "amount")
            if _is_int(amount):
                total += amount
    return total


def _latest(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    predicate: Callable[[dict[str, Any]], bool] | None = None,
) -> tuple[dict[str, Any], datetime] | None:
    current_key = _join_key(ctx.event, key_path)
    if current_key is _MISSING or ctx.t is None:
        return None
    best: tuple[dict[str, Any], datetime, int] | None = None
    for past in ctx.history:
        if past.type not in types:
            continue
        if _join_key(past.payload, key_path) != current_key:
            continue
        past_ts = _ensure_aware(past.ts)
        if past_ts > ctx.t:
            continue
        if predicate is not None and not predicate(past.payload):
            continue
        if best is None or (past_ts, past.seq) > (best[1], best[2]):
            best = (past.payload, past_ts, past.seq)
    if best is None:
        return None
    return best[0], best[1]


def _latest_value(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    value_path: tuple[str, ...],
    predicate: Callable[[dict[str, Any]], bool] | None = None,
) -> Any:
    latest = _latest(ctx, types, key_path, predicate)
    if latest is None:
        return None
    value = _get_path(latest[0], *value_path)
    return None if not _present(value) else value


def _mins_since(
    ctx: _Context,
    types: frozenset[str],
    key_path: tuple[str, ...],
    predicate: Callable[[dict[str, Any]], bool] | None = None,
) -> int | None:
    latest = _latest(ctx, types, key_path, predicate)
    if latest is None or ctx.t is None:
        return None
    return int((ctx.t - latest[1]).total_seconds()) // 60


def _fact_balance(ctx: _Context) -> Any:
    if ctx.etype not in MONEY_OUT_TYPES:
        return None
    return ctx.balance


def _fact_hour(ctx: _Context) -> Any:
    if ctx.etype not in MONEY_OUT_TYPES or ctx.t is None:
        return None
    return ctx.t.astimezone(DHANIA_TZ).hour


def _fact_geo_is_home(ctx: _Context) -> Any:
    if ctx.etype not in ("TRANSFER", "MFS_CASHOUT"):
        return None
    geo = _get_path(ctx.event, "geo")
    home = _get_path(ctx.event, "customer", "home_geo")
    if not _present(geo) or not _present(home):
        return None
    return geo == home


def _fact_amount_pct(ctx: _Context) -> Any:
    if ctx.etype not in MONEY_OUT_TYPES:
        return None
    amount = _get_path(ctx.event, "amount")
    average = _get_path(ctx.event, "customer", "avg_monthly_out")
    if not _is_int(amount) or not _is_int(average):
        return None
    return (amount * 100) // max(1, average)


def _fact_cp_is_new(ctx: _Context) -> Any:
    if ctx.etype != "TRANSFER":
        return None
    first_seen = _get_path(ctx.event, "counterparty", "first_seen")
    if first_seen is _MISSING:
        return None
    return first_seen is None


def _fact_first_seen_days(ctx: _Context) -> Any:
    if ctx.etype != "TRANSFER" or ctx.t is None:
        return None
    first_seen = _get_path(ctx.event, "counterparty", "first_seen")
    if not _present(first_seen):
        return None
    if isinstance(first_seen, date) and not isinstance(first_seen, datetime):
        first_seen_date = first_seen
    elif isinstance(first_seen, str):
        try:
            first_seen_date = date.fromisoformat(first_seen)
        except ValueError:
            return None
    else:
        return None
    today = ctx.t.astimezone(DHANIA_TZ).date()
    return (today - first_seen_date).days


def _fact_confirmed_fraud(ctx: _Context) -> Any:
    if ctx.etype != "TRANSFER":
        return None
    payee = _join_key(ctx.event, ("counterparty", "account_id"))
    if payee is _MISSING:
        return None
    return payee in ctx.confirmed_fraud_payees


def _fact_mins_since_beneficiary_add(ctx: _Context) -> Any:
    if ctx.etype != "TRANSFER" or ctx.t is None:
        return None
    customer = _join_key(ctx.event, ("customer", "id"))
    payee = _join_key(ctx.event, ("counterparty", "account_id"))
    if customer is _MISSING or payee is _MISSING:
        return None
    added = ctx.last_beneficiary_add_ts.get((customer, payee))
    if added is None:
        return None
    return int((ctx.t - _ensure_aware(added)).total_seconds()) // 60


_BUILTIN: dict[str, Callable[[_Context], Any]] = {
    "account.balance": _fact_balance,
    "txn.hour": _fact_hour,
    "txn.geo_is_home": _fact_geo_is_home,
    "txn.amount_pct_of_monthly_avg": _fact_amount_pct,
    "counterparty.is_new": _fact_cp_is_new,
    "counterparty.first_seen_days": _fact_first_seen_days,
    "counterparty.confirmed_fraud": _fact_confirmed_fraud,
    "counterparty.mins_since_beneficiary_add": _fact_mins_since_beneficiary_add,
}


_COUNT_SPECS: dict[str, tuple[frozenset[str], tuple[str, ...], int]] = {
    "f.bills_20m": (_T_BILL, ("account_id",), 20),
    "f.card_30m": (_T_CARD, ("card_id",), 30),
    "f.card_cnt_5m": (_T_CARD, ("card_id",), 5),
    "f.card_count_10m": (_T_CARD, ("card_id",), 10),
    "f.card_txn_15m": (_T_CARD, ("card_id",), 15),
    "f.cash_count_60m": (_T_MFS, ("customer", "id"), 60),
    "f.cashouts_10m": (_T_MFS, ("account_id",), 10),
    "f.out_cnt_60m": (_T_OUT, ("account_id",), 60),
}
for _n in (10, 15, 20, 25, 30):
    _COUNT_SPECS[f"f.out_count_{_n}m"] = (_T_OUT, ("account_id",), _n)


_DISTINCT_SPECS: dict[str, tuple[frozenset[str], tuple[str, ...], tuple[str, ...], int, bool]] = {
    "f.agents_90m": (_T_MFS, ("account_id",), ("agent_id",), 90, True),
    "f.cp_senders_30m": (_T_TRANSFER, ("counterparty", "account_id"), ("account_id",), 30, True),
    "f.dev_people_60m": (
        frozenset({"LOGIN", "TRANSFER"}),
        ("device_id",),
        ("customer", "id"),
        60,
        False,
    ),
    "f.devices_60m": (_T_LOGIN, ("customer", "id"), ("device_id",), 60, False),
    "f.payers_60m": (_T_TRANSFER, ("counterparty", "account_id"), ("account_id",), 60, False),
    "f.senders_15m": (_T_TRANSFER, ("counterparty", "account_id"), ("account_id",), 15, True),
    "f.senders_to_cp_60m": (
        _T_TRANSFER,
        ("counterparty", "account_id"),
        ("account_id",),
        60,
        True,
    ),
}


_FILTERED_COUNT_SPECS: dict[
    str,
    tuple[frozenset[str], tuple[str, ...], int, Callable[[dict[str, Any]], bool]],
] = {
    "f.dev_big_60m": (
        frozenset({"TRANSFER", "MFS_CASHOUT"}),
        ("device_id",),
        60,
        lambda payload: _amount_at_least(payload, 10000),
    ),
    "f.dev_fail_30m": (_T_LOGIN, ("device_id",), 30, _success_is_false),
    "f.failed_25m": (_T_LOGIN, ("customer", "id"), 25, _success_is_false),
    "f.small_card_10m": (
        _T_CARD,
        ("card_id",),
        10,
        lambda payload: _amount_at_most(payload, 100),
    ),
}
for _n in (20, 30, 45, 60):
    _FILTERED_COUNT_SPECS[f"f.failed_logins_{_n}m"] = (
        _T_LOGIN,
        ("customer", "id"),
        _n,
        _success_is_false,
    )


_MAX_SPECS: dict[str, tuple[frozenset[str], tuple[str, ...], int, bool]] = {
    "f.card_max_120m": (_T_CARD, ("card_id",), 120, True),
    "f.card_max_30m": (_T_CARD, ("card_id",), 30, False),
    "f.cash_max_45m": (_T_MFS, ("account_id",), 45, False),
    "f.tr_max_60m": (_T_TRANSFER, ("account_id",), 60, False),
}


_SUM_SPECS: dict[
    str,
    tuple[
        frozenset[str],
        tuple[str, ...],
        int,
        bool,
        Callable[[dict[str, Any]], bool] | None,
    ],
] = {
    "f.cust_amt_60m": (
        frozenset({"TRANSFER", "LOGIN"}),
        ("customer", "id"),
        60,
        False,
        None,
    ),
    "f.out_new_sum_90m": (_T_TRANSFER, ("account_id",), 90, False, _first_seen_missing),
    "f.out_sum_30m_inc": (_T_OUT, ("account_id",), 30, True, None),
}
for _n in (15, 30, 60, 90):
    _SUM_SPECS[f"f.out_sum_{_n}m"] = (_T_OUT, ("account_id",), _n, False, None)


_LATEST_VALUE_SPECS: dict[str, tuple[frozenset[str], tuple[str, ...], tuple[str, ...]]] = {
    "f.last_memo": (_T_TRANSFER, ("account_id",), ("memo",)),
    "f.last_out_memo": (
        frozenset({"TRANSFER", "MFS_CASHOUT"}),
        ("account_id",),
        ("memo",),
    ),
    "f.last_reset_method": (_T_RESET, ("customer", "id"), ("method",)),
    "f.new_device": (_T_DEVICE_CHANGE, ("customer", "id"), ("new_device_id",)),
}


_MINS_SINCE_SPECS: dict[
    str,
    tuple[frozenset[str], tuple[str, ...], Callable[[dict[str, Any]], bool] | None],
] = {
    "f.mins_since_device_change": (_T_DEVICE_CHANGE, ("customer", "id"), None),
    "f.mins_since_fail": (_T_LOGIN, ("customer", "id"), _success_is_false),
    "f.mins_since_login": (_T_LOGIN, ("customer", "id"), _success_is_true),
    "f.mins_since_out": (_T_OUT, ("account_id",), None),
    "f.mins_since_reset": (_T_RESET, ("customer", "id"), None),
    "f.mins_since_sim_swap": (_T_SIM_SWAP, ("customer", "id"), None),
}


_KNOWN_FEATURES = (
    set(_COUNT_SPECS)
    | set(_DISTINCT_SPECS)
    | set(_FILTERED_COUNT_SPECS)
    | set(_MAX_SPECS)
    | set(_SUM_SPECS)
    | set(_LATEST_VALUE_SPECS)
    | set(_MINS_SINCE_SPECS)
)


def _compute_one(keyword: str, ctx: _Context) -> Any:
    if keyword in _BUILTIN:
        return _BUILTIN[keyword](ctx)
    if keyword in _COUNT_SPECS:
        types, key_path, minutes = _COUNT_SPECS[keyword]
        return _count_window(ctx, types, key_path, minutes)
    if keyword in _DISTINCT_SPECS:
        types, key_path, value_path, minutes, include_current = _DISTINCT_SPECS[keyword]
        return _distinct_window(
            ctx, types, key_path, value_path, minutes, include_current
        )
    if keyword in _FILTERED_COUNT_SPECS:
        types, key_path, minutes, predicate = _FILTERED_COUNT_SPECS[keyword]
        return _count_window(ctx, types, key_path, minutes, predicate)
    if keyword in _MAX_SPECS:
        types, key_path, minutes, include_current = _MAX_SPECS[keyword]
        return _max_window(ctx, types, key_path, minutes, include_current)
    if keyword in _SUM_SPECS:
        types, key_path, minutes, include_current, predicate = _SUM_SPECS[keyword]
        return _sum_window(ctx, types, key_path, minutes, include_current, predicate)
    if keyword in _LATEST_VALUE_SPECS:
        types, key_path, value_path = _LATEST_VALUE_SPECS[keyword]
        return _latest_value(ctx, types, key_path, value_path)
    if keyword in _MINS_SINCE_SPECS:
        types, key_path, predicate = _MINS_SINCE_SPECS[keyword]
        return _mins_since(ctx, types, key_path, predicate)
    return None


def compute_facts(
    *,
    current_event: dict[str, Any],
    history: Sequence[StoredEvent],
    required_facts: set[str],
    account_balance: int | None,
    confirmed_fraud_payees: set[str],
    last_beneficiary_add_ts: dict[tuple[str, str], datetime],
) -> dict[str, Any]:
    """Compute every built-in fact and f.* feature in `required_facts` for `current_event`.

    Unknown keywords or event.* paths are not computed here; the evaluator treats
    them as missing. Every requested keyword that is a known built-in fact or
    feature is present in the returned mapping, with None when it does not apply.
    """
    result: dict[str, Any] = {}
    if not required_facts:
        return result

    event_type = current_event.get("type")
    ctx = _Context(
        event=current_event,
        history=history,
        t=_parse_ts(current_event.get("ts")),
        balance=account_balance,
        confirmed_fraud_payees=confirmed_fraud_payees,
        last_beneficiary_add_ts=last_beneficiary_add_ts,
        etype=event_type if isinstance(event_type, str) else None,
    )

    for keyword in required_facts:
        if keyword in _BUILTIN or keyword in _KNOWN_FEATURES:
            try:
                result[keyword] = _compute_one(keyword, ctx)
            except Exception:
                result[keyword] = None

    return result
