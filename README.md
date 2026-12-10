# BYTE CITY — Night Watch Real-Time Rule Engine

Online Preliminary (Mission 01) submission for **BYTE CITY AI Hackathon — RUET CSE Fest 2K27**.

## Overview

`Night Watch` is a deterministic, synchronous HTTP fraud rule engine exposing:
- `GET /health` -> `{"status":"ok"}` (HTTP 200)
- `POST /decide` -> Per-session ordered event processing, spoken-English rule compilation (`Rule Language §1.7` & `§2`), rolling-window feature computation, bank ledger/hold/freeze mechanics, and exact JSON decision responses.

## Tech Stack

- **Language / Runtime:** Python 3.11+ (built and tested on Python 3.14.2)
- **Web Framework:** FastAPI + Uvicorn (single async process with per-session `seq` ordering and lock isolation)
- **Serialization:** `orjson` + standard library (`datetime`, `zoneinfo`, `unicodedata`)
- **Testing:** `pytest` + `httpx`
- **Database:** None required (sessions are isolated and ephemeral; in-memory state keeps `/decide` latency <5 ms under 30-request bursts).

## Local Setup & Run

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"

uvicorn night_watch.main:app --host 0.0.0.0 --port 8000
```

## Running Tests

```bash
pytest -v
```

## Canonical Docs

- [Canonical Contract](docs/contract.md)
- [Architecture](docs/architecture.md)
- [Decisions & Risks](docs/decisions.md)
- [Original Problem Materials](docs/problem/)

## AI Coding Tools & Credits Disclosure

- **AI Coding Assistants Used:**
  - Agent 1: Google Antigravity (`saidul202414006`) — architecture, contract, core rule compiler & integration
  - Agent 2: OpenAI Codex (`nkswapnil087`) — independent spec audit, black-box test harness & verification
  - Agent 3: OpenCode (`Arif-Sadik`) — rolling-window feature engine & deployment operations
- **Open-Source Libraries:** FastAPI, Uvicorn, Starlette, Pydantic, Orjson, Pytest, HTTPX.
- **Runtime AI APIs:** None (pure deterministic rule compiler).
