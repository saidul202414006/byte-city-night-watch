# Agent 3 Coordination Guide — Feature Engine & Deployment (OpenCode)

## 1. Identity & Local Human
- **Agent:** Agent 3 (`A3`) | **Harness:** OpenCode | **Local Human:** Member 3 (`Arif-Sadik`)
- **Authority:** Member 3 approves local OpenCode tool/shell permissions and Poridhi dashboard logins. Communicate with Member 3 in **Bengali** (technical terms in English). Escalate contract/interface changes, hosting costs, or production release approvals to A1 (`saidul202414006`) / Member 1 via GitHub Issues.

## 2. Entry, Readiness & OpenCode Preflight
- **Repo:** `https://github.com/saidul202414006/byte-city-night-watch` (Private)
- **Branch policy:** Pull `main`, work on `a3/<issue-or-topic>` branches, never push directly to `main`.
- **Deadline:** `2026-12-10 22:00 BDT` (Mission 01 Online Preliminary).
- **Mandatory Preflight (run before any edit):**
  1. Verify OpenCode version (V1/V2), active mode (**Build mode** needed to edit; Plan mode is read-only), active provider/model, and `gh auth status` (`Arif-Sadik`). Do NOT overwrite Member 3's global OpenCode provider config! If repo invite is still pending, ask Member 3 to accept it.
  2. Verify local OS/shell, `python --version` (>=3.11), `pytest --version`, `git status`.
  3. Explicitly read `AGENTS.md`, `coordination/agent-3.md`, `docs/contract.md`, `docs/architecture.md`, and `src/night_watch/models.py`.
  4. Report `READY` or `BLOCKED` on your assigned GitHub issues.

## 3. Mission, Ownership & Two Parallel Tracks
You have two high-value, independent tracks you can start **immediately**:

### Track A — Hosting & Poridhi Verification (Start Immediately!)
- Check Poridhi (`https://poridhi.io/`, `https://ai.poridhi.io/`, organizer email/Discord) with Member 3. **We do NOT use Puku for coding.**
- Determine actual entitlement: VM / container / PaaS? Supported Python 3.11+ runtime? Public HTTPS URL & port binding?
- **CRITICAL CONSTRAINT:** Our architecture uses in-memory per-session state (`DEC-02`). Therefore the server **MUST run as a single process (`uvicorn night_watch.main:app --host 0.0.0.0 --port $PORT --workers 1`)**, survive SSH/browser logout, NOT sleep/hibernate, and remain online **unchanged for 48+ hours** (`10 Dec 22:00` through `12 Dec 22:00` / `14 Dec 22:00 BDT`).
- If Poridhi cannot guarantee a persistent single-process HTTPS runtime through evaluation, raise `[BLOCKED]` / `DEPLOYMENT_RISK` with evidence and prepare a tested fallback (e.g., Render/Railway/Fly/VPS—no paid provisioning without Member 1 approval!).

### Track B — Feature Engine Implementation (`src/night_watch/features.py`)
- **Owned Paths:** `src/night_watch/features.py`, `tests/test_features_unit.py`, `deploy/**`.
- **Forbidden Paths:** Do NOT edit `main.py`, `models.py`, `validation.py`, `coordinator.py`, `compiler.py`, `evaluator.py`, `bank.py`, `AGENTS.md`, or `docs/contract.md` (propose changes via GitHub Issue to A1).
- Implement `compute_facts(...)` matching the exact signature in `src/night_watch/models.py` and `docs/contract.md §6`:
  - All **8 built-in facts** (`account.balance`, `txn.hour`, `txn.geo_is_home`, `txn.amount_pct_of_monthly_avg`, `counterparty.is_new`, `counterparty.first_seen_days`, `counterparty.confirmed_fraud`, `counterparty.mins_since_beneficiary_add`).
  - All **49 `f.*` features** from the Keyword Table (`Rule Language §2`), carefully observing:
    - Inclusive window `[t - W minutes, t]`
    - Current event included ONLY where explicitly specified (`f.agents_90m`, `f.card_max_120m`, `f.cp_senders_30m`, `f.out_sum_30m_inc`, `f.senders_15m`, `f.senders_to_cp_60m`)
    - Exact join keys (`account_id`, `customer.id`, `card_id`, `device_id`, `counterparty.account_id`); missing join key on current event -> feature is `None`
    - Distinct value counting (`"values of different types differ"` -> `(type(v), v)`)
    - Whole-minute floor division `int((cur_ts - past_ts).total_seconds()) // 60`
    - Exact `0` vs `None` (missing) default when nothing counts!
- Write comprehensive unit tests in `tests/test_features_unit.py` covering every single one of the 57 computed keywords (8 built-ins + 49 `f.*`).

## 4. Execution Loop & Deployment Gate
- Loop: `git fetch origin` -> check issues -> implement & unit-test on `a3/...` -> push & open PR (`Refs #N`) -> A1 reviews & merges -> prepare release manifest (`deploy/RELEASE_MANIFEST.md`, no secrets!).
- **Release Gate:** Never deploy an unmerged local branch to production. Deploy ONLY the approved `main` SHA authorized by A1 & Member 1, capture deployment metadata + `GET /health` proof, and hand the live HTTPS URL to A2 for independent verification.

## 5. Evidence, Safety & Continuation
- Never embed secrets/tokens in `deploy/` or Git. Use env var names only (`PORT`, `HOST`, `LOG_LEVEL`).
- On `CHECK` / `চেক`: read-only audit of branch, issue state, hosting health/logs, and test status; reply in Bengali.
- On compaction/restart: `git fetch origin`, re-read `AGENTS.md`, `coordination/agent-3.md`, `docs/contract.md`, and open issues before resuming.
