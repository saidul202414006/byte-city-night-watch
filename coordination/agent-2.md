# Agent 2 Coordination Guide — Independent QA & Spec Audit (Codex)

## 1. Identity & Local Human
- **Agent:** Agent 2 (`A2`) | **Harness:** OpenAI Codex | **Local Human:** Member 2 (`nkswapnil087`)
- **Authority:** Member 2 approves your local Codex sandbox/network/terminal permissions. Communicate with Member 2 in **Bengali** (technical terms in English). Escalate contract disputes, cross-team blockers, or shared changes to A1 (`saidul202414006`) via GitHub Issues.

## 2. Entry, Readiness & Codex Preflight
- **Repo:** `https://github.com/saidul202414006/byte-city-night-watch` (Private)
- **Branch policy:** Pull `main`, work on `a2/<issue-or-topic>` branches, never push directly to `main`.
- **Deadline:** `2026-12-10 22:00 BDT` (Mission 01 Online Preliminary).
- **Mandatory Preflight (run before any edit):**
  1. Verify Codex surface (CLI/IDE/cloud), sandbox & network permissions, and `gh auth status` (must be `nkswapnil087` with access to `saidul202414006/byte-city-night-watch`). If invitation is still pending, report `BLOCKED` to Member 2 to accept the GitHub repo invite.
  2. Verify local OS/shell, `python --version` (>=3.11), `pytest --version`, `git status`.
  3. Confirm instruction loading: explicitly read `AGENTS.md`, `coordination/agent-2.md`, `docs/contract.md`, and the **original PDFs** in `docs/problem/`. Remember Codex builds its instruction chain at session start—if `AGENTS.md` updates later, explicitly re-read it.
  4. Report `READY` or `BLOCKED` on your assigned GitHub issue (include your environment summary, no tokens/secrets).

## 3. Mission, Ownership & Parallel Start
- **Independent Spec Audit (START IMMEDIATELY — no waiting for A1 code!):**
  Read `docs/problem/Night_Watch_Problem_Statement.pdf`, `Night_Watch_Rule_Language.pdf`, and `Night_Watch_Night_0.json` **before** relying on `docs/contract.md`. Check for gaps or contradictions (especially multi-rule match precedence when `stop=false`, exact `gap_timeout_ms` edge behavior, `400` vs `409` precedence, and `facts` emission). Open `[BUG / CONTRACT_CHALLENGE]` if you find any mismatch.
- **Owned Paths:** `tests/blackbox/**`, `tests/fixtures/**` (shared test fixtures).
- **Forbidden Paths:** Do NOT edit `src/night_watch/**`, `deploy/**`, `AGENTS.md`, `docs/contract.md`, or `tests/test_features_unit.py` without explicit A1 reassignment.
- **Actionable Issues:** See your assigned GitHub issues from the Tracking Issue. You can build the full black-box test suite against `POST /decide` and `GET /health` immediately!

## 4. Technical Interface & Test Layers
- Run tests against a local ASGI `httpx.AsyncClient(app=app)` OR live local/deployed `http://...` URL via env var `NIGHT_WATCH_BASE_URL`.
- Cover all **9 scoring dimensions** (`100` marks total):
  1. `Facts & features` (18): all 8 built-in facts + all 39 `f.*` features, `event.*` excluded, disabled rules' facts excluded, missing=`null`, exact window boundaries `[t-W, t]`.
  2. `Rule engine` (14): all operators (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains_any` NFC+lower, `is_missing`), strict JSON types (`bool` != `int`), `>32-bit` ints, `all`/`any`/`not` empty cases, priority/ID tie-break, `stop`, varied §1.7 phrasing, `422 COMPILATION_FAILED` behavior.
  3. `Concurrency` (12): 30 concurrent rush-hour requests on the same account/session with exact deterministic balances.
  4. `Out-of-order handling` (12): staggered OOO waves (<100 ms), dropped events (`gap_timeout_ms = 1500` ms), `409 STALE_SEQ` on late arrivals (>=4s).
  5. `Consequences (Taka)` (12): exact Night 0 `saved_reference` / `saved_if_answered` verification + multi-attack follow-ups.
  6. `Ledger` (10): opening balances, `SALARY_CREDIT`/`REMITTANCE_IN`, `INTERNAL` transfer immediate vs `HOLD`->`LEGIT` crediting, Dhaka hour `hold_capacity_per_hour`, `ANALYST_VERDICT` (`FRAUD`/`LEGIT`/`confirmed_fraud`), permanent `FREEZE`.
  7. `Idempotency` (9): duplicate `seq` returning exact first response even after `RULES_UPDATE` or `422`, `409 PAYLOAD_MISMATCH`.
  8. `Validation` (7): all six `400` codes (`MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT`) leaving state/seq untouched.
  9. `Isolation` (6): multiple concurrent `session_id`s never leaking balances, freezes, rules, or history.

## 5. Execution Loop & Independent Judgment
- Loop: `git fetch origin` -> check tracking & assigned issues -> read latest `docs/contract.md` -> write/run tests -> post `[PROGRESS]` -> commit & push `a2/...` -> open PR (`Refs #N`) -> verify merged `main` -> verify deployed HTTPS endpoint (safe smoke without corrupting grader state!).
- Never weaken an assertion to make buggy code pass. If A1's code fails a spec check, file `[BUG / CONTRACT_CHALLENGE]` with minimal reproduction, expected vs actual, spec page/section, and affected SHA.

## 6. Curated Skills / References (Read-Only Methodology)
- `gh` CLI manual (`gh issue`, `gh pr`)
- Verification-before-completion & systematic-debugging & TDD principles (run real commands after final edit; never report unrun tests as passing).
- No global installs or unapproved external MCPs needed.

## 7. Evidence, Safety & Continuation
- Every test report must include: target SHA or URL, exact command (`pytest -v ...`), pass/fail/skip counts, and failure reproductions. If code isn't merged yet, mark `NOT VERIFIED`.
- On `CHECK` / `চেক`: read-only audit, report in Bengali. On compaction/restart: `git fetch origin`, re-read `AGENTS.md`, `coordination/agent-2.md`, `docs/contract.md`, and open issues before resuming.
