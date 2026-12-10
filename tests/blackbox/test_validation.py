import asyncio
import copy

import pytest

from .support import Night, assert_error, assert_money, end_night, send, start_night

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("body", [b'{"seq":2,', b'[]', b'null'], ids=[
    "syntax", "array", "null",
])
async def test_malformed_json_leaves_next_seq_available(client, body):
    night = Night()
    await start_night(client, night, balances=(1_000,))
    async with asyncio.timeout(8):
        bad = await client.post("decide", content=body, headers={"Content-Type": "application/json"})
    assert_error(bad, 400, "MALFORMED_JSON")
    assert_money(await send(client, night.transfer(2, 100)), "APPROVE", 900)
    await end_night(client, night, 3)


@pytest.mark.parametrize(("path", "value", "code"), [
    ("amount", None, "MISSING_FIELD"),
    ("customer.home_geo", None, "MISSING_FIELD"),
    ("counterparty.first_seen", ..., "MISSING_FIELD"),
    ("account_id", ..., "MISSING_FIELD"),
    ("type", "WITHDRAWAL", "UNKNOWN_TYPE"),
    ("amount", True, "INVALID_FIELD"),
    ("amount", "100", "INVALID_FIELD"),
    ("amount", 0, "INVALID_FIELD"),
    ("seq", True, "INVALID_FIELD"),
    ("seq", 0, "INVALID_FIELD"),
    ("rail", "ATM", "INVALID_FIELD"),
    ("ts", "2026-12-10T22:30:01Z", "INVALID_FIELD"),
    ("received_at", "2026-12-10T22:30:00+06:00", "INVALID_FIELD"),
    ("counterparty.first_seen", "2026-02-30", "INVALID_FIELD"),
    ("account_id", "A-999", "UNKNOWN_ACCOUNT"),
])
async def test_validation_error_allows_corrected_event(client, path, value, code):
    night = Night()
    await start_night(client, night, balances=(1_000,))
    valid = night.transfer(2, 100)
    invalid = copy.deepcopy(valid)
    parent = invalid
    *parts, field = path.split(".")
    for part in parts:
        parent = parent[part]
    if value is ...:
        del parent[field]
    else:
        parent[field] = value

    assert_error(await send(client, invalid), 400, code)
    assert_money(await send(client, valid), "APPROVE", 900)
    await end_night(client, night, 3)


async def test_unknown_session_then_unknown_internal_recipient(client):
    night = Night()
    valid = night.transfer(2, 100, to="A-902")
    assert_error(await send(client, valid), 400, "UNKNOWN_SESSION")
    await start_night(client, night, balances=(1_000, 0))
    assert_error(await send(client, night.transfer(2, 100, to="A-999")), 400, "UNKNOWN_ACCOUNT")
    assert_money(await send(client, valid), "APPROVE", 900)
    assert_money(await send(client, night.bill(3, 100, number=902)), "APPROVE", 0)
    await end_night(client, night, 4)


async def test_extra_fields_and_optional_null_memo_are_accepted(client):
    night = Night()
    await start_night(client, night, balances=(1_000,))
    explicit_null = night.transfer(2, 100, memo=None, unlisted={"anything": [1, False]})
    assert_money(await send(client, explicit_null), "APPROVE", 900)
    assert_money(await send(client, night.transfer(3, 100)), "APPROVE", 800)
    await end_night(client, night, 4)
