"""Strict Rule AST evaluator and facts/explanation builder.

Owner: A1 (saidul202414006).
Spec: Night_Watch_Rule_Language.pdf §1.2–1.5, Night_Watch_Problem_Statement.pdf §8.2.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from night_watch.models import CompiledRule, CompiledRuleset

BUILTIN_FACT_NAMES: frozenset[str] = frozenset({
    "account.balance",
    "txn.hour",
    "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new",
    "counterparty.first_seen_days",
    "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
})

FEATURE_PREFIX = "f."

KNOWN_FEATURE_NAMES: frozenset[str] = frozenset({
    "f.agents_90m",
    "f.bills_20m",
    "f.card_30m",
    "f.card_cnt_5m",
    "f.card_count_10m",
    "f.card_max_120m",
    "f.card_max_30m",
    "f.card_txn_15m",
    "f.cash_count_60m",
    "f.cash_max_45m",
    "f.cashouts_10m",
    "f.cp_senders_30m",
    "f.cust_amt_60m",
    "f.dev_big_60m",
    "f.dev_fail_30m",
    "f.dev_people_60m",
    "f.devices_60m",
    "f.failed_25m",
    "f.failed_logins_20m",
    "f.failed_logins_30m",
    "f.failed_logins_45m",
    "f.failed_logins_60m",
    "f.last_memo",
    "f.last_out_memo",
    "f.last_reset_method",
    "f.mins_since_device_change",
    "f.mins_since_fail",
    "f.mins_since_login",
    "f.mins_since_out",
    "f.mins_since_reset",
    "f.mins_since_sim_swap",
    "f.new_device",
    "f.out_cnt_60m",
    "f.out_count_10m",
    "f.out_count_15m",
    "f.out_count_20m",
    "f.out_count_25m",
    "f.out_count_30m",
    "f.out_new_sum_90m",
    "f.out_sum_30m_inc",
    "f.out_sum_15m",
    "f.out_sum_30m",
    "f.out_sum_60m",
    "f.out_sum_90m",
    "f.payers_60m",
    "f.senders_15m",
    "f.senders_to_cp_60m",
    "f.small_card_10m",
    "f.tr_max_60m",
})

KNOWN_EVENT_FIELDS: frozenset[str] = frozenset({
    "event.type",
    "event.amount",
    "event.account_id",
    "event.customer.id",
    "event.customer.segment",
    "event.customer.age_band",
    "event.customer.account_age_days",
    "event.customer.last_active_days",
    "event.customer.avg_monthly_out",
    "event.customer.home_geo",
    "event.geo",
    "event.device_id",
    "event.rail",
    "event.memo",
    "event.counterparty.account_id",
    "event.counterparty.bank",
    "event.counterparty.name",
    "event.counterparty.first_seen",
    "event.agent_id",
    "event.card_id",
    "event.merchant.id",
    "event.merchant.category",
    "event.merchant.country",
    "event.entry_mode",
    "event.biller_category",
    "event.source",
    "event.source_country",
    "event.success",
    "event.old_device_id",
    "event.new_device_id",
    "event.method",
    "event.beneficiary.account_id",
    "event.beneficiary.bank",
    "event.beneficiary.name",
    "event.ref_seq",
    "event.verdict",
})


def is_known_computed_fact(name: str) -> bool:
    return name in BUILTIN_FACT_NAMES or name in KNOWN_FEATURE_NAMES


def collect_required_facts(ruleset: CompiledRuleset) -> list[str]:
    """Return ordered unique list of built-in facts and f.* features referenced by enabled rules."""
    seen: set[str] = set()
    ordered: list[str] = []

    def walk(cond: dict[str, Any]) -> None:
        if "fact" in cond:
            f = cond["fact"]
            if is_known_computed_fact(f) and f not in seen:
                seen.add(f)
                ordered.append(f)
        elif "all" in cond:
            for child in cond["all"]:
                walk(child)
        elif "any" in cond:
            for child in cond["any"]:
                walk(child)
        elif "not" in cond:
            walk(cond["not"])

    for rule in ruleset.rules:
        if rule.enabled:
            walk(rule.when)
    return ordered


def resolve_event_field(event: dict[str, Any], fact_name: str) -> Any:
    """Resolve event.<path> from event dict. Returns None if absent, null, or unknown."""
    if fact_name not in KNOWN_EVENT_FIELDS:
        return None
    parts = fact_name.split(".")[1:]
    cur: Any = event
    for p in parts:
        if type(cur) is not dict or p not in cur:
            return None
        cur = cur[p]
    # Array elements cannot be addressed; if somehow list/dict, treat as missing for leaf ops
    if type(cur) in (list, dict):
        return None
    return cur


def _strict_equal(a: Any, b: Any) -> bool:
    """Strict JSON type equality: bool != int, exact string comparison."""
    return type(a) is type(b) and a == b


def _is_strict_int(v: Any) -> bool:
    return type(v) is int


def _nfc_lower(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def eval_condition(
    cond: dict[str, Any],
    event: dict[str, Any],
    computed_facts: dict[str, Any],
) -> bool:
    """Evaluate a compiled condition AST strictly per Rule Language §1.3–1.5."""
    if "all" in cond:
        return all(eval_condition(c, event, computed_facts) for c in cond["all"])
    if "any" in cond:
        return any(eval_condition(c, event, computed_facts) for c in cond["any"])
    if "not" in cond:
        return not eval_condition(cond["not"], event, computed_facts)

    fact_name: str = cond["fact"]
    op: str = cond["op"]
    target: Any = cond.get("value")

    if fact_name.startswith("event."):
        fact_val = resolve_event_field(event, fact_name)
    elif is_known_computed_fact(fact_name):
        fact_val = computed_facts.get(fact_name)
    else:
        fact_val = None

    if op == "is_missing":
        return fact_val is None

    # Every operator except is_missing is false when fact is missing/null
    if fact_val is None:
        return False

    if op == "eq":
        return _strict_equal(fact_val, target)

    if op == "neq":
        if type(fact_val) is not type(target):
            return False
        return fact_val != target

    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_strict_int(fact_val) and _is_strict_int(target)):
            return False
        if op == "gt":
            return fact_val > target
        if op == "gte":
            return fact_val >= target
        if op == "lt":
            return fact_val < target
        return fact_val <= target

    if op == "in":
        if type(target) is not list:
            return False
        return any(_strict_equal(fact_val, item) for item in target)

    if op == "not_in":
        if type(target) is not list:
            return False
        return not any(_strict_equal(fact_val, item) for item in target)

    if op == "contains_any":
        if type(fact_val) is not str or type(target) is not list:
            return False
        norm_fact = _nfc_lower(fact_val)
        for item in target:
            if type(item) is str and _nfc_lower(item) in norm_fact:
                return True
        return False

    return False


_DECISION_SEVERITY = {"APPROVE": 1, "HOLD": 2, "DECLINE": 3}


def evaluate_ruleset(
    ruleset: CompiledRuleset,
    event: dict[str, Any],
    computed_facts: dict[str, Any],
) -> tuple[str, list[str], list[str], bool]:
    """Evaluate enabled rules sorted by (priority ASC, id ASC).

    Returns (decision, reason_codes, matched_rule_ids, should_freeze).
    """
    enabled_rules: list[CompiledRule] = sorted(
        (r for r in ruleset.rules if r.enabled),
        key=lambda r: (r.priority, r.id),
    )

    matched_rules: list[str] = []
    matched_outcomes: list[CompiledRule] = []

    for rule in enabled_rules:
        if eval_condition(rule.when, event, computed_facts):
            matched_rules.append(rule.id)
            matched_outcomes.append(rule)
            if rule.stop:
                break

    if not matched_outcomes:
        return ruleset.default_decision, [ruleset.default_reason], [], False

    # Aggregate decision by highest risk severity (DECLINE > HOLD > APPROVE)
    best_decision = max(
        (r.then.decision for r in matched_outcomes),
        key=lambda d: _DECISION_SEVERITY.get(d, 0),
    )

    # Collect reason codes in evaluation order, preserving unique non-NONE codes
    reasons: list[str] = []
    seen_reasons: set[str] = set()
    for r in matched_outcomes:
        rc = r.then.reason
        if rc != "NONE" and rc not in seen_reasons:
            seen_reasons.add(rc)
            reasons.append(rc)
    if not reasons:
        reasons = ["NONE"]

    should_freeze = best_decision == "DECLINE" and any(
        r.then.decision == "DECLINE" and r.then.freeze for r in matched_outcomes
    )
    return best_decision, reasons, matched_rules, should_freeze


def format_explanation(
    decision: str,
    matched_rules: list[str],
    reason_codes: list[str],
    facts: dict[str, Any],
) -> str:
    """Build faithful human-readable explanation string matching Night 0 style."""
    rules_part = ", ".join(matched_rules) if matched_rules else "default"
    reasons_part = ", ".join(reason_codes) if reason_codes else "NONE"
    if facts:
        fact_items = ", ".join(
            f"{k}={'null' if v is None else ('true' if v is True else ('false' if v is False else v))}"
            for k, v in facts.items()
        )
        return f"{decision} by {rules_part} ({reasons_part}); facts: {fact_items}."
    return f"{decision} by {rules_part} ({reasons_part})."
