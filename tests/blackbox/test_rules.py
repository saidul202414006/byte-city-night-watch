import pytest

from .support import (
    Night, assert_ack, assert_error, assert_money, end_night, response_json, rule,
    ruleset, send, start_night,
)

pytestmark = pytest.mark.anyio
BIG_AMOUNT = 4_294_967_301


@pytest.mark.parametrize(("condition", "memo", "match"), [
    ('the amount is equal to 4294967301 Taka', None, True),
    ('the amount is not equal to 4294967301 Taka', None, False),
    ('the amount is equal to the string "4294967301"', None, False),
    ('the amount is not equal to the string "4294967301"', None, False),
    ('the amount is more than 4294967300 Taka', None, True),
    ('the amount is more than 4294967301 Taka', None, False),
    ('the amount is at least 4294967301 Taka', None, True),
    ('the amount is less than 4294967302 Taka', None, True),
    ('the amount is less than 4294967301 Taka', None, False),
    ('the amount is no more than 4294967301 Taka', None, True),
    ('the amount is 4294967300 Taka or less', None, False),
    ('the memo is one of these: "Cash", "Gift"', "Cash", True),
    ('the memo is one of these: "Cash", "Gift"', "cash", False),
    ('the memo is equal to "Cash"', " Cash", False),
    ('the memo is none of these: "Cash"', "Gift", True),
    ('the memo is none of these: "Cash"', None, False),
    ('the memo is not equal to "Cash"', None, False),
    ('the memo is missing or null', None, True),
    ('the memo is missing or null', "", False),
    ('the memo is one of an empty list of values, which is never true', "Cash", False),
    ('the memo is none of an empty list of values', "Cash", True),
    ('the memo contains any of these, ignoring case: "CAFÉ", "পুরস্কার"', "cafe\u0301", True),
    ('the memo contains any of these, ignoring case: "CAFÉ", "পুরস্কার"', "নগদ পুরস্কার", True),
    ('the memo contains any of these, ignoring case: ""', "", True),
    ('the memo contains any of these, ignoring case: ""', None, False),
    ('the memo contains any of an empty list of values', "Cash", False),
    ('all of an empty list of conditions are met, which is always true', None, True),
    ('any of an empty list of conditions are met, which is never true', None, False),
    ('it is not the case that the memo is not equal to "Cash"', None, True),
    ('both the amount is at least 1 Taka and either the memo is equal to "Cash" '
     'or the memo is missing or null', None, True),
    ('both the amount is at least 1 Taka and either the memo is equal to "Cash" '
     'or the memo is missing or null', "Other", False),
])
async def test_spoken_operators(client, condition, memo, match):
    night = Night()
    opening = BIG_AMOUNT + 15
    spoken = rule("R-WORDS", condition, "decline it as mule activity")
    await start_night(client, night, ruleset(spoken), balances=(opening,))
    result = await send(client, night.transfer(2, BIG_AMOUNT, memo=memo))
    if match:
        assert_money(result, "DECLINE", opening, reasons=("MULE_ACTIVITY",), matches=("R-WORDS",))
    else:
        assert_money(result, "APPROVE", 15)
    await end_night(client, night, 3)


@pytest.mark.parametrize(("comparison", "match"), [
    ("is equal to the number 1", False),
    ("is not equal to the number 0", False),
    ("is more than the number 0", False),
    ("is one of these: the number 1", False),
    ("is none of these: the number 1", True),
    ("is equal to true", True),
])
async def test_boolean_fact_has_strict_json_type(client, comparison, match):
    night = Night()
    spoken = rule("R-BOOL", f"whether the payee is new {comparison}",
                  "decline it as an account takeover")
    await start_night(client, night, ruleset(spoken), balances=(1_000,))
    result = await send(client, night.transfer(2, 100))
    facts = {"counterparty.is_new": True}
    if match:
        assert_money(result, "DECLINE", 1_000, reasons=("ACCOUNT_TAKEOVER",),
                     matches=("R-BOOL",), facts=facts)
    else:
        assert_money(result, "APPROVE", 900, facts=facts)
    await end_night(client, night, 3)


async def test_priority_codepoint_ties_and_stop_only_on_match(client):
    night = Night()
    positive = "the amount is at least 1 Taka"
    rules = ruleset(
        rule("R-Á", positive, "approve it with no fraud reason", priority=20),
        rule("R-stop", "the amount is less than 1 Taka", priority=1),
        rule("R-B", positive, "decline it as card testing", priority=20),
        rule("R-A", positive, "decline it as mule activity", priority=20, stop=False),
        rule("R-Z", positive, "decline it as an account takeover", priority=10, stop=False),
    )
    await start_night(client, night, rules, balances=(1_000,))
    assert_money(await send(client, night.transfer(2, 100)), "DECLINE", 1_000,
                 reasons=("ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "CARD_TESTING"),
                 matches=("R-Z", "R-A", "R-B"))
    await end_night(client, night, 3)


async def test_contract_multi_match_aggregates_severity_reasons_and_freeze(client):
    night = Night()
    positive = "the amount is at least 1 Taka"
    rules = ruleset(
        rule("R-NONE", positive, priority=5, stop=False),
        rule("R-FREEZE", positive, "decline it as mule activity and freeze the account",
             priority=10, stop=False),
        rule("R-REPEAT", positive, "decline it as mule activity", priority=20, stop=False),
        rule("R-HOLD-STOP", positive, "hold it as card testing", priority=30),
        rule("R-SKIPPED", positive, "decline it as an account takeover", priority=40),
    )
    await start_night(client, night, rules, balances=(1_000,))
    # Contract v1.1 §4 records the team's provisional multi-match policy.
    assert_money(await send(client, night.transfer(2, 100)), "DECLINE", 1_000,
                 reasons=("MULE_ACTIVITY", "CARD_TESTING"),
                 matches=("R-NONE", "R-FREEZE", "R-REPEAT", "R-HOLD-STOP"),
                 actions=({"type": "FREEZE", "account_id": "A-901"},))
    assert_money(await send(client, night.transfer(3, 100)), "DECLINE", 1_000,
                 reasons=("ACCOUNT_FROZEN",))
    await end_night(client, night, 4)


async def test_home_location_wording_references_the_derived_boolean(client):
    night = Night()
    home = rule("R-HOME", "whether the event's location matches the customer's home location "
                "is missing or null")
    await start_night(client, night, ruleset(home))
    assert_money(await send(client, night.transfer(2, 100)), "APPROVE", 99_900,
                 facts={"txn.geo_is_home": True})
    await end_night(client, night, 3)


async def test_activity_list_in_distinct_device_customer_fact(client):
    night = Night()
    device = rule("R-DEVICE", "the number of different customers who logged in or transferred "
                  "on the same device in the 60 minutes before this one is at least 1")
    await start_night(client, night, ruleset(device))
    assert_ack(await send(client, night.login(2, number=902)))
    assert_money(await send(client, night.transfer(3, 100)), "APPROVE", 99_900,
                 matches=("R-DEVICE",), facts={"f.dev_people_60m": 1})
    await end_night(client, night, 4)


async def test_unknown_fact_is_missing_and_default_applies_after_replacement(client):
    night = Night()
    first = rule("R-UNKNOWN", "the customer's risk score is missing or null",
                 "decline it as a dormant reactivation")
    await start_night(client, night, ruleset(first))
    result = await send(client, night.bill(2, 100))
    assert_money(result, "DECLINE", 100_000, reasons=("DORMANT_REACTIVATION",),
                 matches=("R-UNKNOWN",), allow_unknown_facts=True)
    update = ruleset(version="R-2", decision="HOLD", reason="MULE_ACTIVITY")
    assert_ack(await send(client, night.event(3, "RULES_UPDATE", rules=update)))
    assert_money(await send(client, night.bill(4, 100)), "HOLD", 99_900,
                 reasons=("MULE_ACTIVITY",))
    await end_night(client, night, 5)


UNCOMPILABLE_RULE = {
    "id": "R-UNCOMPILABLE",
    "priority": 1,
    "enabled": True,
    "text": "This sentence supplies neither a condition nor a decision.",
}


async def test_failed_start_keeps_config_uses_default_and_consumes_seq(client):
    night = Night()
    bad_rules = ruleset(UNCOMPILABLE_RULE, decision="HOLD", reason="MULE_ACTIVITY")
    initial = night.opening(bad_rules, balances=(500,), capacity=1)
    first = await send(client, initial)
    assert_error(first, 422, "COMPILATION_FAILED")
    assert_money(await send(client, night.transfer(2, 100)), "HOLD", 400,
                 reasons=("MULE_ACTIVITY",))
    assert response_json(await send(client, initial), 422) == response_json(first, 422)
    assert_error(await send(client, night.opening()), 409, "PAYLOAD_MISMATCH")
    assert_money(await send(client, night.transfer(3, 100)), "APPROVE", 300,
                 reasons=("HOLD_CAPACITY_EXCEEDED",))
    await end_night(client, night, 4)


async def test_failed_update_keeps_previous_rules_and_replays_422_after_new_update(client):
    night = Night()
    decline = ruleset(rule("R-OLD", "the amount is at least 1 Taka",
                           "decline it as card testing"))
    await start_night(client, night, decline, balances=(500,))
    bad_update = night.event(2, "RULES_UPDATE", rules=ruleset(UNCOMPILABLE_RULE, version="R-2"))
    first = await send(client, bad_update)
    assert_error(first, 422, "COMPILATION_FAILED")
    assert_money(await send(client, night.transfer(3, 100)), "DECLINE", 500,
                 reasons=("CARD_TESTING",), matches=("R-OLD",))
    assert_ack(await send(client, night.event(4, "RULES_UPDATE", rules=ruleset(version="R-3"))))
    assert response_json(await send(client, bad_update), 422) == response_json(first, 422)
    assert_money(await send(client, night.transfer(5, 100)), "APPROVE", 400)
    await end_night(client, night, 6)
