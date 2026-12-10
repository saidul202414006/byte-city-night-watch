from datetime import datetime

import pytest

from .support import Night, assert_ack, assert_money, end_night, payee, rule, ruleset, send, start_night

pytestmark = pytest.mark.anyio

OUTGOING = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"
STALE_FEATURE = "the number of card payments on the same card in the 5 minutes before this one"


def probe_rules(phrases):
    # Only R-PROBE evaluates to a match. The enabled readers still determine
    # the facts response, including readers after R-PROBE's stopping match.
    probe = rule("R-PROBE", "the amount is at least 1 Taka", priority=0)
    disabled = rule("R-DISABLED", f"{STALE_FEATURE} is missing or null", priority=-1,
                    enabled=False)
    readers = [
        rule(f"R-READ-{index}", f"{phrase} is missing or null")
        for index, phrase in enumerate(phrases.values(), start=1)
    ]
    return ruleset(probe, disabled, *readers, version="R-FACTS")


async def install_and_probe(client, night, event, phrases, facts, balance):
    assert phrases.keys() == facts.keys()
    elapsed = datetime.fromisoformat(event["ts"]) - night.start
    update = night.event(event["seq"] - 1, "RULES_UPDATE",
                         seconds=int(elapsed.total_seconds()) - 1, rules=probe_rules(phrases))
    assert_ack(await send(client, update))
    assert_money(await send(client, event), "APPROVE", balance, matches=("R-PROBE",), facts=facts)


BUILT_INS = {
    "account.balance": "the account's available balance just before this event",
    "txn.hour": "the hour in Dhaka when this event happened",
    "txn.geo_is_home": "whether the event's location matches the customer's home city",
    "txn.amount_pct_of_monthly_avg": "the amount as a percentage of the customer's average monthly outgoing amount",
    "counterparty.is_new": "whether the payee is new",
    "counterparty.first_seen_days": "the number of days since the customer first paid this payee",
    "counterparty.confirmed_fraud": "whether the payee is confirmed as a fraudster",
    "counterparty.mins_since_beneficiary_add": "the minutes since the customer last added this payee as a beneficiary",
}


async def test_eight_built_in_facts_nulls_and_rules_reached(client):
    night = Night()
    await start_night(client, night, balances=(2_000,))
    beneficiary = {key: value for key, value in payee().items() if key != "first_seen"}
    add = night.profile(2, "BENEFICIARY_ADD", seconds=5_340, beneficiary=beneficiary)
    assert_ack(await send(client, add))

    probe = night.transfer(4, 1_001, seconds=5_401, first_seen="2026-12-10", geo="rajshahi")
    await install_and_probe(client, night, probe, BUILT_INS, {
        "account.balance": 2_000,
        "txn.hour": 0,
        "txn.geo_is_home": False,
        "txn.amount_pct_of_monthly_avg": 3,
        "counterparty.is_new": False,
        "counterparty.first_seen_days": 1,
        "counterparty.confirmed_fraud": False,
        "counterparty.mins_since_beneficiary_add": 1,
    }, 999)
    assert_money(await send(client, night.bill(5, 600, seconds=5_402)), "APPROVE", 399,
                 matches=("R-PROBE",), facts={
                     "account.balance": 999,
                     "txn.hour": 0,
                     "txn.geo_is_home": None,
                     "txn.amount_pct_of_monthly_avg": 2,
                     "counterparty.is_new": None,
                     "counterparty.first_seen_days": None,
                     "counterparty.confirmed_fraud": None,
                     "counterparty.mins_since_beneficiary_add": None,
                 })
    assert_money(await send(client, night.bill(6, 400, seconds=5_403)), "DECLINE", 399,
                 reasons=("INSUFFICIENT_FUNDS",))
    remittance = night.money(7, "REMITTANCE_IN", 10, seconds=5_404, source_country="MY")
    assert_money(await send(client, remittance), "APPROVE", 409)
    await end_night(client, night, 8, seconds=5_405)


CARD_FACTS = {
    "f.card_30m": "the number of card payments on the same card in the 30 minutes before this one",
    "f.card_cnt_5m": STALE_FEATURE,
    "f.card_count_10m": "the number of card payments on the same card in the 10 minutes before this one",
    "f.card_max_120m": "the largest card payment on the same card in the 120 minutes before this one including this one",
    "f.card_max_30m": "the largest earlier card payment on the same card in the 30 minutes before this one",
    "f.card_txn_15m": "the number of card payments on the same card in the 15 minutes before this one",
    "f.small_card_10m": "the number of card payments of at most 100 Taka on the same card in the 10 minutes before this one",
}


async def test_card_windows_boundaries_current_max_and_missing_card_key(client):
    night = Night()
    await start_night(client, night)
    history = [
        (1, 500), (5_400, 40), (5_401, 90), (6_301, 105), (6_600, 100),
        (6_601, 100), (6_900, 101), (6_901, 99),
    ]
    balance = 100_000
    for seq, (seconds, amount) in enumerate(history, start=2):
        balance -= amount
        assert_money(await send(client, night.card(seq, amount, seconds=seconds)), "APPROVE", balance)
    assert_money(await send(client, night.card(10, 800, seconds=7_199, card_id="CARD-2")),
                 "APPROVE", 98_065)
    await install_and_probe(client, night, night.card(12, 120, seconds=7_201), CARD_FACTS, {
        "f.card_30m": 6,
        "f.card_cnt_5m": 1,
        "f.card_count_10m": 3,
        "f.card_max_120m": 500,
        "f.card_max_30m": 105,
        "f.card_txn_15m": 5,
        "f.small_card_10m": 2,
    }, 97_945)
    assert_money(await send(client, night.card(13, 700, seconds=7_202, card_id="CARD-3")),
                 "APPROVE", 97_245, matches=("R-PROBE",), facts={
                     "f.card_30m": 0,
                     "f.card_cnt_5m": 0,
                     "f.card_count_10m": 0,
                     "f.card_max_120m": 700,
                     "f.card_max_30m": None,
                     "f.card_txn_15m": 0,
                     "f.small_card_10m": 0,
                 })
    assert_money(await send(client, night.bill(14, 10, seconds=7_203)), "APPROVE", 97_235,
                 matches=("R-PROBE",), facts=dict.fromkeys(CARD_FACTS))
    await end_night(client, night, 15, seconds=7_204)


CASH_FACTS = {
    "f.agents_90m": "the number of different MFS agents for MFS cash-outs on the same account in the 90 minutes before this one including this one",
    "f.cash_count_60m": "the number of MFS cash-outs by the same customer in the 60 minutes before this one",
    "f.cash_max_45m": "the largest earlier MFS cash-out on the same account in the 45 minutes before this one",
    "f.cashouts_10m": "the number of MFS cash-outs on the same account in the 10 minutes before this one",
}


async def test_mfs_account_and_customer_windows_and_distinct_agents(client):
    night = Night()
    await start_night(client, night)
    history = [
        (1_800, 400, "AG-OUT"), (1_801, 330, "AG-2"), (3_601, 20, "AG-1"),
        (4_500, 250, "AG-1"), (4_501, 180, "AG-1"), (6_600, 80, "AG-1"),
        (6_601, 70, "AG-1"),
    ]
    balance = 100_000
    for seq, (seconds, amount, agent_id) in enumerate(history, start=2):
        balance -= amount
        event = night.cash(seq, amount, seconds=seconds, agent_id=agent_id)
        assert_money(await send(client, event), "APPROVE", balance)
    other = night.cash(9, 900, number=902, seconds=7_199, agent_id="AG-OTHER")
    assert_money(await send(client, other), "APPROVE", 99_100)
    probe = night.cash(11, 60, seconds=7_201, agent_id="AG-NEW")
    await install_and_probe(client, night, probe, CASH_FACTS, {
        "f.agents_90m": 3,
        "f.cash_count_60m": 5,
        "f.cash_max_45m": 180,
        "f.cashouts_10m": 1,
    }, 98_610)
    await end_night(client, night, 12, seconds=7_202)


PAYEE_FACTS = {
    "f.cp_senders_30m": "the number of different sending accounts that transferred to the same payee in the 30 minutes before this one including this one",
    "f.payers_60m": "the number of different sending accounts that transferred to the same payee in the 60 minutes before this one excluding this one",
    "f.senders_15m": "the number of different sending accounts that transferred to the same payee in the 15 minutes before this one including this one",
    "f.senders_to_cp_60m": "the number of different sending accounts that transferred to the same payee in the 60 minutes before this one including this one",
}


async def test_distinct_senders_include_current_only_where_defined(client):
    night = Night()
    await start_night(client, night, balances=(100_000,) * 5)
    history = [
        (1_800, 905, "X-700", 99_900),
        (1_801, 902, "X-700", 99_900),
        (1_802, 904, "X-700", 99_900),
        (3_601, 903, "X-700", 99_900),
        (4_500, 903, "X-700", 99_800),
        (4_501, 902, "X-700", 99_800),
        (5_399, 904, "X-701", 99_800),
    ]
    for seq, (seconds, number, to, balance) in enumerate(history, start=2):
        event = night.transfer(seq, 100, seconds=seconds, number=number, to=to)
        assert_money(await send(client, event), "APPROVE", balance)
    await install_and_probe(client, night, night.transfer(10, 100, seconds=5_401), PAYEE_FACTS, {
        "f.cp_senders_30m": 3,
        "f.payers_60m": 3,
        "f.senders_15m": 2,
        "f.senders_to_cp_60m": 4,
    }, 99_900)
    await end_night(client, night, 11, seconds=5_402)


DEVICE_AND_LOGIN_FACTS = {
    "f.cust_amt_60m": "the sum of amounts on earlier transfers or logins by the same customer in the 60 minutes before this one",
    "f.dev_big_60m": "the number of transfers or MFS cash-outs of at least 10000 Taka on the same device in the 60 minutes before this one",
    "f.dev_fail_30m": "the number of failed logins on the same device in the 30 minutes before this one",
    "f.dev_people_60m": "the number of different customers (from logins or transfers) on the same device in the 60 minutes before this one",
    "f.devices_60m": "the number of different devices on which the same customer logged in in the 60 minutes before this one",
    "f.failed_25m": "the number of failed logins by the same customer in the 25 minutes before this one",
    **{
        f"f.failed_logins_{window}m":
            f"the number of failed logins by the same customer in the {window} minutes before this one"
        for window in (20, 30, 45, 60)
    },
    "f.mins_since_fail": "the minutes since the same customer's latest failed login",
    "f.mins_since_login": "the minutes since the same customer's latest successful login",
}


async def test_login_and_device_features_count_matching_customer_or_device(client):
    night = Night()
    await start_night(client, night, balances=(100_000,) * 3)
    for seq, seconds in enumerate((4, 5, 905, 1_804, 1_805, 2_105, 2_405, 2_600, 2_700), start=2):
        device = {905: "D-other", 2_105: "D-other", 2_700: "D-new"}.get(seconds, "D-shared")
        login = night.login(seq, seconds=seconds, device_id=device, success=seconds == 2_700,
                            number=902 if seconds == 2_600 else 901)
        assert_ack(await send(client, login))
    assert_money(await send(client, night.transfer(11, 10_000, number=902, seconds=2_701)),
                 "APPROVE", 90_000)
    assert_money(await send(client, night.transfer(12, 9_999, seconds=2_702)),
                 "APPROVE", 90_001)
    other_device = night.transfer(13, 10_000, seconds=3_500, device_id="D-other")
    assert_money(await send(client, other_device), "APPROVE", 80_001)
    assert_money(await send(client, night.transfer(14, 10_000, number=903, seconds=3_510)),
                 "APPROVE", 90_000)
    await install_and_probe(client, night, night.transfer(16, 100, seconds=3_605),
                            DEVICE_AND_LOGIN_FACTS, {
        "f.cust_amt_60m": 19_999,
        "f.dev_big_60m": 2,
        "f.dev_fail_30m": 3,
        "f.dev_people_60m": 3,
        "f.devices_60m": 3,
        "f.failed_25m": 2,
        "f.failed_logins_20m": 1,
        "f.failed_logins_30m": 3,
        "f.failed_logins_45m": 5,
        "f.failed_logins_60m": 6,
        "f.mins_since_fail": 20,
        "f.mins_since_login": 15,
    }, 79_901)
    await end_night(client, night, 17, seconds=3_606)


async def test_fields_outside_event_schema_are_ignored_by_history_features(client):
    night = Night()
    await start_night(client, night)
    login = night.login(2, success=True) | {"amount": 12_345}
    cash = night.cash(3, 10_000) | {"device_id": "D-shared"}
    assert_ack(await send(client, login))
    assert_money(await send(client, cash), "APPROVE", 90_000)
    expected = {"f.cust_amt_60m": 0, "f.dev_big_60m": 0}
    phrases = {key: DEVICE_AND_LOGIN_FACTS[key] for key in expected}
    await install_and_probe(client, night, night.transfer(5, 100), phrases, expected, 89_900)
    await end_night(client, night, 6)


OUTGOING_AND_LATEST_FACTS = {
    "f.bills_20m": "the number of bill payments on the same account in the 20 minutes before this one",
    "f.last_memo": "the memo on the latest earlier transfer from the same account",
    "f.last_out_memo": "the memo on the latest earlier transfer or MFS cash-out from the same account",
    "f.last_reset_method": "the method of the same customer's latest password reset",
    "f.mins_since_device_change": "the minutes since the same customer's latest device change",
    "f.mins_since_out": f"the minutes since the latest of the same account's {OUTGOING}",
    "f.mins_since_reset": "the minutes since the same customer's latest password reset",
    "f.mins_since_sim_swap": "the minutes since the same customer's latest SIM swap",
    "f.new_device": "the new device from the same customer's latest device change",
    "f.out_cnt_60m": f"the number of {OUTGOING} from the same account in the 60 minutes before this one",
    **{
        f"f.out_count_{window}m":
            f"the number of {OUTGOING} from the same account in the {window} minutes before this one"
        for window in (10, 15, 20, 25, 30)
    },
    "f.out_new_sum_90m": "the sum of earlier transfers to new payees from the same account in the 90 minutes before this one",
    "f.out_sum_30m_inc": f"the sum of amounts of {OUTGOING} from the same account in the 30 minutes before this one including this one",
    **{
        f"f.out_sum_{window}m":
            f"the sum of amounts of {OUTGOING} from the same account in the {window} minutes before this one excluding this one"
        for window in (15, 30, 60, 90)
    },
    "f.tr_max_60m": "the largest earlier transfer from the same account in the 60 minutes before this one",
}


async def test_all_money_out_types_and_declined_events_feed_history_before_update(client):
    night = Night()
    await start_night(client, night)
    history = [
        night.transfer(2, 800, seconds=1, memo="old"),
        night.transfer(3, 700, seconds=1_800, first_seen="2026-10-01"),
        night.transfer(4, 600, seconds=1_801, first_seen="2026-10-01", memo="previous transfer"),
        night.card(5, 50, seconds=3_601),
        night.bill(6, 100, seconds=3_901),
        night.bill(7, 200, seconds=4_201),
        night.cash(8, 300, seconds=4_501),
    ]
    balance = 100_000
    for event in history:
        balance -= event["amount"]
        assert_money(await send(client, event), "APPROVE", balance)
    declined = night.transfer(9, 100_000, seconds=4_801)
    assert_money(await send(client, declined), "DECLINE", balance, reasons=("INSUFFICIENT_FUNDS",))
    assert_money(await send(client, night.cash(10, 400, seconds=5_300, memo="last cash")),
                 "APPROVE", 96_850)
    assert_ack(await send(client, night.profile(11, "SIM_SWAP", seconds=5_310)))
    reset = night.profile(12, "PASSWORD_RESET", seconds=5_340, device_id="D-old", method="SMS_OTP")
    assert_ack(await send(client, reset))
    device = night.profile(13, "DEVICE_CHANGE", seconds=5_350,
                           old_device_id="D-old", new_device_id="D-new")
    assert_ack(await send(client, device))
    await install_and_probe(client, night, night.transfer(15, 100, seconds=5_401),
                            OUTGOING_AND_LATEST_FACTS, {
        "f.bills_20m": 1,
        "f.last_memo": None,
        "f.last_out_memo": "last cash",
        "f.last_reset_method": "SMS_OTP",
        "f.mins_since_device_change": 0,
        "f.mins_since_out": 1,
        "f.mins_since_reset": 1,
        "f.mins_since_sim_swap": 1,
        "f.new_device": "D-new",
        "f.out_cnt_60m": 7,
        "f.out_count_10m": 2,
        "f.out_count_15m": 3,
        "f.out_count_20m": 4,
        "f.out_count_25m": 5,
        "f.out_count_30m": 6,
        "f.out_new_sum_90m": 100_800,
        "f.out_sum_30m_inc": 101_150,
        "f.out_sum_15m": 100_700,
        "f.out_sum_30m": 101_050,
        "f.out_sum_60m": 101_650,
        "f.out_sum_90m": 103_150,
        "f.tr_max_60m": 100_000,
    }, 96_750)
    await end_night(client, night, 16, seconds=5_402)
