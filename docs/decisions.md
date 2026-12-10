# Decisions & Risk Log

> Status: **APPROVED BASELINE** (`2026-12-10T18:13:06+06:00` BDT)

## Recorded Decisions

| ID | Decision | Options Considered | Chosen | Approver / Timestamp | Trade-offs & Implications |
|---|---|---|---|---|---|
| `DEC-01` | Private GitHub Repository & Collaborators | Public repo now vs Private repo during live build | Private repo `saidul202414006/byte-city-night-watch`; invite `nkswapnil087` (A2) and `Arif-Sadik` (A3); share with organizer or make public only at/after submission per rules | Member 1 (`2026-12-10T18:13:06+06:00`) | Prevents code/solution leak during live round; GitHub Free private repo lacks enforced branch protection, so A1-only merge to `main` is socially enforced. |
| `DEC-02` | Runtime Stack & State Persistence | Python/FastAPI in-memory vs Python+Supabase Postgres vs Node.js/TS | Python 3.14 + FastAPI + Uvicorn (single async worker), In-Memory isolated per-session state (no DB) | Member 1 (`2026-12-10T18:13:06+06:00`) | Native arbitrary-precision ints (>32-bit), native `unicodedata` NFC, <5 ms `/decide` latency under 30-request bursts. Requires single-process deployment that stays alive without restarting for the 48h evaluation window. |
| `DEC-03` | Spoken English Rule Compiler | Pure Deterministic Parser vs Hybrid Deterministic+LLM vs Pure LLM | Pure Deterministic Parser strictly following `Rule Language §1.7` and `§2` Keyword Table | Member 1 (`2026-12-10T18:13:06+06:00`) | Zero external API keys/cost/latency/rate-limit failure modes; deterministic output; requires thorough testing against varied phrasing conventions in `§1.7`. |
| `DEC-04` | Official Source Baseline | With vs without `Night Watch Participant Guidelines` | Proceeding with `Night_Watch_Problem_Statement.pdf`, `Night_Watch_Rule_Language.pdf`, and `Night_Watch_Night_0.json`; missing `Night Watch Participant Guidelines` flagged | A1 (`2026-12-10T18:02:00+06:00`) | Leader to supply Guidelines / Discord amendments / organizer GitHub username before submission lock (10 Dec 22:00 BDT). |

## Risk Register

| Risk ID | Risk | Severity | Owner | Mitigation |
|---|---|---|---|---|
| `RSK-01` | Unexpected English phrasing variations in hidden rulesets causing `422 COMPILATION_FAILED` | P0 | A1 + A2 | Model every phrasing rule in `Rule Language §1.7` (outcome-first vs outcome-last, spoken lists, `both/either`, `not`, `is_missing`, type prefixes, empty lists/groups); A2 builds adversarial phrasing corpus. |
| `RSK-02` | Hosting instability, process restart (losing in-memory state), or sleep during 48h eval window (until 12 Dec 22:00 / 14 Dec 22:00 BDT) | P0 | A3 | A3 verifies Poridhi entitlement, persistence after logout, and HTTPS termination early; if unsuitable, propose non-sleeping Render/Railway/VPS fallback before 20:30 BDT for leader approval. |
| `RSK-03` | Out-of-order + dropped event gap timeout exceeding 8s HTTP timeout when multiple gaps occur | P0 | A1 + A2 | Implement exact per-session `seq` reorder buffer with `gap_timeout_ms` (1500 ms) per head-of-line missing `seq` and verify concurrent wave/drop scenarios with real timing tests. |
| `RSK-04` | Missing `Night Watch Participant Guidelines` & organizer GitHub account for final submission | P1 | Member 1 | Member 1 checks Discord/portal for submission form & organizer GitHub account well before 22:00 BDT. |
