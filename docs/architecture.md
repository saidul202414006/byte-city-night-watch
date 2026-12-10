# Architecture — Night Watch Engine

> Contract Revision: `v1.1` | Status: **APPROVED BASELINE** (`DEC-02`, `DEC-03`)

## 1. High-Level Design

A single-process **FastAPI + Uvicorn** async HTTP service. Each `session_id` is completely isolated in memory with its own `SessionState` and `asyncio` coordination primitives. Because events within a session must execute in strict `seq = 1..N` chronological order, per-session serialization guarantees deterministic balances, holds, freezes, and rolling-window feature histories even under 30-request concurrent rush-hour bursts.

```text
POST /decide (JSON body)
  │
  ├─► [1. validation.py] Parse raw JSON (400 MALFORMED_JSON) & validate schema/types/account (400 *)
  │      (400 errors do NOT touch session state or consume seq)
  │
  ├─► [2. coordinator.py] Per-session seq coordinator
  │      ├─ Duplicate seq + same payload -> return cached response immediately (even 422!)
  │      ├─ Duplicate seq + diff payload -> 409 PAYLOAD_MISMATCH
  │      ├─ seq < next_expected_seq (already skipped) -> 409 STALE_SEQ
  │      └─ seq > next_expected_seq -> await Condition/Event up to gap_timeout_ms (1500 ms)
  │             (skip unarrived gaps when timeout expires, marking them stale)
  │
  └─► [3. Session Execution (under per-session lock, in exact seq order)]
         ├─ SESSION_START  -> compile config.rules -> store session & rules (or 422 w/ empty rules)
         ├─ RULES_UPDATE   -> compile rules -> swap ruleset (or 422 keeping prior rules)
         ├─ ANALYST_VERDICT-> resolve open HOLD (FRAUD/LEGIT) + mark confirmed_fraud payee
         ├─ Non-money event-> record in history, return ACK
         └─ Money event    -> [4. bank.py] 7-step decision pipeline:
                                1. Money in (SALARY_CREDIT / REMITTANCE_IN) -> credit, APPROVE
                                2. Frozen check -> DECLINE ACCOUNT_FROZEN
                                3. Funds check  -> DECLINE INSUFFICIENT_FUNDS
                                4. [5. features.py] compute required built-in facts + f.* features
                                   [6. evaluator.py] run compiled rules (priority asc, id asc)
                                5. Hold capacity check (Dhaka clock hour of event ts)
                                6. Freeze action check
                                7. Apply debit/hold/credit, record history, cache response
```

## 2. Module Boundaries & File Ownership

Single-writer ownership avoids merge conflicts across the three independent agents:

| Path / Module | Owner | Responsibility |
|---|---|---|
| `AGENTS.md`, `README.md`, `pyproject.toml`, `.env.example`, `.gitignore` | **A1** (`saidul202414006`) | Repo config, dependencies, root rules |
| `docs/contract.md`, `docs/architecture.md`, `docs/decisions.md`, `coordination/*` | **A1** (`saidul202414006`) | Canonical spec, ADRs, issue coordination, integration |
| `src/night_watch/models.py` | **A1** (`saidul202414006`) | Shared dataclasses/AST types (`CompiledRule`, `Condition`, `StoredEvent`, `AccountState`) |
| `src/night_watch/main.py` | **A1** (`saidul202414006`) | FastAPI endpoints (`GET /health`, `POST /decide`) & raw body handling |
| `src/night_watch/validation.py` | **A1** (`saidul202414006`) | Exact 400 validation & error precedence |
| `src/night_watch/coordinator.py` | **A1** (`saidul202414006`) | Multi-session registry, out-of-order reorder buffer, `gap_timeout_ms`, dedup, 409 handling |
| `src/night_watch/compiler.py` | **A1** (`saidul202414006`) | Deterministic English-to-AST rule compiler (`Rule Language §1.7` & `§2`) |
| `src/night_watch/evaluator.py` | **A1** (`saidul202414006`) | Strict-type rule AST evaluator, `facts` collection, `explanation` builder |
| `src/night_watch/bank.py` | **A1** (`saidul202414006`) | 7-step money pipeline, ledger, holds, Dhaka hourly capacity, verdicts, freezes |
| `src/night_watch/features.py` | **A3** (`Arif-Sadik`) | All 8 built-in facts + all 49 `f.*` rolling-window history features |
| `tests/test_features_unit.py` | **A3** (`Arif-Sadik`) | Unit tests for `features.py` covering every fact/feature & boundary |
| `deploy/**` | **A3** (`Arif-Sadik`) | Poridhi / fallback deployment manifests, runbook, start scripts, release record |
| `tests/blackbox/**`, `tests/fixtures/**` | **A2** (`nkswapnil087`) | Independent spec audit, Night 0 verification, hidden-like suites for all 9 dimensions, live smoke |

## 3. Run & Test Commands

```bash
# Run server locally (single worker mandatory for in-memory session state!)
uvicorn night_watch.main:app --host 0.0.0.0 --port 8000 --workers 1

# Run full test suite
pytest -v
```

> **CRITICAL DEPLOYMENT CONSTRAINT:** Because session state is held in memory (`DEC-02`), the server MUST always run with `--workers 1` (single process, async event loop). Never spawn multiple Uvicorn/Gunicorn worker processes!
