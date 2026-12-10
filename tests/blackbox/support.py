import asyncio
from datetime import datetime, timedelta
from uuid import uuid4

REQUEST_TIMEOUT = 8.0
NIGHT_START = datetime.fromisoformat("2026-12-10T22:30:00+06:00")
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def session_id():
    return f"S-a2-{uuid4().hex}"


def rule(rule_id, condition, outcome="approve it with no fraud reason", *,
         priority=10, enabled=True, stop=True):
    continuation = "don't check any further rules" if stop else "keep checking the rest"
    return {
        "id": rule_id,
        "priority": priority,
        "enabled": enabled,
        "text": f"If {condition}, then {outcome}, and {continuation}.",
    }


def ruleset(*rules, version="R-1", decision="APPROVE", reason="NONE"):
    return {
        "version": version,
        "default": {"decision": decision, "reason": reason},
        "rules": list(rules),
    }


def taka_saved(decisions, fraudulent):
    """Apply Problem Statement §11.1 to annotated money-out decisions."""
    return sum(
        amount if seq in fraudulent else -1.5 * amount
        for seq, amount, decision in decisions
        if decision in {"HOLD", "DECLINE"}
    )


def customer(number):
    return {
        "id": f"C-{number}",
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 730,
        "last_active_days": 1,
        "avg_monthly_out": 30_000,
        "home_geo": "Rajshahi",
    }


def payee(account_id="X-700", first_seen=None):
    return {
        "account_id": account_id,
        "bank": "Byte City Bank" if account_id.startswith("A-") else "Eastern Bank",
        "name": "Practice payee",
        "first_seen": first_seen,
    }


class Night:
    def __init__(self, *, start=NIGHT_START):
        self.id = session_id()
        self.start = start

    def event(self, seq, kind, *, seconds=None, **fields):
        elapsed = seq - 1 if seconds is None else seconds
        ts = (self.start + timedelta(seconds=elapsed)).isoformat()
        return {
            "session_id": self.id,
            "seq": seq,
            "type": kind,
            "ts": ts,
            "received_at": ts,
            **fields,
        }

    def opening(self, rules=None, *, balances=(100_000, 100_000), capacity=5):
        return self.event(1, "SESSION_START", config={
            "night_start": self.start.isoformat(),
            "night_end": (self.start + timedelta(hours=6)).isoformat(),
            "hold_capacity_per_hour": capacity,
            "gap_timeout_ms": 1500,
            "accounts": [
                {"account_id": f"A-{number}", "customer_id": f"C-{number}", "balance": balance}
                for number, balance in enumerate(balances, start=901)
            ],
            "rules": ruleset() if rules is None else rules,
        })

    def profile(self, seq, kind, *, number=901, **fields):
        return self.event(seq, kind, customer=customer(number), **fields)

    def money(self, seq, kind, amount, *, number=901, **fields):
        return self.profile(seq, kind, number=number, account_id=f"A-{number}",
                            amount=amount, **fields)

    def transfer(self, seq, amount, *, to="X-700", first_seen=None, **fields):
        details = {
            "rail": "INTERNAL" if to.startswith("A-") else "NPSB",
            "device_id": "D-shared",
            "geo": "Rajshahi",
            "counterparty": payee(to, first_seen),
        }
        return self.money(seq, "TRANSFER", amount, **(details | fields))

    def bill(self, seq, amount, **fields):
        return self.money(seq, "BILL_PAY", amount, biller_category="ELECTRICITY", **fields)

    def card(self, seq, amount, *, card_id="CARD-1", **fields):
        merchant = {"id": "M-1", "category": "GROCERY", "country": "BD"}
        return self.money(seq, "CARD_TXN", amount, card_id=card_id,
                          merchant=merchant, entry_mode="ONLINE", **fields)

    def cash(self, seq, amount, *, agent_id="AG-1", **fields):
        return self.money(seq, "MFS_CASHOUT", amount, agent_id=agent_id,
                          geo="Rajshahi", **fields)

    def login(self, seq, *, success=False, device_id="D-shared", **fields):
        return self.profile(seq, "LOGIN", device_id=device_id,
                            geo="Rajshahi", success=success, **fields)


async def send(client, event):
    async with asyncio.timeout(REQUEST_TIMEOUT):
        return await client.post("decide", json=event)


def response_json(response, status):
    assert response.status_code == status, (
        f"Expected HTTP {status}, got {response.status_code}: {response.text}"
    )
    return response.json()


def assert_ack(response):
    body = response_json(response, 200)
    assert {key: body[key] for key in ACK} == ACK
    assert body.get("balance_after") is None
    assert body.get("facts", {}) == {}


def assert_error(response, status, code):
    assert response_json(response, status) == {"error": code}


def assert_money(response, decision, balance, *, reasons=("NONE",), matches=(),
                 actions=(), facts=None, allow_unknown_facts=False):
    body = response_json(response, 200)
    assert body["decision"] == decision
    assert body["reason_codes"] == list(reasons)
    assert body["matched_rules"] == list(matches)
    assert body["actions"] == list(actions)
    assert type(body["balance_after"]) is int
    assert body["balance_after"] == balance
    assert isinstance(body["explanation"], str) and body["explanation"].strip()
    expected_facts = {} if facts is None else facts
    actual_facts = body["facts"] if expected_facts else body.get("facts", {})
    if allow_unknown_facts:
        for key in actual_facts.keys() - expected_facts.keys():
            assert not key.startswith("event.")
            assert actual_facts[key] is None
        actual_facts = {key: value for key, value in actual_facts.items() if key in expected_facts}
    assert actual_facts == expected_facts
    assert {key: type(value) for key, value in actual_facts.items()} == {
        key: type(value) for key, value in expected_facts.items()
    }
    return body


async def start_night(client, night, rules=None, **config):
    assert_ack(await send(client, night.opening(rules, **config)))


async def end_night(client, night, seq, **fields):
    assert_ack(await send(client, night.event(seq, "SESSION_END", **fields)))
