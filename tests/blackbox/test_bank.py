import asyncio

import pytest

from .support import (
    Night, assert_ack, assert_money, end_night, rule, ruleset, send, start_night, taka_saved,
)

pytestmark = pytest.mark.anyio


async def test_ledger_internal_credit_hold_capture_release_and_dhaka_hour(client):
    night = Night()
    hold = rule("R-REVIEW", 'the memo is equal to "review"', "hold it as mule activity")
    await start_night(client, night, ruleset(hold), balances=(1_000, 200), capacity=1)

    assert_money(await send(client, night.money(2, "SALARY_CREDIT", 100, source="Employer")),
                 "APPROVE", 1_100)
    assert_money(await send(client, night.money(3, "REMITTANCE_IN", 300, source_country="MY")),
                 "APPROVE", 1_400)
    assert_money(await send(client, night.transfer(4, 100, to="A-902")), "APPROVE", 1_300)
    assert_money(await send(client, night.transfer(5, 200, to="A-902", memo="review")), "HOLD",
                 1_100, reasons=("MULE_ACTIVITY",), matches=("R-REVIEW",))
    assert_money(await send(client, night.bill(6, 301, number=902)), "DECLINE", 300,
                 reasons=("INSUFFICIENT_FUNDS",))

    assert_ack(await send(client, night.event(7, "ANALYST_VERDICT", ref_seq=5, verdict="LEGIT")))
    assert_money(await send(client, night.bill(8, 1, number=902)), "APPROVE", 499)
    assert_ack(await send(client, night.event(9, "ANALYST_VERDICT", ref_seq=5, verdict="LEGIT")))
    assert_money(await send(client, night.bill(10, 1, number=902)), "APPROVE", 498)

    # The hold is resolved, but the 22:00 Dhaka capacity is still consumed.
    late_delivery = night.transfer(11, 50, to="A-902", memo="review", seconds=1_799)
    late_delivery["received_at"] = "2026-12-10T23:01:00+06:00"
    assert_money(await send(client, late_delivery), "APPROVE", 1_050,
                 reasons=("HOLD_CAPACITY_EXCEEDED",), matches=("R-REVIEW",))
    assert_money(await send(client, night.transfer(12, 150, memo="review", seconds=1_800)),
                 "HOLD", 900, reasons=("MULE_ACTIVITY",), matches=("R-REVIEW",))
    assert_ack(await send(client, night.event(13, "ANALYST_VERDICT", ref_seq=12, verdict="FRAUD",
                                             seconds=1_801)))
    assert_ack(await send(client, night.event(14, "ANALYST_VERDICT", ref_seq=12, verdict="FRAUD",
                                             seconds=1_802)))
    assert_money(await send(client, night.bill(15, 1_050, seconds=1_803)), "APPROVE", 0)
    assert_money(await send(client, night.bill(16, 548, number=902, seconds=1_804)), "APPROVE", 0)
    await end_night(client, night, 17, seconds=1_805)


async def test_verdict_on_approved_transfer_marks_payee_and_freeze_is_permanent(client):
    night = Night()
    fraud = rule("R-FRAUD", "whether the payee is confirmed as a fraudster is equal to true",
                 "decline it as an account takeover and freeze the account")
    await start_night(client, night, ruleset(fraud), balances=(1_000, 500))
    confirmed = "counterparty.confirmed_fraud"

    assert_money(await send(client, night.transfer(2, 100)), "APPROVE", 900,
                 facts={confirmed: False})
    assert_ack(await send(client, night.event(3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD")))
    assert_money(await send(client, night.transfer(4, 100, to="X-701")), "APPROVE", 800,
                 facts={confirmed: False})
    assert_money(await send(client, night.transfer(5, 100)), "DECLINE", 800,
                 reasons=("ACCOUNT_TAKEOVER",), matches=("R-FRAUD",),
                 actions=({"type": "FREEZE", "account_id": "A-901"},), facts={confirmed: True})
    assert_ack(await send(client, night.event(6, "RULES_UPDATE", rules=ruleset(version="R-2"))))
    assert_ack(await send(client, night.event(7, "ANALYST_VERDICT", ref_seq=5, verdict="LEGIT")))
    assert_money(await send(client, night.bill(8, 801)), "DECLINE", 800,
                 reasons=("ACCOUNT_FROZEN",))
    assert_money(await send(client, night.money(9, "SALARY_CREDIT", 50, source="Employer")),
                 "APPROVE", 850)
    assert_money(await send(client, night.money(10, "REMITTANCE_IN", 10, source_country="MY")),
                 "APPROVE", 860)
    assert_money(await send(client, night.transfer(11, 25, to="A-901", number=902)),
                 "APPROVE", 475)
    assert_money(await send(client, night.bill(12, 1)), "DECLINE", 885,
                 reasons=("ACCOUNT_FROZEN",))
    await end_night(client, night, 13)


async def test_parallel_sessions_isolate_rules_balances_history_freeze_and_fraud(client):
    left, right = Night(), Night()
    freeze = rule("R-LEFT", 'the memo is equal to "freeze"',
                  "decline it as an account takeover and freeze the account")
    previous = rule("R-PREVIOUS", "the number of outgoing payments (transfers, MFS cash-outs, "
                    "card payments or bill payments) from the same account in the 10 minutes "
                    "before this one is at least 1")
    confirmed = rule("R-CONFIRMED", "whether the payee is confirmed as a fraudster is equal to true")
    await asyncio.gather(
        start_night(client, left, ruleset(freeze), balances=(500, 500)),
        start_night(client, right, ruleset(confirmed, previous), balances=(300, 300)),
    )
    left_first, right_first = await asyncio.gather(
        send(client, left.transfer(2, 100, memo="freeze")),
        send(client, right.transfer(2, 100, memo="freeze")),
    )
    assert_money(left_first, "DECLINE", 500, reasons=("ACCOUNT_TAKEOVER",),
                 matches=("R-LEFT",), actions=({"type": "FREEZE", "account_id": "A-901"},))
    assert_money(right_first, "APPROVE", 200,
                 facts={"f.out_count_10m": 0, "counterparty.confirmed_fraud": False})
    verdict, second = await asyncio.gather(
        send(client, left.event(3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD")),
        send(client, right.transfer(3, 50)),
    )
    assert_ack(verdict)
    assert_money(second, "APPROVE", 150, matches=("R-PREVIOUS",),
                 facts={"f.out_count_10m": 1, "counterparty.confirmed_fraud": False})

    update, right_third = await asyncio.gather(
        send(client, left.event(4, "RULES_UPDATE", rules=ruleset(confirmed, previous, version="R-2"))),
        send(client, right.transfer(4, 100, number=902)),
    )
    assert_ack(update)
    assert_money(right_third, "APPROVE", 200,
                 facts={"f.out_count_10m": 0, "counterparty.confirmed_fraud": False})
    left_check, right_check = await asyncio.gather(
        send(client, left.transfer(5, 100, number=902)),
        send(client, right.transfer(5, 100)),
    )
    assert_money(left_check, "APPROVE", 400, matches=("R-CONFIRMED",),
                 facts={"f.out_count_10m": 0, "counterparty.confirmed_fraud": True})
    assert_money(right_check, "APPROVE", 50, matches=("R-PREVIOUS",),
                 facts={"f.out_count_10m": 2, "counterparty.confirmed_fraud": False})
    assert_money(await send(client, left.bill(6, 100)), "DECLINE", 500,
                 reasons=("ACCOUNT_FROZEN",))
    await asyncio.gather(end_night(client, left, 7), end_night(client, right, 6))


@pytest.mark.parametrize(("stop_initial_attack", "reference"), [(True, 450.0), (False, 250.0)])
async def test_taka_consequence_path_with_multiple_followups(client, stop_initial_attack, reference):
    night = Night()
    hold = rule("R-HOLD", 'the memo contains any of these, ignoring case: "review"',
                "hold it as a social engineering scam", priority=20)
    block = rule("R-STOP", 'the memo is equal to "initial attack"',
                 "decline it as an account takeover", enabled=stop_initial_attack)
    await start_night(client, night, ruleset(hold, block), balances=(5_000,))

    first = await send(client, night.transfer(2, 600, memo="initial attack"))
    if stop_initial_attack:
        assert_money(first, "DECLINE", 5_000, reasons=("ACCOUNT_TAKEOVER",), matches=("R-STOP",))
    else:
        assert_money(first, "APPROVE", 4_400)

    observed = [(2, 600, first.json()["decision"])]
    fraud = {2}
    seq = 3
    balance = first.json()["balance_after"]
    # The grader chooses later deliveries based on the observed decision.
    if first.json()["decision"] == "APPROVE":
        second = await send(client, night.transfer(seq, 400, memo="review follow-up 1"))
        balance -= 400
        assert_money(second, "HOLD", balance, reasons=("SOCIAL_ENGINEERING_SCAM",),
                     matches=("R-HOLD",))
        observed.append((seq, 400, second.json()["decision"]))
        fraud.add(seq)
        seq += 1
        third = await send(client, night.transfer(seq, 500, memo="follow-up 2"))
        balance -= 500
        assert_money(third, "APPROVE", balance)
        observed.append((seq, 500, third.json()["decision"]))
        fraud.add(seq)
        seq += 1

    legitimate = await send(client, night.transfer(seq, 100, memo="review genuine payment"))
    assert_money(legitimate, "HOLD", balance - 100, reasons=("SOCIAL_ENGINEERING_SCAM",),
                 matches=("R-HOLD",))
    observed.append((seq, 100, legitimate.json()["decision"]))
    assert taka_saved(observed, fraud) == reference
    await end_night(client, night, seq + 1)
