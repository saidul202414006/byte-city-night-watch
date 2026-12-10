"""Independent audit regressions for input fidelity and spoken rule semantics."""

import asyncio
import copy
import json
from pathlib import Path

import pytest

from night_watch.compiler import compile_rule_text
from night_watch.coordinator import NightWatchCoordinator
from night_watch.evaluator import eval_condition
from night_watch.validation import ApiError, parse_and_validate_raw


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def events():
    fixture = json.loads((Path(__file__).parent / "fixtures" / "Night_Watch_Night_0.json").read_text(encoding="utf8"))
    start = copy.deepcopy(fixture["deliveries"][0]["event"])
    start["config"]["rules"]["rules"] = []
    transfer = copy.deepcopy(fixture["deliveries"][5]["event"])
    transfer["seq"] = 2
    return start, transfer


def compile_condition(condition):
    return compile_rule_text(
        "R", 1, True,
        f"If {condition}, then decline it as mule activity, and don't check any further rules.",
    ).when


@pytest.mark.parametrize("condition", [
    "the largest outgoing payment (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 10 minutes before this one is at least 1 Taka",
    "the sum of earlier card payments of the same card in the 30 minutes before this event is at least 1000 Taka",
    "the largest earlier transfer from the same account in the 160 minutes before this event is at least 1 Taka",
    "the number of earlier transfers or MFS cash-outs of the same device whose amount is at least 20000 in the 60 minutes before this event is at least 1",
])
def test_undefined_aggregate_stays_missing(condition):
    ast = compile_condition(condition)
    assert ast["fact"] == "__undefined__"
    assert not eval_condition(ast, {"amount": 30000}, {})


def test_new_payee_sum_paraphrase():
    ast = compile_condition("the sum of amounts of earlier transfers from the same account whose payee has never been paid before in the 90 minutes before this event is at least 1")
    assert ast == {"fact": "f.out_new_sum_90m", "op": "gte", "value": 1}
    assert not eval_condition(ast, {"amount": 15000}, {"f.out_new_sum_90m": 0})


def test_explicit_numeric_age_not_enum():
    ast = compile_condition("the customer's age band is the number 60 or more")
    assert ast == {"fact": "event.customer.age_band", "op": "gte", "value": 60}
    assert not eval_condition(ast, {"customer": {"age_band": "60+"}}, {})
    assert compile_condition("the customer is aged 60 or more")["value"] == "60+"


@pytest.mark.parametrize(("group", "connective", "expected"), [
    ("all of an empty list of conditions are met, which is always true", "and", False),
    ("any of an empty list of conditions are met, which is never true", "or", True),
])
def test_empty_group_does_not_consume_sibling(group, connective, expected):
    ast = compile_condition(f"{group}, {connective} the amount is at least 100000 Taka")
    assert eval_condition(ast, {"amount": 100000 if expected else 1}, {}) is expected


def test_curly_grammar_preserves_quoted_punctuation():
    rule = compile_rule_text("R", 1, True, 'If the customer’s home city equals "don’t", then hold it for the analysts as mule activity, and don’t check any further rules.')
    assert rule.stop
    assert rule.when == {"fact": "event.customer.home_geo", "op": "eq", "value": "don’t"}


@pytest.mark.parametrize("raw", [b'{"x":NaN}', b'{"x":Infinity}', b'{"x":-Infinity}', b'{"x":1e9999}', b'\xff'])
def test_nonfinite_or_invalid_encoding_rejected(raw):
    with pytest.raises(ApiError) as error:
        parse_and_validate_raw(raw)
    assert error.value.code == "MALFORMED_JSON"


@pytest.mark.anyio
async def test_arbitrary_input_ints_and_duplicate_precision(events):
    start, transfer = events
    start["config"]["accounts"][0]["balance"] = 10**30
    c = NightWatchCoordinator()
    async def send(event):
        return await c.handle_raw_request(json.dumps(event).encode())
    assert (await send(start))[0] == 200
    transfer["amount"] = 2**64
    transfer["extra"] = 2**64
    status, body = await send(transfer)
    assert status == 200
    assert body["balance_after"] == 10**30 - 2**64
    assert await send(transfer) == (status, body)
    transfer["extra"] += 1
    with pytest.raises(ApiError) as error:
        await send(transfer)
    assert error.value.code == "PAYLOAD_MISMATCH"


@pytest.mark.anyio
async def test_cancelled_duplicate_does_not_cancel_execution(events):
    start, transfer = events
    start["config"]["gap_timeout_ms"] = 30
    c = NightWatchCoordinator()
    async def send(event):
        return await c.handle_raw_request(json.dumps(event).encode())
    await send(start)
    transfer["seq"] = 3
    original = asyncio.create_task(send(transfer))
    duplicate = asyncio.create_task(send(transfer))
    await asyncio.sleep(.005)
    original.cancel()
    with pytest.raises(asyncio.CancelledError):
        await original
    result = await duplicate
    assert result[0] == 200
    assert result[1]["balance_after"] == 65000
    assert await send(transfer) == result


@pytest.mark.parametrize("mutation", ["negative_balance", "duplicate_account", "duplicate_owner", "reversed_interval"])
def test_invalid_opening_configuration(events, mutation):
    start, _ = events
    config = start["config"]
    if mutation == "negative_balance":
        config["accounts"][0]["balance"] = -1
    elif mutation in ("duplicate_account", "duplicate_owner"):
        account = dict(config["accounts"][0])
        if mutation == "duplicate_owner":
            account["account_id"] = "A-other"
        config["accounts"].append(account)
    else:
        config["night_end"] = "2026-12-09T00:00:00+06:00"
    with pytest.raises(ApiError) as error:
        parse_and_validate_raw(json.dumps(start).encode())
    assert error.value.code == "INVALID_FIELD"


@pytest.mark.anyio
async def test_wrong_account_owner_does_not_consume_seq(events):
    start, transfer = events
    c = NightWatchCoordinator()
    await c.handle_raw_request(json.dumps(start).encode())
    invalid = copy.deepcopy(transfer)
    invalid["customer"]["id"] = "C-WRONG"
    with pytest.raises(ApiError) as error:
        await c.handle_raw_request(json.dumps(invalid).encode())
    assert error.value.code == "INVALID_FIELD"
    assert (await c.handle_raw_request(json.dumps(transfer).encode()))[1]["balance_after"] == 65000


@pytest.mark.anyio
async def test_sparse_large_sequence_does_not_allocate_missing_slots(events):
    start, transfer = events
    start["config"]["gap_timeout_ms"] = 10
    c = NightWatchCoordinator()
    await c.handle_raw_request(json.dumps(start).encode())
    transfer["seq"] = 10**30
    result = await asyncio.wait_for(c.handle_raw_request(json.dumps(transfer).encode()), 1)
    assert result[1]["balance_after"] == 65000
    late = dict(transfer, seq=2)
    with pytest.raises(ApiError) as error:
        await c.handle_raw_request(json.dumps(late).encode())
    assert error.value.code == "STALE_SEQ"


@pytest.mark.anyio
async def test_staggered_gaps_keep_their_original_deadlines(events):
    start, transfer = events
    start["config"]["gap_timeout_ms"] = 100
    c = NightWatchCoordinator()
    async def send(event):
        return await c.handle_raw_request(json.dumps(event).encode())
    await send(start)
    first = asyncio.create_task(send(dict(transfer, seq=4)))
    await asyncio.sleep(.06)
    second = asyncio.create_task(send(dict(transfer, seq=6)))
    await first
    assert not second.done()
    assert (await second)[1]["balance_after"] == 50000
