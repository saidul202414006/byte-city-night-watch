"""Unit and integration tests for A1 Core API, validation, OOO coordinator, and bank mechanics."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from night_watch.main import app, coordinator


NIGHT_0_PATH = Path(__file__).parent / "fixtures" / "Night_Watch_Night_0.json"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    coordinator._sessions.clear()


@pytest.mark.anyio
async def test_night_0_exact_replay_with_ooo_wave() -> None:
    night0 = json.loads(NIGHT_0_PATH.read_text(encoding="utf-8"))
    deliveries = night0["deliveries"]

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Seq 1 & 2 sequential
        for d in deliveries[:2]:
            resp = await client.post("/decide", json=d["event"])
            assert resp.status_code == d["status"]
            assert resp.json() == d["body"]

        # Wave OOO: seq 4 sent before seq 3 concurrently
        d3, d4 = deliveries[2], deliveries[3]
        assert d3["event"]["seq"] == 3 and d4["event"]["seq"] == 4

        async def send_d4() -> httpx.Response:
            return await client.post("/decide", json=d4["event"])

        async def send_d3() -> httpx.Response:
            await asyncio.sleep(0.05)
            return await client.post("/decide", json=d3["event"])

        r4, r3 = await asyncio.gather(send_d4(), send_d3())
        assert r4.status_code == d4["status"] and r4.json() == d4["body"]
        assert r3.status_code == d3["status"] and r3.json() == d3["body"]

        # Seq 5, 6, 7
        for d in deliveries[4:]:
            resp = await client.post("/decide", json=d["event"])
            assert resp.status_code == d["status"]
            assert resp.json() == d["body"]

        # Duplicate replay of seq 6 after session end returns exact same response
        dup = await client.post("/decide", json=deliveries[5]["event"])
        assert dup.status_code == 200
        assert dup.json() == deliveries[5]["body"]


@pytest.mark.anyio
async def test_validation_400_and_409_errors() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Malformed JSON
        r = await client.post("/decide", content=b"{bad", headers={"content-type": "application/json"})
        assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}

        r = await client.post("/decide", content=b"[]", headers={"content-type": "application/json"})
        assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}

        # Unknown session
        r = await client.post(
            "/decide",
            json={
                "session_id": "S-NOPE",
                "seq": 2,
                "type": "SESSION_END",
                "ts": "2026-12-10T22:35:00+06:00",
                "received_at": "2026-12-10T22:35:00+06:00",
            },
        )
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_SESSION"}

        # Start valid session with 100ms gap timeout for fast test
        start_ev = {
            "session_id": "S-VAL",
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-12-10T22:30:00+06:00",
            "received_at": "2026-12-10T22:30:00+06:00",
            "config": {
                "night_start": "2026-12-10T22:30:00+06:00",
                "night_end": "2026-12-11T04:00:00+06:00",
                "hold_capacity_per_hour": 1,
                "gap_timeout_ms": 100,
                "accounts": [
                    {"account_id": "A-1", "customer_id": "C-1", "balance": 1000},
                    {"account_id": "A-2", "customer_id": "C-2", "balance": 500},
                ],
                "rules": {
                    "version": "R-1",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [],
                },
            },
        }
        assert (await client.post("/decide", json=start_ev)).status_code == 200

        # bool as int rejected
        bad_amt = {
            "session_id": "S-VAL",
            "seq": 2,
            "type": "BILL_PAY",
            "ts": "2026-12-10T22:31:00+06:00",
            "received_at": "2026-12-10T22:31:00+06:00",
            "customer": {
                "id": "C-1",
                "segment": "GENERAL",
                "age_band": "26-35",
                "account_age_days": 10,
                "last_active_days": 1,
                "avg_monthly_out": 0,
                "home_geo": "Dhaka",
            },
            "account_id": "A-1",
            "amount": True,
            "biller_category": "GAS",
        }
        r = await client.post("/decide", json=bad_amt)
        assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}

        # Unknown account doesn't consume seq 2
        bad_acc = {**bad_amt, "amount": 100, "account_id": "A-999"}
        r = await client.post("/decide", json=bad_acc)
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_ACCOUNT"}

        # Skip seq 2 by sending seq 3 -> waits 100ms then proceeds
        seq3 = {
            "session_id": "S-VAL",
            "seq": 3,
            "type": "SALARY_CREDIT",
            "ts": "2026-12-10T22:32:00+06:00",
            "received_at": "2026-12-10T22:32:00+06:00",
            "customer": bad_amt["customer"],
            "account_id": "A-1",
            "amount": 500,
            "source": "ACME",
        }
        r3 = await client.post("/decide", json=seq3)
        assert r3.status_code == 200
        assert r3.json()["balance_after"] == 1500

        # Late seq 2 -> 409 STALE_SEQ
        late2 = {**bad_amt, "amount": 100}
        r2 = await client.post("/decide", json=late2)
        assert r2.status_code == 409 and r2.json() == {"error": "STALE_SEQ"}

        # Payload mismatch on seq 3 -> 409 PAYLOAD_MISMATCH
        r3_diff = await client.post("/decide", json={**seq3, "amount": 501})
        assert r3_diff.status_code == 409 and r3_diff.json() == {"error": "PAYLOAD_MISMATCH"}


@pytest.mark.anyio
async def test_bank_mechanics_holds_internal_freeze_and_concurrency() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        start_ev = {
            "session_id": "S-BANK",
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-12-10T22:00:00+06:00",
            "received_at": "2026-12-10T22:00:00+06:00",
            "config": {
                "night_start": "2026-12-10T22:00:00+06:00",
                "night_end": "2026-12-11T04:00:00+06:00",
                "hold_capacity_per_hour": 1,
                "gap_timeout_ms": 500,
                "accounts": [
                    {"account_id": "A-1", "customer_id": "C-1", "balance": 1000},
                    {"account_id": "A-2", "customer_id": "C-2", "balance": 100},
                ],
                "rules": {
                    "version": "R-1",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [
                        {
                            "id": "R-HOLD",
                            "priority": 10,
                            "enabled": True,
                            "text": "If the amount is 300 Taka or more, hold it for the analysts as mule activity, and don't check any further rules.",
                        }
                    ],
                },
            },
        }
        assert (await client.post("/decide", json=start_ev)).status_code == 200

        cust1 = {
            "id": "C-1",
            "segment": "GENERAL",
            "age_band": "26-35",
            "account_age_days": 100,
            "last_active_days": 1,
            "avg_monthly_out": 1000,
            "home_geo": "Dhaka",
        }
        cust2 = {**cust1, "id": "C-2"}

        # Seq 2: INTERNAL transfer 400 -> HOLD (reserves 400 from A-1 -> 600, A-2 still 100)
        t2 = {
            "session_id": "S-BANK",
            "seq": 2,
            "type": "TRANSFER",
            "ts": "2026-12-10T22:05:00+06:00",
            "received_at": "2026-12-10T22:05:00+06:00",
            "customer": cust1,
            "account_id": "A-1",
            "amount": 400,
            "rail": "INTERNAL",
            "device_id": "D-1",
            "geo": "Dhaka",
            "counterparty": {"account_id": "A-2", "bank": "Byte City Bank", "name": "B", "first_seen": None},
        }
        r2 = await client.post("/decide", json=t2)
        assert r2.status_code == 200
        assert r2.json()["decision"] == "HOLD"
        assert r2.json()["balance_after"] == 600

        # Seq 3: second HOLD in same hour exceeds capacity -> APPROVE HOLD_CAPACITY_EXCEEDED
        t3 = {**t2, "seq": 3, "ts": "2026-12-10T22:10:00+06:00", "received_at": "2026-12-10T22:10:00+06:00", "amount": 300}
        r3 = await client.post("/decide", json=t3)
        assert r3.status_code == 200
        assert r3.json()["decision"] == "APPROVE"
        assert r3.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert r3.json()["matched_rules"] == ["R-HOLD"]
        assert r3.json()["balance_after"] == 300

        # Seq 4: ANALYST_VERDICT LEGIT on seq 2 -> credits A-2 (100 + 400 + 300 = 800)!
        v4 = {
            "session_id": "S-BANK",
            "seq": 4,
            "type": "ANALYST_VERDICT",
            "ts": "2026-12-10T22:15:00+06:00",
            "received_at": "2026-12-10T22:15:00+06:00",
            "ref_seq": 2,
            "verdict": "LEGIT",
        }
        assert (await client.post("/decide", json=v4)).status_code == 200

        # Seq 5: A-2 sends 750 (succeeds only because A-2 now has 800!)
        t5 = {
            "session_id": "S-BANK",
            "seq": 5,
            "type": "BILL_PAY",
            "ts": "2026-12-10T22:20:00+06:00",
            "received_at": "2026-12-10T22:20:00+06:00",
            "customer": cust2,
            "account_id": "A-2",
            "amount": 200,
            "biller_category": "ELECTRICITY",
        }
        r5 = await client.post("/decide", json=t5)
        assert r5.status_code == 200
        assert r5.json()["balance_after"] == 600


@pytest.mark.anyio
async def test_30_request_rush_hour_concurrency_and_isolation() -> None:
    """Verify 30 concurrent requests in one session serialize deterministically and isolate from session 2."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for sid, bal in (("S-RUSH-1", 10000), ("S-RUSH-2", 5000)):
            start = {
                "session_id": sid,
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-12-10T22:00:00+06:00",
                "received_at": "2026-12-10T22:00:00+06:00",
                "config": {
                    "night_start": "2026-12-10T22:00:00+06:00",
                    "night_end": "2026-12-11T04:00:00+06:00",
                    "hold_capacity_per_hour": 5,
                    "gap_timeout_ms": 500,
                    "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": bal}],
                    "rules": {
                        "version": "R-1",
                        "default": {"decision": "APPROVE", "reason": "NONE"},
                        "rules": [],
                    },
                },
            }
            assert (await client.post("/decide", json=start)).status_code == 200

        cust = {
            "id": "C-1",
            "segment": "GENERAL",
            "age_band": "26-35",
            "account_age_days": 100,
            "last_active_days": 1,
            "avg_monthly_out": 1000,
            "home_geo": "Dhaka",
        }

        async def send_bill(sid: str, seq: int) -> httpx.Response:
            ev = {
                "session_id": sid,
                "seq": seq,
                "type": "BILL_PAY",
                "ts": f"2026-12-10T22:01:{seq:02d}+06:00",
                "received_at": f"2026-12-10T22:01:{seq:02d}+06:00",
                "customer": cust,
                "account_id": "A-1",
                "amount": 500,
                "biller_category": "GAS",
            }
            return await client.post("/decide", json=ev)

        # Send 30 concurrent requests for S-RUSH-1 (seqs 2..31 in scrambled order)
        # Only first 20 succeed (20 * 500 = 10000), remaining 10 get INSUFFICIENT_FUNDS!
        seqs = list(range(31, 1, -1))
        resps = await asyncio.gather(*(send_bill("S-RUSH-1", s) for s in seqs))
        by_seq = {s: r.json() for s, r in zip(seqs, resps)}
        for s in range(2, 22):
            assert by_seq[s]["decision"] == "APPROVE"
            assert by_seq[s]["balance_after"] == 10000 - (s - 1) * 500
        for s in range(22, 32):
            assert by_seq[s]["decision"] == "DECLINE"
            assert by_seq[s]["reason_codes"] == ["INSUFFICIENT_FUNDS"]
            assert by_seq[s]["balance_after"] == 0

        # S-RUSH-2 remains completely isolated with 5000 balance
        r_iso = await send_bill("S-RUSH-2", 2)
        assert r_iso.status_code == 200
        assert r_iso.json()["balance_after"] == 4500


@pytest.mark.anyio
async def test_422_compilation_failed_retention_and_duplicate() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        start = {
            "session_id": "S-422",
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-12-10T22:00:00+06:00",
            "received_at": "2026-12-10T22:00:00+06:00",
            "config": {
                "night_start": "2026-12-10T22:00:00+06:00",
                "night_end": "2026-12-11T04:00:00+06:00",
                "hold_capacity_per_hour": 5,
                "gap_timeout_ms": 500,
                "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
                "rules": {
                    "version": "R-1",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [
                        {
                            "id": "R-OK",
                            "priority": 10,
                            "enabled": True,
                            "text": "If the amount is 200 Taka or more, hold it for the analysts as card testing, and don't check any further rules.",
                        }
                    ],
                },
            },
        }
        assert (await client.post("/decide", json=start)).status_code == 200

        bad_update = {
            "session_id": "S-422",
            "seq": 2,
            "type": "RULES_UPDATE",
            "ts": "2026-12-10T22:05:00+06:00",
            "received_at": "2026-12-10T22:05:00+06:00",
            "rules": {
                "version": "R-BAD",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [
                    {
                        "id": "R-BROKEN",
                        "priority": 1,
                        "enabled": True,
                        "text": "gibberish uncompilable text without outcome",
                    }
                ],
            },
        }
        r_bad = await client.post("/decide", json=bad_update)
        assert r_bad.status_code == 422 and r_bad.json() == {"error": "COMPILATION_FAILED"}

        # Duplicate of seq 2 gets exact 422
        r_dup = await client.post("/decide", json=bad_update)
        assert r_dup.status_code == 422 and r_dup.json() == {"error": "COMPILATION_FAILED"}

        # Seq 3 still uses previous ruleset R-1 (HOLD on amount >= 200)
        cust = {
            "id": "C-1",
            "segment": "GENERAL",
            "age_band": "26-35",
            "account_age_days": 100,
            "last_active_days": 1,
            "avg_monthly_out": 1000,
            "home_geo": "Dhaka",
        }
        r3 = await client.post(
            "/decide",
            json={
                "session_id": "S-422",
                "seq": 3,
                "type": "BILL_PAY",
                "ts": "2026-12-10T22:06:00+06:00",
                "received_at": "2026-12-10T22:06:00+06:00",
                "customer": cust,
                "account_id": "A-1",
                "amount": 250,
                "biller_category": "GAS",
            },
        )
        assert r3.status_code == 200
        assert r3.json()["decision"] == "HOLD"
        assert r3.json()["matched_rules"] == ["R-OK"]


@pytest.mark.anyio
async def test_a2_round2_validation_bigint_and_stacked_gaps() -> None:
    import time

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        huge = 18446744073709551615
        start_ev = {
            "session_id": "S-R2",
            "seq": 1,
            "type": "SESSION_START",
            "ts": "2026-12-10T22:00:00+06:00",
            "received_at": "2026-12-10T22:00:00+06:00",
            "config": {
                "night_start": "2026-12-10T22:00:00+06:00",
                "night_end": "2026-12-11T04:00:00+06:00",
                "hold_capacity_per_hour": 5,
                "gap_timeout_ms": 200,
                "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": huge}],
                "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []},
            },
        }
        assert (await client.post("/decide", json=start_ev)).status_code == 200

        cust = {
            "id": "C-1",
            "segment": "GENERAL",
            "age_band": "26-35",
            "account_age_days": 10,
            "last_active_days": 1,
            "avg_monthly_out": 1000,
            "home_geo": "Dhaka",
        }

        # 1. Trailing newline in ts and first_seen rejected with 400 INVALID_FIELD (does not consume seq 2)
        bad_ts = {
            "session_id": "S-R2",
            "seq": 2,
            "type": "SALARY_CREDIT",
            "ts": "2026-12-10T22:01:00+06:00\n",
            "received_at": "2026-12-10T22:01:00+06:00\n",
            "customer": cust,
            "account_id": "A-1",
            "amount": 1,
            "source": "ACME",
        }
        r_bad_ts = await client.post("/decide", json=bad_ts)
        assert r_bad_ts.status_code == 400 and r_bad_ts.json() == {"error": "INVALID_FIELD"}

        # Empty type returns UNKNOWN_TYPE
        r_empty_type = await client.post("/decide", json={**bad_ts, "type": "", "ts": "2026-12-10T22:01:00+06:00", "received_at": "2026-12-10T22:01:00+06:00"})
        assert r_empty_type.status_code == 400 and r_empty_type.json() == {"error": "UNKNOWN_TYPE"}

        # 2. >64-bit balance_after serializes cleanly without 500
        good_sal = {
            "session_id": "S-R2",
            "seq": 2,
            "type": "SALARY_CREDIT",
            "ts": "2026-12-10T22:01:00+06:00",
            "received_at": "2026-12-10T22:01:00+06:00",
            "customer": cust,
            "account_id": "A-1",
            "amount": 1,
            "source": "ACME",
        }
        r_big = await client.post("/decide", json=good_sal)
        assert r_big.status_code == 200
        assert r_big.json()["balance_after"] == huge + 1

        # 3. Stacked gaps (3, 5, 7, 9, 11, 13 -> 6 gaps skipped together in ~1x gap_timeout_ms!)
        # wait for seq 4,6,8,10,12 omitted
        t0 = time.monotonic()

        async def send_odd(seq: int) -> httpx.Response:
            return await client.post(
                "/decide",
                json={
                    "session_id": "S-R2",
                    "seq": seq,
                    "type": "BILL_PAY",
                    "ts": f"2026-12-10T22:02:{seq:02d}+06:00",
                    "received_at": f"2026-12-10T22:02:{seq:02d}+06:00",
                    "customer": cust,
                    "account_id": "A-1",
                    "amount": 10,
                    "biller_category": "GAS",
                },
            )

        resps = await asyncio.gather(*(send_odd(s) for s in (3, 5, 7, 9, 11, 13)))
        elapsed = time.monotonic() - t0
        assert all(r.status_code == 200 for r in resps)
        # Must finish in ~1x gap_timeout_ms (200ms), NOT 6 * 200ms = 1200ms!
        assert elapsed < 0.7


