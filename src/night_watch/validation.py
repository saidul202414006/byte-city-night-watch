"""Request parsing and strict 400 validation for Night Watch.

Owner: A1 (saidul202414006).
Contract: docs/contract.md §2.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from night_watch.models import (
    ALL_EVENT_TYPES,
    MONEY_TYPES,
    VALID_AGE_BANDS,
    VALID_ENTRY_MODES,
    VALID_RAILS,
    VALID_SEGMENTS,
    VALID_VERDICTS,
)

_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})\+06:00\Z")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\Z")
DHAKA_TZ = timezone(timedelta(hours=6))


class ApiError(Exception):
    """Structured HTTP error returned directly as JSON {"error": code}."""

    def __init__(self, status_code: int, code: str) -> None:
        self.status_code = status_code
        self.code = code
        super().__init__(f"{status_code} {code}")


def is_strict_int(val: Any) -> bool:
    """Return True iff val is an int and NOT a bool."""
    return type(val) is int


def parse_dhaka_ts(value: Any) -> datetime:
    """Parse YYYY-MM-DDTHH:MM:SS+06:00 strictly; raise ApiError(400, INVALID_FIELD) on failure."""
    if type(value) is not str:
        raise ApiError(400, "INVALID_FIELD")
    m = _TS_RE.match(value)
    if not m:
        raise ApiError(400, "INVALID_FIELD")
    y, mo, d, hh, mm, ss = (int(g) for g in m.groups())
    try:
        return datetime(y, mo, d, hh, mm, ss, tzinfo=DHAKA_TZ)
    except ValueError as exc:
        raise ApiError(400, "INVALID_FIELD") from exc


def parse_iso_date(value: Any) -> date:
    """Parse YYYY-MM-DD strictly; raise ApiError(400, INVALID_FIELD) on failure."""
    if type(value) is not str:
        raise ApiError(400, "INVALID_FIELD")
    m = _DATE_RE.match(value)
    if not m:
        raise ApiError(400, "INVALID_FIELD")
    y, mo, d = (int(g) for g in m.groups())
    try:
        return date(y, mo, d)
    except ValueError as exc:
        raise ApiError(400, "INVALID_FIELD") from exc


def _require_fields(obj: dict[str, Any], fields: tuple[str, ...]) -> None:
    for f in fields:
        if f not in obj or obj[f] is None:
            raise ApiError(400, "MISSING_FIELD")


def _require_str(val: Any, *, non_empty: bool = False) -> str:
    if type(val) is not str:
        raise ApiError(400, "INVALID_FIELD")
    if non_empty and len(val) == 0:
        raise ApiError(400, "INVALID_FIELD")
    return val


def _require_int(val: Any, *, min_value: int | None = None) -> int:
    if type(val) is not int:
        raise ApiError(400, "INVALID_FIELD")
    if min_value is not None and val < min_value:
        raise ApiError(400, "INVALID_FIELD")
    return val


def _require_bool(val: Any) -> bool:
    if type(val) is not bool:
        raise ApiError(400, "INVALID_FIELD")
    return val


def _require_dict(val: Any) -> dict[str, Any]:
    if type(val) is not dict:
        raise ApiError(400, "INVALID_FIELD")
    return val


def _validate_customer(cust: Any) -> None:
    c = _require_dict(cust)
    _require_fields(
        c,
        (
            "id",
            "segment",
            "age_band",
            "account_age_days",
            "last_active_days",
            "avg_monthly_out",
            "home_geo",
        ),
    )
    _require_str(c["id"], non_empty=True)
    if _require_str(c["segment"]) not in VALID_SEGMENTS:
        raise ApiError(400, "INVALID_FIELD")
    if _require_str(c["age_band"]) not in VALID_AGE_BANDS:
        raise ApiError(400, "INVALID_FIELD")
    _require_int(c["account_age_days"], min_value=0)
    _require_int(c["last_active_days"], min_value=0)
    _require_int(c["avg_monthly_out"], min_value=0)
    _require_str(c["home_geo"])


def _validate_ruleset_shape(rules_obj: Any) -> None:
    r = _require_dict(rules_obj)
    _require_fields(r, ("version", "default", "rules"))
    _require_str(r["version"])
    default = _require_dict(r["default"])
    _require_fields(default, ("decision", "reason"))
    _require_str(default["decision"])
    _require_str(default["reason"])
    if type(r["rules"]) is not list:
        raise ApiError(400, "INVALID_FIELD")
    for rule in r["rules"]:
        rd = _require_dict(rule)
        _require_fields(rd, ("id", "priority", "enabled", "text"))
        _require_str(rd["id"])
        _require_int(rd["priority"])
        _require_bool(rd["enabled"])
        _require_str(rd["text"])


def _validate_config(cfg_obj: Any) -> None:
    cfg = _require_dict(cfg_obj)
    _require_fields(
        cfg,
        (
            "night_start",
            "night_end",
            "hold_capacity_per_hour",
            "gap_timeout_ms",
            "accounts",
            "rules",
        ),
    )
    night_start = parse_dhaka_ts(cfg["night_start"])
    night_end = parse_dhaka_ts(cfg["night_end"])
    if night_end < night_start:
        raise ApiError(400, "INVALID_FIELD")
    _require_int(cfg["hold_capacity_per_hour"], min_value=0)
    _require_int(cfg["gap_timeout_ms"], min_value=0)
    if type(cfg["accounts"]) is not list:
        raise ApiError(400, "INVALID_FIELD")
    account_ids: set[str] = set()
    customer_ids: set[str] = set()
    for acc in cfg["accounts"]:
        ad = _require_dict(acc)
        _require_fields(ad, ("account_id", "customer_id", "balance"))
        _require_str(ad["account_id"], non_empty=True)
        _require_str(ad["customer_id"], non_empty=True)
        _require_int(ad["balance"], min_value=0)
        if ad["account_id"] in account_ids or ad["customer_id"] in customer_ids:
            raise ApiError(400, "INVALID_FIELD")
        account_ids.add(ad["account_id"])
        customer_ids.add(ad["customer_id"])
    _validate_ruleset_shape(cfg["rules"])


def parse_and_validate_raw(raw_body: bytes) -> tuple[dict[str, Any], datetime]:
    """Parse raw bytes as JSON object and validate syntax, types, and required fields.

    Does NOT check session existence or account existence (those require session registry).
    Returns (parsed_event_dict, parsed_ts).
    """
    def reject_constant(value: str) -> Any:
        raise ValueError(f"Non-finite JSON number: {value}")

    def finite_float(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number

    try:
        payload = json.loads(
            raw_body.decode("utf-8"),
            parse_constant=reject_constant,
            parse_float=finite_float,
        )
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ApiError(400, "MALFORMED_JSON") from exc

    if type(payload) is not dict:
        raise ApiError(400, "MALFORMED_JSON")

    # Check envelope presence first
    _require_fields(payload, ("session_id", "seq", "type", "ts", "received_at"))

    _require_str(payload["session_id"], non_empty=True)
    _require_int(payload["seq"], min_value=1)
    ev_type = _require_str(payload["type"])
    if ev_type not in ALL_EVENT_TYPES:
        raise ApiError(400, "UNKNOWN_TYPE")

    ts_dt = parse_dhaka_ts(payload["ts"])
    recv_dt = parse_dhaka_ts(payload["received_at"])
    if recv_dt < ts_dt:
        raise ApiError(400, "INVALID_FIELD")

    # Event-specific validation
    if ev_type == "SESSION_START":
        _require_fields(payload, ("config",))
        _validate_config(payload["config"])
        if payload["seq"] != 1:
            raise ApiError(400, "INVALID_FIELD")

    elif ev_type == "SESSION_END":
        pass

    elif ev_type == "RULES_UPDATE":
        _require_fields(payload, ("rules",))
        _validate_ruleset_shape(payload["rules"])

    elif ev_type == "ANALYST_VERDICT":
        _require_fields(payload, ("ref_seq", "verdict"))
        _require_int(payload["ref_seq"], min_value=1)
        if _require_str(payload["verdict"]) not in VALID_VERDICTS:
            raise ApiError(400, "INVALID_FIELD")

    elif ev_type == "LOGIN":
        _require_fields(payload, ("customer", "device_id", "geo", "success"))
        _validate_customer(payload["customer"])
        _require_str(payload["device_id"])
        _require_str(payload["geo"])
        _require_bool(payload["success"])

    elif ev_type == "DEVICE_CHANGE":
        _require_fields(payload, ("customer", "old_device_id", "new_device_id"))
        _validate_customer(payload["customer"])
        _require_str(payload["old_device_id"])
        _require_str(payload["new_device_id"])

    elif ev_type == "SIM_SWAP":
        _require_fields(payload, ("customer",))
        _validate_customer(payload["customer"])

    elif ev_type == "PASSWORD_RESET":
        _require_fields(payload, ("customer", "device_id", "method"))
        _validate_customer(payload["customer"])
        _require_str(payload["device_id"])
        _require_str(payload["method"])

    elif ev_type == "BENEFICIARY_ADD":
        _require_fields(payload, ("customer", "beneficiary"))
        _validate_customer(payload["customer"])
        ben = _require_dict(payload["beneficiary"])
        _require_fields(ben, ("account_id", "bank", "name"))
        _require_str(ben["account_id"], non_empty=True)
        _require_str(ben["bank"])
        _require_str(ben["name"])

    elif ev_type == "SALARY_CREDIT":
        _require_fields(payload, ("customer", "account_id", "amount", "source"))
        _validate_customer(payload["customer"])
        _require_str(payload["account_id"], non_empty=True)
        _require_int(payload["amount"], min_value=1)
        _require_str(payload["source"])

    elif ev_type == "REMITTANCE_IN":
        _require_fields(payload, ("customer", "account_id", "amount", "source_country"))
        _validate_customer(payload["customer"])
        _require_str(payload["account_id"], non_empty=True)
        _require_int(payload["amount"], min_value=1)
        _require_str(payload["source_country"])

    elif ev_type == "TRANSFER":
        _require_fields(
            payload,
            ("customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty"),
        )
        _validate_customer(payload["customer"])
        _require_str(payload["account_id"], non_empty=True)
        _require_int(payload["amount"], min_value=1)
        if _require_str(payload["rail"]) not in VALID_RAILS:
            raise ApiError(400, "INVALID_FIELD")
        _require_str(payload["device_id"])
        _require_str(payload["geo"])
        cp = _require_dict(payload["counterparty"])
        if "first_seen" not in cp:
            raise ApiError(400, "MISSING_FIELD")
        _require_fields(cp, ("account_id", "bank", "name"))
        _require_str(cp["account_id"], non_empty=True)
        _require_str(cp["bank"])
        _require_str(cp["name"])
        if cp["first_seen"] is not None:
            parse_iso_date(cp["first_seen"])
        if "memo" in payload and payload["memo"] is not None:
            _require_str(payload["memo"])

    elif ev_type == "MFS_CASHOUT":
        _require_fields(payload, ("customer", "account_id", "amount", "agent_id", "geo"))
        _validate_customer(payload["customer"])
        _require_str(payload["account_id"], non_empty=True)
        _require_int(payload["amount"], min_value=1)
        _require_str(payload["agent_id"])
        _require_str(payload["geo"])
        if "memo" in payload and payload["memo"] is not None:
            _require_str(payload["memo"])

    elif ev_type == "CARD_TXN":
        _require_fields(
            payload,
            ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
        )
        _validate_customer(payload["customer"])
        _require_str(payload["account_id"], non_empty=True)
        _require_int(payload["amount"], min_value=1)
        _require_str(payload["card_id"])
        merch = _require_dict(payload["merchant"])
        _require_fields(merch, ("id", "category", "country"))
        _require_str(merch["id"])
        _require_str(merch["category"])
        _require_str(merch["country"])
        if _require_str(payload["entry_mode"]) not in VALID_ENTRY_MODES:
            raise ApiError(400, "INVALID_FIELD")

    elif ev_type == "BILL_PAY":
        _require_fields(payload, ("customer", "account_id", "amount", "biller_category"))
        _validate_customer(payload["customer"])
        _require_str(payload["account_id"], non_empty=True)
        _require_int(payload["amount"], min_value=1)
        _require_str(payload["biller_category"])

    return payload, ts_dt


_ALLOWED_EVENT_KEYS: dict[str, tuple[str, ...]] = {
    "SESSION_START": ("config",),
    "SESSION_END": (),
    "RULES_UPDATE": ("rules",),
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "LOGIN": ("customer", "device_id", "geo", "success"),
    "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
    "SIM_SWAP": ("customer",),
    "PASSWORD_RESET": ("customer", "device_id", "method"),
    "BENEFICIARY_ADD": ("customer", "beneficiary"),
    "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
    "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
    "TRANSFER": ("customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty", "memo"),
    "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo", "memo"),
    "CARD_TXN": ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
    "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
}

_CUSTOMER_KEYS = (
    "id",
    "segment",
    "age_band",
    "account_age_days",
    "last_active_days",
    "avg_monthly_out",
    "home_geo",
)


def strip_unlisted_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of payload retaining only documented fields for its event type."""
    ev_type: str = payload["type"]
    clean: dict[str, Any] = {
        "session_id": payload["session_id"],
        "seq": payload["seq"],
        "type": ev_type,
        "ts": payload["ts"],
        "received_at": payload["received_at"],
    }
    for k in _ALLOWED_EVENT_KEYS[ev_type]:
        if k not in payload:
            continue
        v = payload[k]
        if k == "customer" and type(v) is dict:
            clean[k] = {ck: v[ck] for ck in _CUSTOMER_KEYS}
        elif k == "counterparty" and type(v) is dict:
            clean[k] = {ck: v[ck] for ck in ("account_id", "bank", "name", "first_seen")}
        elif k == "beneficiary" and type(v) is dict:
            clean[k] = {ck: v[ck] for ck in ("account_id", "bank", "name")}
        elif k == "merchant" and type(v) is dict:
            clean[k] = {ck: v[ck] for ck in ("id", "category", "country")}
        else:
            clean[k] = v
    return clean


def validate_session_accounts(
    payload: dict[str, Any],
    known_accounts: set[str],
    account_owners: dict[str, str] | None = None,
) -> None:
    """Validate UNKNOWN_ACCOUNT for money events after session exists."""
    ev_type = payload["type"]
    if ev_type not in MONEY_TYPES:
        return
    if payload["account_id"] not in known_accounts:
        raise ApiError(400, "UNKNOWN_ACCOUNT")
    if account_owners is not None and account_owners[payload["account_id"]] != payload["customer"]["id"]:
        raise ApiError(400, "INVALID_FIELD")
    if ev_type == "TRANSFER" and payload["rail"] == "INTERNAL":
        if payload["counterparty"]["account_id"] not in known_accounts:
            raise ApiError(400, "UNKNOWN_ACCOUNT")
