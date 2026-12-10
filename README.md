# BYTE CITY — Night Watch Real-Time Fraud Rule Engine

Online Preliminary (Mission 01) submission for **BYTE CITY AI Hackathon — RUET CSE Fest 2K27**.

- **Public HTTPS Endpoint:** `https://165-99-219-11.sslip.io` (`/health`, `/decide`, `/docs`)
- **Repository:** `https://github.com/saidul202414006/byte-city-night-watch`

## Overview

`Night Watch` is a deterministic, synchronous HTTP fraud rule engine for Byte City Bank exposing the required competition endpoints:
- `GET /health` → `{"status":"ok"}` (HTTP `200`, readiness probe supporting `<90s` cold start)
- `POST /decide` → Strict request validation (`400`), per-session sequence ordering (`gap_timeout_ms` = 1500 ms sparse out-of-order buffer, `409 STALE_SEQ`, `409 PAYLOAD_MISMATCH`, idempotent replay), deterministic spoken-English rule compilation (`Rule Language §1.7` & `§2` Keyword Table, `422 COMPILATION_FAILED`), 8 built-in facts + 49 rolling-window features, 7-step bank ledger/hold/freeze mechanics, and synchronous JSON decision responses (`<8s` timeout with sub-millisecond in-process execution).
- `GET /` & `GET /docs` → Root service status JSON and interactive FastAPI Swagger UI for local/manual inspection.

## Tech Stack

- **Language / Runtime:** Python 3.11+ (verified locally on Python 3.14.2 and on production Ubuntu 24.04 with Python 3.12.3)
- **Web Framework:** FastAPI + Uvicorn (**single async worker `--workers 1`** with per-session `asyncio` locks and sparse reorder buffers)
- **JSON & Unicode:** Python stdlib `json` (`SafeJSONResponse` preserving arbitrary-precision integers `>64-bit` and strict non-finite float rejection) + `datetime` / `unicodedata` NFC normalization
- **Test Suite:** `pytest` + `httpx` (187 unit, compiler, feature, adversarial regression, and 9-dimension black-box acceptance tests)
- **Database:** None required (nights/sessions are isolated and ephemeral; in-memory per-session state avoids external network latency under 30-request rush-hour bursts).

## Local Setup & Run

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate
pip install -e ".[dev]"

# IMPORTANT: Always run with --workers 1 so in-memory session state stays in one process
uvicorn night_watch.main:app --host 0.0.0.0 --port 8000 --workers 1
```

### Container Build & Run

```bash
docker build -f deploy/Dockerfile -t night-watch .
docker run --rm -p 8000:8000 -e PORT=8000 night-watch
```

## Running Tests & Smoke Checks

```bash
# Full unit + adversarial regression + 9-dimension black-box suite (in-process ASGI, 187 tests)
PYTHONPATH=src pytest -v -W ignore

# Black-box acceptance suite against a live local or deployed HTTP/HTTPS URL (84 tests)
NIGHT_WATCH_BASE_URL=http://127.0.0.1:8000 pytest tests/blackbox -v

# Read-only health check (safe for production)
python deploy/smoke_check.py https://165-99-219-11.sslip.io --timeout 10
```

## Repository Map

- `src/night_watch/` — `main.py` (FastAPI routes & `SafeJSONResponse`), `validation.py` (strict 400 validation, arbitrary-precision ints, owner checks & schema filtering), `coordinator.py` (sparse OOO buffer, gap timer, shielded dedup, 409), `compiler.py` (deterministic English-to-AST compiler), `evaluator.py` (strict-type AST evaluator & explanation builder), `features.py` (8 built-in facts + 49 rolling-window features), `bank.py` (7-step money pipeline, holds, hourly capacity, verdicts, freezes), `models.py` (canonical types).
- `tests/` — `tests/blackbox/` (independent 84-case acceptance suite across all 9 scoring dimensions + Night 0 replay), `tests/test_features_unit.py` (63 feature unit tests), `tests/test_a1_compiler.py` & `tests/test_a1_core.py` (compiler & core unit tests), `tests/test_audit_regressions.py` (independent adversarial regression tests), `tests/test_bootstrap_smoke.py` (`/` & `/health` smoke checks).
- `deploy/` — `Dockerfile`, `Procfile`, `start.sh`, `render.yaml`, `fly.toml`, `Caddyfile`, `smoke_check.py`, `RELEASE_MANIFEST.md`.
- `docs/` — [Contract v1.1](docs/contract.md), [Architecture](docs/architecture.md), [Decisions & Risks](docs/decisions.md), [Original Problem Set](docs/problem/).

## Known Operational Constraints & Limitations

1. **Single-Worker Requirement (`--workers 1`):** Session state (`session_id`) lives in process memory (`DEC-02`). Multi-worker or multi-replica deployments without sticky session routing would split session state; always deploy a single Uvicorn worker instance.
2. **Deterministic Grammar Scope (`DEC-03`):** Spoken-English rules are compiled deterministically against the published conventions in `Night_Watch_Rule_Language.pdf §1.7` and the 57 computed keywords + 36 `event.*` fields in `§2`, with zero external LLM API dependency at runtime.
3. **Provisional Multi-Match Tie Policy (`AMBIG-01`):** When multiple non-stop rules match a single event, decision severity aggregates as `DECLINE > HOLD > APPROVE` and unique non-`NONE` reason codes are preserved in evaluation order (`docs/contract.md §4`).

## AI Coding Tools & Open-Source Credits Disclosure

- **AI Coding Assistants Used During the Build Window:**
  - **Agent 1 (`saidul202414006`):** Google Antigravity — architecture, canonical contract, validation, OOO coordinator, bank mechanics, deterministic rule compiler/evaluator, and integration.
  - **Agent 2 (`nkswapnil087`):** OpenAI Codex — independent PDF specification audit and 9-dimension black-box test suite (`tests/blackbox/`).
  - **Agent 3 (`Arif-Sadik`):** OpenCode — built-in facts & 49 rolling-window feature engine (`src/night_watch/features.py`) and single-worker deployment packaging (`deploy/`).
- **Runtime AI Models / External APIs:** None.
- **Open-Source Packages Used:** FastAPI (MIT), Starlette (BSD-3-Clause), Uvicorn (BSD-3-Clause), Orjson (Apache-2.0 / MIT), Pytest (MIT), HTTPX (BSD-3-Clause).
