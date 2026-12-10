# Release Manifest — Night Watch

> Template. Fill only after A1 + Member 1 approve the release. No secrets.
> This file is the authoritative deployment evidence record for A3.

## Release identity

| Field | Value |
|---|---|
| Contract revision | `v1.1` |
| Approving integrator (A1) | `saidul202414006` |
| Approving leader (Member 1) | `Approved (Team Leader)` |
| Requested by | `Member 1 / Team Final Release` |
| Release timestamp (BDT) | `2026-12-10T21:20:00+06:00` |

## Source

| Field | Value |
|---|---|
| Repository | `saidul202414006/byte-city-night-watch` |
| Branch | `main` |
| Base SHA | `900741f33383f1825405b67a181be66128011640` |
| Deployed SHA | `main HEAD (recorded in /opt/zerolimit-api/DEPLOYED_SHA)` |
| Branch clean at deploy | `Tracked source/test/doc files clean; local WhatsApp image excluded` |

## Runtime

| Field | Value |
|---|---|
| Hosting provider / plan | `Team Ubuntu 24.04.3 LTS VPS (165.99.219.11)` |
| Public HTTPS base URL | `https://165-99-219-11.sslip.io` |
| Python runtime | `3.12.3` (`/opt/zerolimit-api/venv`) |
| Uvicorn workers | `1` (mandatory) |
| Start command | `uvicorn night_watch.main:app --host 127.0.0.1 --port 8000 --workers 1` (proxied via Nginx HTTPS) |
| Idle sleep / auto-stop | `disabled (systemd active + enabled)` |
| Auto-restart / auto-redeploy | `disabled for evaluation window (Restart=on-failure only)` |

## Evidence

| Check | Command / method | Observed | Timestamp (BDT) |
|---|---|---|---|
| Full test suite | `PYTHONPATH=src pytest -q -W ignore` | `187 passed, 0 failed` | `2026-12-10T21:17:00+06:00` |
| Health | `python deploy/smoke_check.py https://165-99-219-11.sslip.io` | `200 {"status":"ok"}` | `2026-12-10T21:20+06:00` |
| Single worker | `ps -ef \| grep uvicorn` | `1 worker process on 127.0.0.1:8000` | `2026-12-10T21:01+06:00` |
| HTTPS certificate | `certbot certificates` / strict TLS | `Let's Encrypt valid to 2027-03-10` | `2026-12-10T21:01+06:00` |
| Black-box live HTTPS | `NIGHT_WATCH_BASE_URL=https://165-99-219-11.sslip.io pytest tests/blackbox` | `Pending final post-deploy run` | `2026-12-10T21:20+06:00` |

## Freeze

| Field | Value |
|---|---|
| Freeze deadline | `2026-12-10T22:00:00+06:00` |
| Evaluation window | through `2026-12-12T22:00:00+06:00` |
| Finalist announcement | `2026-12-14T22:00:00+06:00` |
| Post-freeze mutation | **forbidden** until evaluation ends |
