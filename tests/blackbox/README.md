# Night Watch black-box acceptance tests

Install the repo's development dependencies with `python -m pip install -e ".[dev]"`.

```powershell
pytest -v tests/blackbox
$env:NIGHT_WATCH_BASE_URL = "http://127.0.0.1:8000"
pytest -v tests/blackbox
Remove-Item Env:NIGHT_WATCH_BASE_URL
```

The first run sends requests in process to `night_watch.main:app`. Set
`NIGHT_WATCH_BASE_URL` to exercise a running HTTP or HTTPS service. Each test
creates its own synthetic session ID. A successful scenario ends its session.

| Area | Coverage |
| --- | --- |
| Night 0 | Published delivery statuses and scored fields, explicit wave order, and fixture Taka reference |
| Facts and features | Eight built-ins and all 49 expanded feature keywords from Rule Language §2, window edges, history before a rules update, nulls, and facts from enabled rules after a stopping match |
| Rule engine | Spoken operators, strict types, large integers, Unicode NFC, grouping, priority and ID order, stopping, defaults, and compilation failures |
| Delivery | 30 concurrent requests, staggered out-of-order delivery, the 1500 ms gap, stale delivery, buffered and processed duplicates, and payload mismatch |
| Ledger and consequences | Money in and out, immediate and deferred internal credit, hold release and capture, Dhaka hourly capacity, payee confirmation, freezes, and Taka saved on conditional follow-up paths |
| Validation and isolation | Six HTTP 400 errors with corrected delivery, and simultaneous nights sharing customer and account identifiers |

Night 0 replaces only the session ID and uses the fixture's explicit seq 4,
seq 3 send order. Explanation text is required for money events and unscored
under Problem Statement §8.2. The suite checks that an explanation is present
and compares all graded fields against the fixture.

The gap test measures elapsed client time with a tolerance for scheduling and
transport. It also checks a missing event delivered before the gap expires and
one that arrives more than four seconds after the slot is skipped. Contract
v1.1 §§2.3–4 supplies the team's policies for validation before sequence
coordination, extra fields in duplicate identity, consecutive gaps, and
conflicting rule outcomes.
