"""Canonical shared data models and type definitions for Night Watch.

Owner: A1 (saidul202414006).
Workers should propose changes via GitHub issue rather than editing directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


MONEY_IN_TYPES: frozenset[str] = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})
MONEY_OUT_TYPES: frozenset[str] = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})
MONEY_TYPES: frozenset[str] = MONEY_IN_TYPES | MONEY_OUT_TYPES
CONTROL_TYPES: frozenset[str] = frozenset({"SESSION_START", "SESSION_END", "RULES_UPDATE"})
NON_MONEY_TYPES: frozenset[str] = frozenset({
    "LOGIN",
    "DEVICE_CHANGE",
    "SIM_SWAP",
    "PASSWORD_RESET",
    "BENEFICIARY_ADD",
    "ANALYST_VERDICT",
    "SESSION_START",
    "SESSION_END",
    "RULES_UPDATE",
})
ALL_EVENT_TYPES: frozenset[str] = MONEY_TYPES | NON_MONEY_TYPES

VALID_RAILS: frozenset[str] = frozenset({"NPSB", "BEFTN", "RTGS", "INTERNAL"})
VALID_SEGMENTS: frozenset[str] = frozenset({
    "STUDENT",
    "SALARIED",
    "BUSINESS",
    "ELDERLY",
    "EXPAT_FAMILY",
    "GENERAL",
})
VALID_AGE_BANDS: frozenset[str] = frozenset({"18-25", "26-35", "36-45", "46-59", "60+"})
VALID_ENTRY_MODES: frozenset[str] = frozenset({"ONLINE", "POS"})
VALID_VERDICTS: frozenset[str] = frozenset({"FRAUD", "LEGIT"})
VALID_DECISIONS: frozenset[str] = frozenset({"APPROVE", "HOLD", "DECLINE"})
VALID_REASONS: frozenset[str] = frozenset({
    "ACCOUNT_TAKEOVER",
    "MULE_ACTIVITY",
    "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING",
    "DORMANT_REACTIVATION",
    "NONE",
})


@dataclass(slots=True)
class StoredEvent:
    """An accepted, non-duplicate event stored in session history in seq order."""

    seq: int
    type: str
    ts: datetime
    payload: dict[str, Any]
    decision: str


@dataclass(slots=True)
class RuleOutcome:
    decision: str
    reason: str
    freeze: bool = False


@dataclass(slots=True)
class CompiledRule:
    id: str
    priority: int
    enabled: bool
    when: dict[str, Any]
    then: RuleOutcome
    stop: bool


@dataclass(slots=True)
class CompiledRuleset:
    version: str
    default_decision: str
    default_reason: str
    rules: list[CompiledRule] = field(default_factory=list)


@dataclass(slots=True)
class AccountState:
    account_id: str
    customer_id: str
    balance: int
    frozen: bool = False


@dataclass(slots=True)
class HoldRecord:
    seq: int
    account_id: str
    amount: int
    is_internal_transfer: bool
    counterparty_account_id: str | None
    resolved: bool = False
