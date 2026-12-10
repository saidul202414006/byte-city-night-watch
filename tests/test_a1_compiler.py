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


def test_all_47_keyword_facts_compile() -> None:
    """Smoke check that natural English phrasing for every built-in fact and f.* feature compiles."""
    phrases = [
        ("account.balance", "the account's available balance before this event is at least 100 Taka"),
        ("txn.hour", "the Dhaka hour of this transaction is 2 or more"),
        ("txn.geo_is_home", "the transaction was made from the customer's home city"),
        ("txn.amount_pct_of_monthly_avg", "the amount as a percentage of average monthly outgoing is more than 200"),
        ("counterparty.is_new", "it's a transfer to a payee they have never paid before"),
        ("counterparty.first_seen_days", "how many days ago the customer first paid this payee is less than 3"),
        ("counterparty.confirmed_fraud", "analysts have confirmed this payee as a fraudster"),
        ("counterparty.mins_since_beneficiary_add", "minutes since this customer last added this payee as a beneficiary is 30 or less"),
        ("f.agents_90m", "the number of different MFS agents of the same account in the 90 minutes before this event is 3 or more"),
        ("f.bills_20m", "the number of earlier bill payments of the same account in the 20 minutes before this event is 2 or more"),
        ("f.card_30m", "the number of earlier card payments of the same card in the 30 minutes before this event is 4 or more"),
        ("f.card_cnt_5m", "the number of earlier card payments of the same card in the 5 minutes before this event is 3 or more"),
        ("f.card_count_10m", "the number of earlier card payments of the same card in the 10 minutes before this event is 3 or more"),
        ("f.card_max_120m", "the largest amount among earlier card payments of the same card in the 120 minutes before this event is 5000 or more"),
        ("f.card_max_30m", "the largest amount among earlier card payments of the same card in the 30 minutes before this event is 5000 or more"),
        ("f.card_txn_15m", "the number of earlier card payments of the same card in the 15 minutes before this event is 3 or more"),
        ("f.cash_count_60m", "the number of earlier MFS cash-outs of the same customer in the 60 minutes before this event is 3 or more"),
        ("f.cash_max_45m", "the largest amount among earlier MFS cash-outs of the same account in the 45 minutes before this event is 10000 or more"),
        ("f.cashouts_10m", "the number of earlier MFS cash-outs of the same account in the 10 minutes before this event is 2 or more"),
        ("f.cp_senders_30m", "the number of different senders to the same payee in the 30 minutes before this event is 3 or more"),
        ("f.cust_amt_60m", "the sum of amounts over earlier transfers or logins of the same customer in the 60 minutes before this event is 50000 or more"),
        ("f.dev_big_60m", "the number of earlier transfers or MFS cash-outs of the same device whose amount is at least 10000 in the 60 minutes before this event is 2 or more"),
        ("f.dev_fail_30m", "the number of earlier failed logins of the same device in the 30 minutes before this event is 3 or more"),
        ("f.dev_people_60m", "the number of different customers on the same device in the 60 minutes before this event is 2 or more"),
        ("f.devices_60m", "the number of different devices of the same customer in the 60 minutes before this event is 3 or more"),
        ("f.failed_25m", "the number of earlier failed logins of the same customer in the 25 minutes before this event is 2 or more"),
        ("f.failed_logins_20m", "the customer failed to log in 2 or more times in the 20 minutes before this event"),
        ("f.failed_logins_30m", "the customer failed to log in 2 or more times in the 30 minutes before this event"),
        ("f.failed_logins_45m", "the customer failed to log in 2 or more times in the 45 minutes before this event"),
        ("f.failed_logins_60m", "the customer failed to log in 2 or more times in the 60 minutes before this event"),
        ("f.last_memo", 'the memo of the latest earlier transfer of the same account contains any of these, ignoring case: "test"'),
        ("f.last_out_memo", 'the memo of the latest earlier transfer or MFS cash-out of the same account contains any of these, ignoring case: "test"'),
        ("f.last_reset_method", 'the reset method of the latest earlier password reset of the same customer equals "CALL_CENTER"'),
        ("f.mins_since_device_change", "minutes since the latest earlier device change of the same customer is 60 or less"),
        ("f.mins_since_fail", "minutes since the latest earlier failed login of the same customer is 15 or less"),
        ("f.mins_since_login", "minutes since the latest earlier successful login of the same customer is 5 or less"),
        ("f.mins_since_out", "minutes since the latest earlier outgoing payment of the same account is 10 or less"),
        ("f.mins_since_reset", "minutes since the latest earlier password reset of the same customer is 30 or less"),
        ("f.mins_since_sim_swap", "the customer's SIM was swapped 60 minutes ago or less"),
        ("f.new_device", 'the new device from the latest earlier device change of the same customer equals "D-1"'),
        ("f.out_cnt_60m", "the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 60 minutes before this event is 5 or more"),
        ("f.out_count_10m", "the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 10 minutes before this event is 2 or more"),
        ("f.out_count_15m", "the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 15 minutes before this event is 2 or more"),
        ("f.out_count_20m", "the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 20 minutes before this event is 2 or more"),
        ("f.out_count_25m", "the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 25 minutes before this event is 2 or more"),
        ("f.out_count_30m", "the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 30 minutes before this event is 2 or more"),
        ("f.out_new_sum_90m", "the sum of amounts of earlier transfers to payees never paid before in the 90 minutes before this event is 50000 or more"),
        ("f.out_sum_30m_inc", "the sum of outgoing payments from the same account in the 30 minutes before this event (the current event also counts) is 50000 or more"),
        ("f.out_sum_15m", "the sum of outgoing payments from the same account in the 15 minutes before this event is 50000 or more"),
        ("f.out_sum_30m", "the sum of outgoing payments from the same account in the 30 minutes before this event is 50000 or more"),
        ("f.out_sum_60m", "the sum of outgoing payments from the same account in the 60 minutes before this event is 50000 or more"),
        ("f.out_sum_90m", "the sum of outgoing payments from the same account in the 90 minutes before this event is 50000 or more"),
        ("f.payers_60m", "the number of different payers to the same payee in the 60 minutes before this event is 3 or more"),
        ("f.senders_15m", "the number of different senders to the same payee in the 15 minutes before this event is 3 or more"),
        ("f.senders_to_cp_60m", "the number of different senders to the same payee in the 60 minutes before this event (the current event also counts) is 3 or more"),
        ("f.small_card_10m", "the number of earlier card payments of the same card whose amount is at most 100 in the 10 minutes before this event is 3 or more"),
        ("f.tr_max_60m", "the largest amount among earlier transfers of the same account in the 60 minutes before this event is 20000 or more"),
    ]
    for idx, (expected_fact, cond_phrase) in enumerate(phrases):
        text = f"If {cond_phrase}, then hold it for the analysts as account takeover, and keep checking the rest."
        rule = compile_rule_text(f"R-{idx}", idx, True, text)
        assert rule.when["fact"] == expected_fact, f"Failed for {expected_fact}: got {rule.when}"


def test_a2_reported_spoken_rule_regressions() -> None:
    # 1. Numeric comparison against boolean with "the number 0"
    r1 = compile_rule_text(
        "R-BOOL-NUM",
        10,
        True,
        "If whether the payee is new is more than the number 0, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r1.when == {"fact": "counterparty.is_new", "op": "gt", "value": 0}
    assert eval_condition(r1.when, {}, {"counterparty.is_new": True}) is False

    # 2. Home location wording referencing derived boolean
    r2 = compile_rule_text(
        "R-HOME-LOC",
        10,
        True,
        "If whether the event's location matches the customer's home location is missing or null, then hold it for the analysts as an account takeover, and keep checking the rest.",
    )
    assert r2.when == {"fact": "txn.geo_is_home", "op": "is_missing", "value": None}
    rs2 = CompiledRuleset(version="v", default_decision="APPROVE", default_reason="NONE", rules=[r2])
    assert collect_required_facts(rs2) == ["txn.geo_is_home"]

    # 3. Verb activity list inside fact reference ("logged in or transferred")
    r3 = compile_rule_text(
        "R-ACT-OR",
        10,
        True,
        "If the number of different customers who logged in or transferred on the same device in the 60 minutes before this one is at least 1, then hold it for the analysts as mule activity, and keep checking the rest.",
    )
    assert r3.when == {"fact": "f.dev_people_60m", "op": "gte", "value": 1}


def test_round2_deep_audit_traps() -> None:
    # 1. "it is not the case that A, and B" -> all([not(A), B]) (not wrapping B!)
    r_not_and = compile_rule_text(
        "R-NOT-AND",
        10,
        True,
        "If it is not the case that the payee is new, and the amount is 50000 Taka or more, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r_not_and.when == {
        "all": [
            {"not": {"fact": "counterparty.is_new", "op": "eq", "value": True}},
            {"fact": "event.amount", "op": "gte", "value": 50000},
        ]
    }

    # 2. "it is not the case that all of these: A, B" -> not(all([A, B]))
    r_not_colon = compile_rule_text(
        "R-NOT-COLON",
        10,
        True,
        "If it is not the case that all of these: the payee is new, and the amount is 50000 Taka or more, then approve it with no fraud reason, and keep checking the rest.",
    )
    assert r_not_colon.when == {
        "not": {
            "all": [
                {"fact": "counterparty.is_new", "op": "eq", "value": True},
                {"fact": "event.amount", "op": "gte", "value": 50000},
            ]
        }
    }

    # 3. Internal threshold inside f.small_card_10m & f.dev_big_60m must not hijack outer eq/lt!
    r_small_eq = compile_rule_text(
        "R-SMALL-EQ",
        10,
        True,
        "If the number of earlier card payments of the same card whose amount is 100 Taka or less in the 10 minutes before this event equals 0, then approve it with no fraud reason, and don't check any further rules.",
    )
    assert r_small_eq.when == {"fact": "f.small_card_10m", "op": "eq", "value": 0}

    r_big_lt = compile_rule_text(
        "R-BIG-LT",
        10,
        True,
        "If the number of earlier transfers or MFS cash-outs of the same device whose amount is at least 10000 in the 60 minutes before this event is less than 2, then approve it with no fraud reason, and keep checking the rest.",
    )
    assert r_big_lt.when == {"fact": "f.dev_big_60m", "op": "lt", "value": 2}

    # 4. Published enum plain words without explicit field names ("elderly customer", "aged 18-25", "point of sale", "it's an MFS cash-out")
    r_enums = compile_rule_text(
        "R-ENUMS",
        10,
        True,
        "Whenever all of these: the customer's segment is one of these: elderly, student, the customer is aged 18-25, it's an MFS cash-out, and the memo contains any of \"Cash\", \"OTP\", ignoring case, hold it for the analysts as a social-engineering scam, and keep checking the rest.",
    )
    assert r_enums.when == {
        "all": [
            {"fact": "event.customer.segment", "op": "in", "value": ["ELDERLY", "STUDENT"]},
            {"fact": "event.customer.age_band", "op": "eq", "value": "18-25"},
            {"fact": "event.type", "op": "eq", "value": "MFS_CASHOUT"},
            {"fact": "event.memo", "op": "contains_any", "value": ["Cash", "OTP"]},
        ]
    }

    # 5. Event fields without "id": own account, card used, merchant, ref_seq
    r_fields = compile_rule_text(
        "R-FIELDS",
        10,
        True,
        'If all of these: the customer\'s own account at the bank equals "A-1", the card used equals "CARD-9", the merchant equals "M-7", and the reference seq equals 4, then hold it for the analysts as card-testing, and keep checking the rest.',
    )
    assert r_fields.when == {
        "all": [
            {"fact": "event.account_id", "op": "eq", "value": "A-1"},
            {"fact": "event.card_id", "op": "eq", "value": "CARD-9"},
            {"fact": "event.merchant.id", "op": "eq", "value": "M-7"},
            {"fact": "event.ref_seq", "op": "eq", "value": 4},
        ]
    }

    # 6. Disabled rule skipped completely without failing compilation
    rs_disabled = compile_ruleset(
        {
            "version": "R-DIS",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {"id": "R-SKIP", "priority": 1, "enabled": False, "text": "unparsed disabled draft note"},
            ],
        }
    )
    assert len(rs_disabled.rules) == 1 and rs_disabled.rules[0].enabled is False


def test_a2_round2_p0_compiler_bugs() -> None:
    # 1. Negating an empty condition group preserves {"not": ...}
    r_not_empty_all = compile_rule_text(
        "R-NOT-EMPTY-ALL",
        10,
        True,
        "If it is not the case that all of an empty list of conditions are met, which is always true, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r_not_empty_all.when == {"not": {"all": []}}
    assert eval_condition(r_not_empty_all.when, {}, {}) is False

    r_not_empty_any = compile_rule_text(
        "R-NOT-EMPTY-ANY",
        10,
        True,
        "If it is not the case that any of an empty list of conditions are met, which is never true, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r_not_empty_any.when == {"not": {"any": []}}
    assert eval_condition(r_not_empty_any.when, {}, {}) is True

    # 2. Negative suffix threshold preserves minus sign
    r_neg_gte = compile_rule_text(
        "R-NEG-GTE",
        10,
        True,
        "If the amount is -5 Taka or more, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r_neg_gte.when == {"fact": "event.amount", "op": "gte", "value": -5}

    r_neg_lte = compile_rule_text(
        "R-NEG-LTE",
        10,
        True,
        "If the amount is -5 Taka or less, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r_neg_lte.when == {"fact": "event.amount", "op": "lte", "value": -5}

    # 3. Age band list with "aged 60 or more"
    r_age_list = compile_rule_text(
        "R-AGE-LIST",
        10,
        True,
        "If the customer's age band is one of these: 46-59, aged 60 or more, then decline it as a social engineering scam, and don't check any further rules.",
    )
    assert r_age_list.when == {
        "fact": "event.customer.age_band",
        "op": "in",
        "value": ["46-59", "60+"],
    }

    # 4. "all of these are true:" header variant
    r_all_true = compile_rule_text(
        "R-ALL-TRUE",
        10,
        True,
        "If all of these are true: the payee is new, and the amount is at least 100 Taka, then hold it for the analysts as an account takeover, and keep checking the rest.",
    )
    assert r_all_true.when == {
        "all": [
            {"fact": "counterparty.is_new", "op": "eq", "value": True},
            {"fact": "event.amount", "op": "gte", "value": 100},
        ]
    }

    # 5. Colon group combining comma-bearing value list, semicolon separators, and negated empty-list modifier
    r_colon_combo = compile_rule_text(
        "R-COLON-COMBO",
        10,
        True,
        "If all of these are true: the amount is -5 Taka or more; the customer's age band is one of these: 46-59, aged 60 or more; it is not the case that any of an empty list of conditions are met, which is never true, then hold it for review as a social-engineering scam, and don't check any further rules.",
    )
    assert r_colon_combo.when == {
        "all": [
            {"fact": "event.amount", "op": "gte", "value": -5},
            {"fact": "event.customer.age_band", "op": "in", "value": ["46-59", "60+"]},
            {"not": {"any": []}},
        ]
    }

    r_colon_comma_empty = compile_rule_text(
        "R-COLON-EMPTY",
        10,
        True,
        "If all of these: the amount is -5 Taka or more, and it is not the case that any of an empty list of conditions are met, which is never true, then decline it as an account takeover, and don't check any further rules.",
    )
    assert r_colon_comma_empty.when == {
        "all": [
            {"fact": "event.amount", "op": "gte", "value": -5},
            {"not": {"any": []}},
        ]
    }






