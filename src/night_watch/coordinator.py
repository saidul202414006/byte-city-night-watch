"""Per-session sequence ordering, gap-timeout buffer, deduplication, and concurrency control.

Owner: A1 (saidul202414006).
Spec: Night_Watch_Problem_Statement.pdf §6, §8.4, §12.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from night_watch.bank import SessionState, execute_session_event, init_session_from_start
from night_watch.validation import (
    ApiError,
    parse_and_validate_raw,
    strip_unlisted_fields,
    validate_session_accounts,
)


def json_structurally_equal(a: Any, b: Any) -> bool:
    """Strict structural JSON equality (distinguishes bool from int)."""
    if type(a) is not type(b):
        return False
    if type(a) is dict:
        if len(a) != len(b):
            return False
        for k, va in a.items():
            if k not in b or not json_structurally_equal(va, b[k]):
                return False
        return True
    if type(a) is list:
        if len(a) != len(b):
            return False
        return all(json_structurally_equal(x, y) for x, y in zip(a, b))
    return a == b


@dataclass
class PendingEntry:
    raw_payload: dict[str, Any]
    clean_payload: dict[str, Any]
    ts_dt: datetime
    future: asyncio.Future[tuple[int, dict[str, Any]]]


@dataclass
class SessionSlot:
    state: SessionState
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_expected_seq: int = 2
    responses: dict[int, tuple[dict[str, Any], int, dict[str, Any]]] = field(default_factory=dict)
    pending: dict[int, PendingEntry] = field(default_factory=dict)
    skipped_seqs: set[int] = field(default_factory=set)
    # Each arrival exposes every still-missing lower slot. Recording its upper
    # bound avoids allocating one entry per absent seq for sparse deliveries.
    gap_observations: dict[int, float] = field(default_factory=dict)
    gap_timer_task: asyncio.Task[None] | None = None
    gap_timer_seq: int | None = None


class NightWatchCoordinator:
    """Thread/async-safe multi-session coordinator."""

    def __init__(self) -> None:
        self._sessions: dict[str, SessionSlot] = {}
        self._registry_lock = asyncio.Lock()

    async def handle_raw_request(self, raw_body: bytes) -> tuple[int, dict[str, Any]]:
        """Validate, order, deduplicate, and execute one POST /decide request."""
        payload, ts_dt = parse_and_validate_raw(raw_body)
        session_id: str = payload["session_id"]
        seq: int = payload["seq"]
        ev_type: str = payload["type"]

        # Handle SESSION_START (seq == 1)
        clean_payload = strip_unlisted_fields(payload)
        if ev_type == "SESSION_START":
            async with self._registry_lock:
                existing = self._sessions.get(session_id)
                if existing is None:
                    state, status, body = init_session_from_start(clean_payload, ts_dt)
                    slot = SessionSlot(state=state, next_expected_seq=2)
                    slot.responses[1] = (payload, status, body)
                    self._sessions[session_id] = slot
                    return status, body

            # Duplicate or mismatch on already-started session
            async with existing.lock:
                stored_payload, status, body = existing.responses[1]
                if json_structurally_equal(payload, stored_payload):
                    return status, body
                raise ApiError(409, "PAYLOAD_MISMATCH")

        # Non-SESSION_START event: session must already exist
        async with self._registry_lock:
            slot = self._sessions.get(session_id)
        if slot is None:
            raise ApiError(400, "UNKNOWN_SESSION")

        # Validate account existence before mutating any seq/buffer state
        validate_session_accounts(
            payload,
            set(slot.state.accounts),
            {key: account.customer_id for key, account in slot.state.accounts.items()},
        )

        loop = asyncio.get_running_loop()
        wait_future: asyncio.Future[tuple[int, dict[str, Any]]] | None = None

        async with slot.lock:
            # 1. Already processed -> idempotent replay or payload mismatch
            if seq in slot.responses:
                stored_payload, status, body = slot.responses[seq]
                if json_structurally_equal(payload, stored_payload):
                    return status, body
                raise ApiError(409, "PAYLOAD_MISMATCH")

            # 2. Stale seq (skipped after gap timeout or < next_expected_seq)
            if seq in slot.skipped_seqs or seq < slot.next_expected_seq:
                raise ApiError(409, "STALE_SEQ")

            # 3. Duplicate of an event currently waiting in the OOO buffer
            if seq in slot.pending:
                entry = slot.pending[seq]
                if json_structurally_equal(payload, entry.raw_payload):
                    wait_future = entry.future
                else:
                    raise ApiError(409, "PAYLOAD_MISMATCH")
            else:
                # 4. New event with seq >= next_expected_seq
                now = loop.time()
                if seq > slot.next_expected_seq:
                    slot.gap_observations.setdefault(seq, now)
                fut: asyncio.Future[tuple[int, dict[str, Any]]] = loop.create_future()
                slot.pending[seq] = PendingEntry(
                    raw_payload=payload,
                    clean_payload=clean_payload,
                    ts_dt=ts_dt,
                    future=fut,
                )
                wait_future = fut
                self._drain_ready_locked(slot)
                self._ensure_gap_timer_locked(slot, loop)

        assert wait_future is not None
        return await asyncio.shield(wait_future)

    def _drain_ready_locked(self, slot: SessionSlot) -> None:
        """Execute all contiguous pending events starting at slot.next_expected_seq."""
        while slot.next_expected_seq in slot.pending:
            cur_seq = slot.next_expected_seq
            entry = slot.pending.pop(cur_seq)
            try:
                status, body = execute_session_event(slot.state, entry.clean_payload, entry.ts_dt)
            except Exception as exc:
                if not entry.future.done():
                    entry.future.set_exception(exc)
                raise
            slot.responses[cur_seq] = (entry.raw_payload, status, body)
            slot.next_expected_seq += 1
            if not entry.future.done():
                entry.future.set_result((status, body))

    def _ensure_gap_timer_locked(
        self,
        slot: SessionSlot,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        """Ensure a gap timer is active iff there are higher seqs waiting behind a missing seq."""
        if not slot.pending:
            slot.gap_observations.clear()
            if slot.gap_timer_task is not None:
                slot.gap_timer_task.cancel()
                slot.gap_timer_task = None
                slot.gap_timer_seq = None
            return

        head_missing = slot.next_expected_seq
        if slot.gap_timer_task is not None and slot.gap_timer_seq == head_missing:
            return

        if slot.gap_timer_task is not None:
            slot.gap_timer_task.cancel()

        slot.gap_timer_seq = head_missing
        timeout_sec = slot.state.gap_timeout_ms / 1000.0
        now = loop.time()
        slot.gap_observations = {
            upper: seen for upper, seen in slot.gap_observations.items()
            if upper > head_missing
        }
        first_seen = min(slot.gap_observations.values(), default=now)
        remaining = max(0.0, (first_seen + timeout_sec) - now)
        slot.gap_timer_task = loop.create_task(
            self._gap_timeout_worker(slot, head_missing, remaining)
        )

    async def _gap_timeout_worker(
        self,
        slot: SessionSlot,
        target_seq: int,
        timeout_sec: float,
    ) -> None:
        try:
            if timeout_sec > 0:
                await asyncio.sleep(timeout_sec)
        except asyncio.CancelledError:
            return

        loop = asyncio.get_running_loop()
        timeout_total = slot.state.gap_timeout_ms / 1000.0
        async with slot.lock:
            if slot.gap_timer_seq == target_seq:
                slot.gap_timer_task = None
                slot.gap_timer_seq = None

            now = loop.time()
            # Advance across any head gap whose own 1500ms wait has elapsed, draining contiguous pending events
            while slot.pending and slot.next_expected_seq not in slot.pending:
                gap_seq = slot.next_expected_seq
                seen_at = min(
                    (seen for upper, seen in slot.gap_observations.items() if upper > gap_seq),
                    default=now,
                )
                if (seen_at + timeout_total) > now:
                    break
                # All slots up to this observed upper bound share an expired
                # deadline. Jump over the missing range without enumerating it;
                # seq < next_expected_seq already identifies stale arrivals.
                expired_upper = max(
                    upper for upper, seen in slot.gap_observations.items()
                    if upper > gap_seq and seen + timeout_total <= now
                )
                slot.next_expected_seq = min(min(slot.pending), expired_upper)
                self._drain_ready_locked(slot)

            self._ensure_gap_timer_locked(slot, loop)
