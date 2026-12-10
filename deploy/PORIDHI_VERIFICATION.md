# Poridhi Hosting Verification (Issue #3)

Status: **SUPERSEDED — VPS FALLBACK DEPLOYED**.
Contract: `v1.1`. Owner: A3.

> Update `2026-12-10T19:28:34+06:00`: the Poridhi lab URL was not used. Member 3
> authorized the existing team VPS (`165.99.219.11`); production is deployed via
> direct HTTP at `http://165.99.219.11:8000` on `main` SHA
> `b9fb7ea4eee8197f0a4ec4bc817e9006e9408654`. See `RELEASE_MANIFEST.md`.
> The Poridhi analysis below is retained as a risk record.

## Why this matters

`DEC-02` keeps all session/ledger/hold state in process memory. Therefore the
production runtime must be **one long-lived process** for the full evaluation
window. The relevant requirement is:

- The process must **not stop, sleep, scale to zero, redeploy, or restart** from
  `2026-12-10 22:00 BDT` through at least `2026-12-12 22:00 BDT`.
- A restart is not survivable: it erases every in-memory session. Any platform
  feature that auto-restarts or evicts idle processes is **disqualifying**.

## Poridhi evidence to collect with Member 3

| # | Question | Acceptable answer | Evidence |
|---|---|---|---|
| 1 | Which Poridhi product/plan was granted to the team? | Persistent container/VM/PaaS, not a timed lab session | Dashboard screenshot / plan name |
| 2 | Does the URL remain valid without an open browser/SSH session? | Yes | URL still 200 after logout |
| 3 | Is there an idle timeout, sleep, or auto-stop? | None for 48h+ | Product docs / settings |
| 4 | Can it run Python 3.11+? | Yes | Runtime version output |
| 5 | Can it bind `0.0.0.0:$PORT` with **exactly one** Uvicorn worker? | Yes | Process list showing one worker |
| 6 | Is public HTTPS terminated for us? | Yes, stable hostname | `https://` URL + valid cert |
| 7 | What is the restart/eviction policy? | No automatic restart during window | Settings / docs |
| 8 | What are CPU/RAM/uptime limits? | Enough for bursts of ~30 requests | Plan limits |

Public Poridhi material currently advertises cloud **labs** with generated
`*.lab.poridhi.io` load-balancer URLs, which look session-scoped. That is a
**P0 risk** for a 48h in-memory service until proven otherwise.

## Decision rule

- All eight answers acceptable and logout/persistence test passes → **READY**.
  Record the evidence in `RELEASE_MANIFEST.md`.
- Any idle timeout, lab expiry, forced restart, or multi-worker-only runtime →
  post `[BLOCKED] issue=#3 from=A3 to=A1` with evidence and use a fallback.
- Do **not** purchase or provision any paid resource without Member 1 approval.

## Fallback options (proposals only — approval required)

| Option | Sleep / stop behavior | Verdict |
|---|---|---|
| Existing member-owned VPS + `Caddyfile` | Fully controlled; no sleep | Preferred if a VPS already exists (no new cost) |
| Fly.io Machines | `auto_stop_machines = false`, `min_machines_running = 1` | Viable; small paid usage, approval required |
| Render **Starter** | No sleep on paid instance | Viable; paid, approval required |
| Railway **Hobby** | No sleep on paid plan | Viable; paid, approval required |
| Render / Railway / SnapDeploy free tiers | Sleep after 5–15 min idle | **Disqualified** for 48h in-memory state |
| GOTMYHOST (technical partner) | Unknown | Ask Member 1/organizers about entitlement |

## Pre-freeze verification sequence (after approval)

1. Deploy the approved `main` SHA.
2. `python deploy/smoke_check.py https://<host>` → `{"status":"ok"}`.
3. Confirm one worker process.
4. Log out of the dashboard/SSH; re-check `/health` after 10+ minutes.
5. Hand the URL to A2; do not redeploy after the freeze.
