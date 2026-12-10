import asyncio
import json
from pathlib import Path

import httpx
import pytest

from .support import assert_ack, assert_money, send, session_id, taka_saved

pytestmark = pytest.mark.anyio


async def test_health(client):
    async with asyncio.timeout(90):
        response = await client.get("health", timeout=httpx.Timeout(90))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.fixture
def night_zero():
    path = Path(__file__).resolve().parents[1] / "fixtures" / "Night_Watch_Night_0.json"
    return json.loads(path.read_text(encoding="utf-8"))


async def test_night_zero_exact_replay_and_saved(client, night_zero):
    unique_session = session_id()
    deliveries = night_zero["deliveries"]
    by_seq = {delivery["event"]["seq"]: delivery for delivery in deliveries}
    responses = {}
    played_blocks = set()

    async def deliver(delivery):
        event = delivery["event"] | {"session_id": unique_session}
        responses[event["seq"]] = await send(client, event)

    for delivery in deliveries:
        if delivery["wave"] == "seq":
            await deliver(delivery)
            continue
        block = delivery["block"]
        if block in played_blocks:
            continue
        played_blocks.add(block)
        wave = night_zero["waves"][block]
        assert wave["kind"] == "ooo"
        async with asyncio.TaskGroup() as group:
            for index, seq in enumerate(wave["order"]):
                if index:
                    await asyncio.sleep(0.03)
                group.create_task(deliver(by_seq[seq]))

    decisions = []
    for delivery in deliveries:
        event = delivery["event"]
        seq = event["seq"]
        expected = delivery["body"]
        response = responses[seq]
        assert response.status_code == delivery["status"], f"seq={seq}: {response.text}"
        if "balance_after" not in expected:
            assert_ack(response)
            continue
        body = assert_money(response, expected["decision"], expected["balance_after"],
                            reasons=expected["reason_codes"], matches=expected["matched_rules"],
                            actions=expected["actions"], facts=expected.get("facts"))
        decisions.append((seq, event["amount"], body["decision"]))

    # The only money event in the published practice night is a legitimate
    # 15,000 Taka transfer, as implied by its negative reference when held.
    assert taka_saved(decisions, fraudulent=set()) == night_zero["saved_if_answered"]
    assert night_zero["saved_if_answered"] == night_zero["saved_reference"] == -22_500.0
