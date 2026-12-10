"""Per-session bank mechanics and 7-step decision pipeline for Night Watch.

Owner: A1 (saidul202414006).
Spec: Night_Watch_Problem_Statement.pdf §8, §10.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from night_watch import features
from night_watch.compiler import CompilationError, compile_ruleset
from night_watch.evaluator import (
    collect_required_facts,
    evaluate_ruleset,
    format_explanation,
)
from night_watch.models import (
    MONEY_IN_TYPES,
    MONEY_OUT_TYPES,
    AccountState,
    CompiledRuleset,
    HoldRecord,
    StoredEvent,
)


@dataclass
class SessionState:
    """Isolated per-night state for one session_id."""

    session_id: str
    gap_timeout_ms: int
    hold_capacity_per_hour: int
    accounts: dict[str, AccountState]
    ruleset: CompiledRuleset
    history: list[StoredEvent] = field(default_factory=list)
    events_by_seq: dict[int, StoredEvent] = field(default_factory=dict)
    holds: dict[int, HoldRecord] = field(default_factory=dict)
    holds_used_per_hour: dict[tuple[date, int], int] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)
    last_beneficiary_add_ts: dict[tuple[str, str], datetime] = field(default_factory=dict)


def _ack_response() -> dict[str, Any]:
    return {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }


def init_session_from_start(
    payload: dict[str, Any],
    ts_dt: datetime,
) -> tuple[SessionState, int, dict[str, Any]]:
    """Create SessionState from a validated SESSION_START event.

    Returns (SessionState, http_status, response_body).
    Note: On 422 COMPILATION_FAILED, session still exists with config, accounts, and empty rules.
    """
    cfg = payload["config"]
    accounts = {
        a["account_id"]: AccountState(
            account_id=a["account_id"],
            customer_id=a["customer_id"],
            balance=a["balance"],
            frozen=False,
        )
        for a in cfg["accounts"]
    }

    rules_dict = cfg["rules"]
    try:
        compiled = compile_ruleset(rules_dict)
        status = 200
        body = _ack_response()
        decision_tag = "ACK"
    except CompilationError:
        compiled = CompiledRuleset(
            version=rules_dict["version"],
            default_decision=rules_dict["default"]["decision"],
            default_reason=rules_dict["default"]["reason"],
            rules=[],
        )
        status = 422
        body = {"error": "COMPILATION_FAILED"}
        decision_tag = "COMPILATION_FAILED"

    state = SessionState(
        session_id=payload["session_id"],
        gap_timeout_ms=cfg["gap_timeout_ms"],
        hold_capacity_per_hour=cfg["hold_capacity_per_hour"],
        accounts=accounts,
        ruleset=compiled,
    )
    ev = StoredEvent(
        seq=payload["seq"],
        type=payload["type"],
        ts=ts_dt,
        payload=payload,
        decision=decision_tag,
    )
    state.history.append(ev)
    state.events_by_seq[ev.seq] = ev
    return state, status, body


def execute_session_event(
    state: SessionState,
    payload: dict[str, Any],
    ts_dt: datetime,
) -> tuple[int, dict[str, Any]]:
    """Execute one validated event in strict seq order on SessionState."""
    seq: int = payload["seq"]
    ev_type: str = payload["type"]

    if ev_type == "RULES_UPDATE":
        try:
            compiled = compile_ruleset(payload["rules"])
            state.ruleset = compiled
            status = 200
            body = _ack_response()
            decision_tag = "ACK"
        except CompilationError:
            # Keep previous ruleset in force (Rule Language §1.8)
            status = 422
            body = {"error": "COMPILATION_FAILED"}
            decision_tag = "COMPILATION_FAILED"

        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision=decision_tag)
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return status, body

    if ev_type == "SESSION_END":
        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="ACK")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, _ack_response()

    if ev_type == "BENEFICIARY_ADD":
        cust_id = payload["customer"]["id"]
        ben_acc = payload["beneficiary"]["account_id"]
        state.last_beneficiary_add_ts[(cust_id, ben_acc)] = ts_dt
        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="ACK")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, _ack_response()

    if ev_type == "ANALYST_VERDICT":
        ref_seq: int = payload["ref_seq"]
        verdict: str = payload["verdict"]
        hold = state.holds.get(ref_seq)
        if hold is not None and not hold.resolved:
            hold.resolved = True
            if verdict == "FRAUD":
                # Release reserved amount back to sender
                state.accounts[hold.account_id].balance += hold.amount
            elif verdict == "LEGIT":
                # Capture reservation; credit receiving account if INTERNAL transfer
                if hold.is_internal_transfer and hold.counterparty_account_id is not None:
                    state.accounts[hold.counterparty_account_id].balance += hold.amount

        # FRAUD verdict on any earlier TRANSFER marks payee as confirmed_fraud
        if verdict == "FRAUD":
            ref_ev = state.events_by_seq.get(ref_seq)
            if ref_ev is not None and ref_ev.type == "TRANSFER":
                cp_id = ref_ev.payload["counterparty"]["account_id"]
                state.confirmed_fraud_payees.add(cp_id)

        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="ACK")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, _ack_response()

    if ev_type in ("LOGIN", "DEVICE_CHANGE", "SIM_SWAP", "PASSWORD_RESET"):
        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="ACK")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, _ack_response()

    # Money events: 7-step decision pipeline (Problem Statement §10.2)
    account_id: str = payload["account_id"]
    amount: int = payload["amount"]
    acc = state.accounts[account_id]

    # Step 1: Money coming in
    if ev_type in MONEY_IN_TYPES:
        acc.balance += amount
        body = {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acc.balance,
            "explanation": f"APPROVE incoming {ev_type} of {amount} Taka.",
        }
        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="APPROVE")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, body

    # Money-out events
    assert ev_type in MONEY_OUT_TYPES

    # Step 2: Frozen account
    if acc.frozen:
        body = {
            "decision": "DECLINE",
            "reason_codes": ["ACCOUNT_FROZEN"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acc.balance,
            "explanation": "DECLINE because source account is frozen (ACCOUNT_FROZEN).",
        }
        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="DECLINE")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, body

    # Step 3: Funds check
    if acc.balance < amount:
        body = {
            "decision": "DECLINE",
            "reason_codes": ["INSUFFICIENT_FUNDS"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acc.balance,
            "explanation": f"DECLINE because available balance {acc.balance} is below {amount} (INSUFFICIENT_FUNDS).",
        }
        ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision="DECLINE")
        state.history.append(ev)
        state.events_by_seq[seq] = ev
        return 200, body

    # Step 4: Rule engine
    required_facts = collect_required_facts(state.ruleset)
    raw_computed = features.compute_facts(
        current_event=payload,
        history=state.history,
        required_facts=set(required_facts),
        account_balance=acc.balance,
        confirmed_fraud_payees=state.confirmed_fraud_payees,
        last_beneficiary_add_ts=state.last_beneficiary_add_ts,
    )
    facts_out = {k: raw_computed.get(k) for k in required_facts}

    decision, reason_codes, matched_rules, should_freeze = evaluate_ruleset(
        state.ruleset,
        payload,
        facts_out,
    )

    # Step 5: Hold capacity (by Dhaka clock hour of event ts)
    if decision == "HOLD":
        hour_key = (ts_dt.date(), ts_dt.hour)
        used = state.holds_used_per_hour.get(hour_key, 0)
        if used >= state.hold_capacity_per_hour:
            decision = "APPROVE"
            reason_codes = ["HOLD_CAPACITY_EXCEEDED"]
            should_freeze = False
        else:
            state.holds_used_per_hour[hour_key] = used + 1

    # Step 6: Freeze
    if decision == "DECLINE" and should_freeze:
        actions: list[dict[str, str]] = [{"type": "FREEZE", "account_id": account_id}]
        acc.frozen = True
    else:
        actions = []

    # Step 7: Apply and store
    if decision == "APPROVE":
        acc.balance -= amount
        if ev_type == "TRANSFER" and payload["rail"] == "INTERNAL":
            cp_acc = payload["counterparty"]["account_id"]
            state.accounts[cp_acc].balance += amount
    elif decision == "HOLD":
        acc.balance -= amount
        is_internal = ev_type == "TRANSFER" and payload["rail"] == "INTERNAL"
        cp_acc_id = payload["counterparty"]["account_id"] if is_internal else None
        state.holds[seq] = HoldRecord(
            seq=seq,
            account_id=account_id,
            amount=amount,
            is_internal_transfer=is_internal,
            counterparty_account_id=cp_acc_id,
        )

    explanation = format_explanation(decision, matched_rules, reason_codes, facts_out)
    body = {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": matched_rules,
        "actions": actions,
        "balance_after": acc.balance,
        "facts": facts_out,
        "explanation": explanation,
    }
    ev = StoredEvent(seq=seq, type=ev_type, ts=ts_dt, payload=payload, decision=decision)
    state.history.append(ev)
    state.events_by_seq[seq] = ev
    return 200, body
