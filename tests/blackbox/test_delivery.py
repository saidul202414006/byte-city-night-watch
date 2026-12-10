import asyncio

import pytest

from .support import (
    Night, assert_ack, assert_error, assert_money, end_night, response_json, rule,
    ruleset, send, start_night,
)

pytestmark = pytest.mark.anyio


async def test_thirty_concurrent_requests_have_exact_seq_ordered_balances(client):
    night = Night()
    await start_night(client, night, balances=(1_017,))
    sequences = list(range(2, 32))
    responses = await asyncio.gather(
        *(send(client, night.transfer(seq, 100)) for seq in reversed(sequences))
    )
    for seq, response in zip(reversed(sequences), responses, strict=True):
        if seq <= 11:
            assert_money(response, "APPROVE", 1_017 - 100 * (seq - 1))
        else:
            assert_money(response, "DECLINE", 17, reasons=("INSUFFICIENT_FUNDS",))
    await end_night(client, night, 32)


async def test_staggered_out_of_order_wave_and_buffered_duplicates(client):
    night = Night()
    await start_night(client, night, balances=(500,))
    later = night.transfer(4, 150)
    async with asyncio.TaskGroup() as group:
        original = group.create_task(send(client, later))
        await asyncio.sleep(0.03)
        same = group.create_task(send(client, dict(reversed(list(later.items())))))
        mismatch = group.create_task(send(client, later | {"amount": 151}))
        await asyncio.sleep(0.03)
        middle = group.create_task(send(client, night.transfer(3, 100)))
        await asyncio.sleep(0.02)
        earlier = group.create_task(send(client, night.transfer(2, 200)))

    assert_money(earlier.result(), "APPROVE", 300)
    assert_money(middle.result(), "APPROVE", 200)
    assert_money(original.result(), "APPROVE", 50)
    assert response_json(same.result(), 200) == response_json(original.result(), 200)
    assert_error(mismatch.result(), 409, "PAYLOAD_MISMATCH")
    await end_night(client, night, 5)


async def test_missing_seq_can_arrive_before_1500ms_and_unblock_waiter(client):
    night = Night()
    await start_night(client, night, balances=(450,))
    async with asyncio.TaskGroup() as group:
        later = group.create_task(send(client, night.transfer(3, 300)))
        await asyncio.sleep(1.1)
        assert not later.done(), "seq 3 completed before the 1500 ms gap timeout"
        earlier = await send(client, night.transfer(2, 200))
    assert_money(earlier, "APPROVE", 250)
    assert_money(later.result(), "DECLINE", 250, reasons=("INSUFFICIENT_FUNDS",))
    await end_night(client, night, 4)


async def test_gap_times_out_and_late_event_never_enters_history(client):
    night = Night()
    reads_history = rule("R-COUNT", "the number of outgoing payments (transfers, MFS cash-outs, "
                         "card payments or bill payments) from the same account in the 10 minutes "
                         "before this one is at least 1")
    await start_night(client, night, ruleset(reads_history), balances=(500,))
    loop = asyncio.get_running_loop()
    begin = loop.time()
    later = night.transfer(3, 100)
    first = await send(client, later)
    elapsed = loop.time() - begin
    # Monotonic client timing includes transport overhead. Use a bounded
    # observation window and check the late-slot state separately.
    assert 1.48 <= elapsed < 3.0, f"1500 ms gap observed as {elapsed:.3f}s"
    assert_money(first, "APPROVE", 400, facts={"f.out_count_10m": 0})
    await asyncio.sleep(4.05)
    late = night.transfer(2, 200)
    assert_error(await send(client, late), 409, "STALE_SEQ")
    assert_error(await send(client, late | {"amount": False}), 400, "INVALID_FIELD")
    assert response_json(await send(client, later), 200) == response_json(first, 200)
    assert_money(await send(client, night.transfer(4, 100)), "APPROVE", 300,
                 matches=("R-COUNT",), facts={"f.out_count_10m": 1})
    await end_night(client, night, 5)


async def test_consecutive_missing_slots_skip_together_and_later_gap_gets_a_fresh_timer(client):
    night = Night()
    await start_night(client, night, balances=(500,))
    loop = asyncio.get_running_loop()
    begin = loop.time()
    async with asyncio.TaskGroup() as group:
        seq_four = group.create_task(send(client, night.transfer(4, 100)))
        first = await seq_four
        first_at = loop.time()
        # A genuinely new gap is exposed only after the first wave drains.
        seq_six = group.create_task(send(client, night.transfer(6, 100)))
        second = await seq_six
        second_at = loop.time()
    first_wait = first_at - begin
    second_wait = second_at - first_at
    assert 1.48 <= first_wait < 2.8, f"Consecutive missing seqs waited {first_wait:.3f}s"
    assert 1.2 <= second_wait < 2.8, f"Later gap waited {second_wait:.3f}s"
    assert_money(first, "APPROVE", 400)
    assert_money(second, "APPROVE", 300)
    await end_night(client, night, 7)


async def test_processed_duplicate_returns_first_decision_after_rule_update(client):
    night = Night()
    await start_night(client, night, balances=(500,))
    withdrawal = night.transfer(2, 100, ignored_metadata={"marker": True})
    first = await send(client, withdrawal)
    assert_money(first, "APPROVE", 400)
    decline = ruleset(rule("R-BLOCK", "the amount is at least 1 Taka",
                           "decline it as card testing"), version="R-2")
    assert_ack(await send(client, night.event(3, "RULES_UPDATE", rules=decline)))
    reordered = dict(reversed(list(withdrawal.items())))
    assert response_json(await send(client, reordered), 200) == response_json(first, 200)
    assert_error(await send(client, withdrawal | {"amount": 101}), 409, "PAYLOAD_MISMATCH")
    changed_extra = withdrawal | {"ignored_metadata": {"marker": 1}}
    assert_error(await send(client, changed_extra), 409, "PAYLOAD_MISMATCH")
    # Contract v1.1 §2.3 puts schema validation ahead of sequence coordination.
    assert_error(await send(client, withdrawal | {"amount": True}), 400, "INVALID_FIELD")
    assert_money(await send(client, night.transfer(4, 100)), "DECLINE", 400,
                 reasons=("CARD_TESTING",), matches=("R-BLOCK",))
    await end_night(client, night, 5)
