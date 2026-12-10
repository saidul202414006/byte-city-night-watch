# Release Manifest — Night Watch

> Template. Fill only after A1 + Member 1 approve the release. No secrets.
> This file is the authoritative deployment evidence record for A3.

## Release identity

| Field | Value |
|---|---|
| Contract revision | `v1.0` |
| Approving integrator (A1) | `saidul202414006` |
| Approving leader (Member 1) | `TBD` |
| Requested by | A3 `Arif-Sadik` |
| Release timestamp (BDT) | `TBD` |

## Source

| Field | Value |
|---|---|
| Repository | `saidul202414006/byte-city-night-watch` |
| Branch | `main` |
| Base SHA | `TBD` |
| Deployed SHA | `TBD` |
| Branch clean at deploy | `TBD` |

## Runtime

| Field | Value |
|---|---|
| Hosting provider / plan | `TBD` |
| Public HTTPS base URL | `TBD` |
| Python runtime | `TBD` (must be 3.11+) |
| Uvicorn workers | `1` (mandatory) |
| Start command | `uvicorn night_watch.main:app --host 0.0.0.0 --port $PORT --workers 1` |
| Idle sleep / auto-stop | `disabled (required)` |
| Auto-restart / auto-redeploy | `disabled for evaluation window (required)` |

## Evidence

| Check | Command / method | Observed | Timestamp (BDT) |
|---|---|---|---|
| Health | `python deploy/smoke_check.py <URL>` | `TBD` | `TBD` |
| Single worker | process inspection / host metrics | `TBD` | `TBD` |
| Logout persistence | re-check `/health` after logout | `TBD` | `TBD` |
| Idle persistence | re-check after 10+ min no traffic | `TBD` | `TBD` |
| HTTPS certificate | browser / `curl -I` | `TBD` | `TBD` |
| A2 independent verification | A2 sign-off comment on Issue #3 | `TBD` | `TBD` |

## Freeze

| Field | Value |
|---|---|
| Freeze deadline | `2026-12-10T22:00:00+06:00` |
| Evaluation window | through `2026-12-12T22:00:00+06:00` |
| Finalist announcement | `2026-12-14T22:00:00+06:00` |
| Post-freeze mutation | **forbidden** until evaluation ends |
