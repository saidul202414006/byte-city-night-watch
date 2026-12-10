# Release Manifest — Night Watch

> Authoritative deployment evidence record for A3. No secrets.

## Release identity

| Field | Value |
|---|---|
| Contract revision | `v1.1` |
| Approving integrator (A1) | `saidul202414006` (main `b9fb7ea`; PR #9/#10 merged) |
| Approving leader (Member 1) | VPS use confirmed via A1 on Issue #3; direct HTTP directed by Member 3; final sign-off pending |
| Requested by | A3 `Arif-Sadik` |
| Release timestamp (BDT) | `2026-12-10T19:28:34+06:00` |

## Source

| Field | Value |
|---|---|
| Repository | `saidul202414006/byte-city-night-watch` |
| Branch | `main` |
| Base SHA | `b9fb7ea4eee8197f0a4ec4bc817e9006e9408654` |
| Deployed SHA | `b9fb7ea4eee8197f0a4ec4bc817e9006e9408654` |
| Branch clean at deploy | `yes` (`git archive` of clean `HEAD`) |

## Runtime

| Field | Value |
|---|---|
| Hosting provider / plan | Existing team VPS `165.99.219.11` (Ubuntu 24.04.3, 2 vCPU / 3.7 GiB, no new spend) |
| Public base URL | `http://165.99.219.11:8000` (direct HTTP, no domain) |
| Python runtime | `3.12.3` |
| Uvicorn workers | `1` (mandatory) |
| Start command | `/opt/zerolimit-api/venv/bin/uvicorn night_watch.main:app --host 0.0.0.0 --port 8000 --workers 1` |
| Idle sleep / auto-stop | `disabled` |
| Auto-restart / auto-redeploy | `systemd Restart=on-failure` only (crash safety net); no redeploy/timer; `NRestarts=0` |
| TLS | **none** — HTTP only; no domain was available |

## Evidence

| Check | Command / method | Observed | Timestamp (BDT) |
|---|---|---|---|
| Health | `python deploy/smoke_check.py http://165.99.219.11:8000 --timeout 90` | `OK status=200 body={'status': 'ok'} elapsed=0.047s` | `2026-12-10T19:29+06:00` |
| Single worker | `systemctl show` + `ss` | `MainPID=1394214`; one uvicorn on `0.0.0.0:8000` | `2026-12-10T19:30:15+06:00` |
| Logout persistence | SSH independence | N/A (no auth/logout flow); systemd independent of SSH | `2026-12-10T19:30:15+06:00` |
| Idle persistence | re-check after 10+ min | `pending (scheduled 19:39 BDT)` | `TBD` |
| Core/compiler/features | `pytest -q tests/test_a1_core.py tests/test_a1_compiler.py tests/test_features_unit.py` | `76 passed` | `2026-12-10T19:22+06:00` |
| Blackbox in-process | `pytest -q tests/blackbox` (VPS) | `84 passed` | `2026-12-10T19:22+06:00` |
| Blackbox live HTTP | `NIGHT_WATCH_BASE_URL=http://165.99.219.11:8000 pytest -q tests/blackbox` | `84 passed` | `2026-12-10T19:30+06:00` |
| HTTPS certificate | N/A | HTTP-only deployment; contract risk flagged on Issue #3 | `2026-12-10T19:30+06:00` |
| A2 independent verification | A2 sign-off on Issue #5/#3 | `pending` | `TBD` |

## Deployment notes

- App directory: `/opt/zerolimit-api/app`; venv: `/opt/zerolimit-api/venv`; deployed SHA: `/opt/zerolimit-api/DEPLOYED_SHA`.
- Supervisor: `deploy/night-watch.service` mirrored at `/etc/systemd/system/night-watch.service`; `enabled`, `Restart=on-failure`.
- Exposure: Uvicorn binds directly to `0.0.0.0:8000`; no reverse proxy and no domain. Port `80/443` and the co-hosted site were left untouched.
- Contract risk: the Problem Statement requires public HTTPS. Member 3 explicitly directed direct HTTP because no domain is available. This is flagged on Issue #3 for Member 1/A1.
- No secrets stored on the VPS or in this directory; SSH key authentication only.
- Do not redeploy, commit, or merge after `2026-12-10T22:00:00+06:00` until evaluation ends.

## Freeze

| Field | Value |
|---|---|
| Freeze deadline | `2026-12-10T22:00:00+06:00` |
| Evaluation window | through `2026-12-12T22:00:00+06:00` |
| Finalist announcement | `2026-12-14T22:00:00+06:00` |
| Post-freeze mutation | **forbidden** until evaluation ends |
