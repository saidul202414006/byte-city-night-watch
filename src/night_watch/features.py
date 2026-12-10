"""Built-in facts and rolling-window feature computation.

Owner: A3 (Arif-Sadik).
Interface contract: docs/contract.md §6.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Sequence

from night_watch.models import StoredEvent


def compute_facts(
    *,
    current_event: dict[str, Any],
    history: Sequence[StoredEvent],
    required_facts: set[str],
    account_balance: int | None,
    confirmed_fraud_payees: set[str],
    last_beneficiary_add_ts: dict[tuple[str, str], datetime],
) -> dict[str, Any]:
    """Compute every built-in fact and f.* feature in `required_facts` for `current_event`.

    Stub pending A3 implementation (Issue #3).
    """
    raise NotImplementedError("Feature engine not yet implemented (assigned to A3)")
