"""Unit tests for the deterministic spoken-English rule compiler and strict AST evaluator."""

from __future__ import annotations

import json
from pathlib import Path

from night_watch.compiler import compile_rule_text, compile_ruleset
from night_watch.evaluator import collect_required_facts, eval_condition, evaluate_ruleset
from night_watch.models import CompiledRuleset


NIGHT_0_PATH = Path(__file__).parent / "fixtures" / "Night_Watch_Night_0.json"


def test_night_0_r1_and_r2_exact_ast() -> None:
    night0 = json.loads(NIGHT_0_PATH.read_text(encoding="utf-8"))
    r1_raw = night0["deliveries"][0]["event"]["config"]["rules"]
    r2_raw = night0["deliveries"][4]["event"]["rules"]

    c1 = compile_ruleset(r1_raw)
    assert len(c1.rules) == 1
    assert c1.rules[0].id == "R-ATO-02"
    assert c1.rules[0].then.decision == "DECLINE"
    assert c1.rules[0].then.reason == "ACCOUNT_TAKEOVER"
    assert c1.rules[0].then.freeze is True
    assert c1.rules[0].stop is True
    assert c1.rules[0].when == {
        "all": [
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
            {"fact": "counterparty.is_new", "op": "eq", "value": True},
            {
                "any": [
                    {"fact": "event.amount", "op": "gte", "value": 50000},
                    {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                ]
            },
        ]
    }

    c2 = compile_ruleset(r2_raw)
    assert len(c2.rules) == 2
    assert c2.rules[0].when == c1.rules[0].when
    assert c2.rules[0].then == c1.rules[0].then
    assert c2.rules[0].stop is True

    assert c2.rules[1].id == "R-ATO-03"
    assert c2.rules[1].then.decision == "HOLD"
    assert c2.rules[1].then.reason == "ACCOUNT_TAKEOVER"
    assert c2.rules[1].then.freeze is False
    assert c2.rules[1].stop is False
    assert c2.rules[1].when == {
        "all": [
            {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        ]
    }


def test_varied_wording_operators_and_unknown_fact() -> None:
    # contains_any, not_in, is_missing, not, empty lists, typed literals
    r1 = compile_rule_text(
        "R-1",
        10,
        True,
        'If it is not the case that both the memo contains any of these, ignoring case: "urgent", "OTP" and the merchant\'s country is none of these: "BD", then hold it for the analysts as a social engineering scam, and keep checking the rest.',
    )
    assert r1.when == {
        "not": {
            "all": [
                {"fact": "event.memo", "op": "contains_any", "value": ["urgent", "OTP"]},
                {"fact": "event.merchant.country", "op": "not_in", "value": ["BD"]},
            ]
        }
    }
    assert r1.then.decision == "HOLD"
    assert r1.then.reason == "SOCIAL_ENGINEERING_SCAM"
    assert r1.stop is False

    # Type prefix + unknown fact -> compiles without 422, emits no unknown fact
    r2 = compile_rule_text(
        "R-2",
        20,
        True,
        "Approve it with no fraud reason when the risk score is at least 80 or whether the payee is new equals the number 1. Once that matches, don't check any further rules.",
    )
    assert r2.when == {
        "any": [
            {"fact": "__undefined__", "op": "gte", "value": 80},
            {"fact": "counterparty.is_new", "op": "eq", "value": 1},
        ]
    }
    rs = CompiledRuleset(version="v", default_decision="APPROVE", default_reason="NONE", rules=[r2])
    assert collect_required_facts(rs) == ["counterparty.is_new"]
    assert eval_condition(r2.when, {}, {"counterparty.is_new": True}) is False


def test_strict_types_nfc_and_missing_semantics() -> None:
    # bool vs int
    assert eval_condition({"fact": "counterparty.is_new", "op": "eq", "value": 1}, {}, {"counterparty.is_new": True}) is False
    assert eval_condition({"fact": "counterparty.is_new", "op": "neq", "value": 1}, {}, {"counterparty.is_new": True}) is False
    # missing neq & not_in are false; wrapped in not becomes true
    assert eval_condition({"fact": "event.memo", "op": "neq", "value": "x"}, {}, {}) is False
    assert eval_condition({"fact": "event.memo", "op": "not_in", "value": ["x"]}, {}, {}) is False
    assert eval_condition({"not": {"fact": "event.memo", "op": "neq", "value": "x"}}, {}, {}) is True
    assert eval_condition({"fact": "event.memo", "op": "is_missing", "value": None}, {}, {}) is True
    # NFC normalization + case-insensitive contains_any
    nfc_e = "caf\u00e9"
    nfd_e = "cafe\u0301"
    assert eval_condition(
        {"fact": "event.memo", "op": "contains_any", "value": [nfc_e]},
        {"memo": f"Visit {nfd_e} now"},
        {},
    ) is True
    # >32-bit int
    big = 10**14
    assert eval_condition({"fact": "event.amount", "op": "gte", "value": big}, {"amount": big + 1}, {}) is True
    # empty all / empty any
    assert eval_condition({"all": []}, {}, {}) is True
    assert eval_condition({"any": []}, {}, {}) is False


def test_priority_and_id_tie_breaking() -> None:
    r_b = compile_rule_text("R-B", 10, True, "If the amount is more than 100 Taka, decline it as card testing, and don't check any further rules.")
    r_a = compile_rule_text("R-A", 10, True, "If the amount is more than 100 Taka, hold it for the analysts as mule activity, and keep checking the rest.")
    rs = CompiledRuleset(version="v", default_decision="APPROVE", default_reason="NONE", rules=[r_b, r_a])
    decision, reasons, matched, freeze = evaluate_ruleset(rs, {"amount": 200}, {})
    assert matched == ["R-A", "R-B"]
    assert decision == "DECLINE"
    assert reasons == ["MULE_ACTIVITY", "CARD_TESTING"]
    assert freeze is False


def test_age_band_and_distinct_device_customer_features() -> None:
    r_age = compile_rule_text(
        "R-AGE",
        10,
        True,
        "If the customer is aged 60 or more and the transfer was sent by RTGS, hold it for the analysts as a social engineering scam, and keep checking the rest.",
    )
    assert r_age.when == {
        "all": [
            {"fact": "event.customer.age_band", "op": "eq", "value": "60+"},
            {"fact": "event.rail", "op": "eq", "value": "RTGS"},
        ]
    }

    r_dev = compile_rule_text(
        "R-DEV",
        20,
        True,
        "Decline it as mule activity and freeze the account when all of these: the number of different customers on the same device in the 60 minutes before this event is at least 3, the number of different devices used by the same customer in the 60 minutes before this event is 2 or more, and the number of different payers to the same payee in the 60 minutes before this event (not counting this one) is more than 4. Once that matches, don't check any further rules.",
    )
    assert r_dev.when == {
        "all": [
            {"fact": "f.dev_people_60m", "op": "gte", "value": 3},
            {"fact": "f.devices_60m", "op": "gte", "value": 2},
            {"fact": "f.payers_60m", "op": "gt", "value": 4},
        ]
    }
    assert r_dev.then.freeze is True
    assert r_dev.stop is True

