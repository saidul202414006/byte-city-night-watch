# Night Watch Deployment

Owner: A3 (`Arif-Sadik`). Contract: `v1.1`. See `docs/architecture.md` (`DEC-02`).

## Hard constraints

- **Single process only.** Session state is in memory. Always run
  `uvicorn night_watch.main:app --host 0.0.0.0 --port $PORT --workers 1`.
- **No sleep, no scale-to-zero, no auto-redeploy** during the evaluation
  window (`2026-12-10 22:00` through `2026-12-12 22:00 BDT`). A crash-only
  systemd `Restart=on-failure` safety net is allowed, but any restart drops all
  in-memory sessions.
- **Public endpoint** must expose `GET /health` and `POST /decide`.
- **No secrets** in this directory or in Git. Configuration is via env vars only.

> Contract risk: the Problem Statement requires public HTTPS. This release uses
> direct HTTP on the VPS IP because Member 3 confirmed no domain is available.
> Flagged on Issue #3 for Member 1/A1.

## Artifacts

| File | Purpose |
|---|---|
| `Dockerfile` | Python 3.12 single-worker container |
| `start.sh` | POSIX launcher honoring `$PORT` |
| `Procfile` | Railway/Heroku-style process definition |
| `render.yaml` | Render manifest (paid Starter plan, approval required) |
| `fly.toml` | Fly.io manifest with machine auto-stop disabled |
| `Caddyfile` | VPS reverse proxy with automatic HTTPS |
| `smoke_check.py` | `GET /health` smoke check (stdlib only) |
| `PORIDHI_VERIFICATION.md` | Poridhi entitlement checklist and risk decision |
| `RELEASE_MANIFEST.md` | Release gate and deployment evidence record |
| `night-watch.service` | VPS systemd unit (single worker, enabled on boot) |

## Live deployment (2026-12-10, pre-freeze)

| Field | Value |
|---|---|
| Host | Existing team VPS `165.99.219.11` (Ubuntu 24.04.3, 2 vCPU / 3.7 GiB, no new spend) |
| Public base URL | `http://165.99.219.11:8000` (direct HTTP, no domain) |
| Deployed SHA | `b9fb7ea4eee8197f0a4ec4bc817e9006e9408654` (`main`) |
| Runtime | Python `3.12.3`; one Uvicorn worker |
| Supervisor | `systemd` unit `night-watch.service` (`enabled`, `Restart=on-failure`) |
| Reverse proxy | none (Uvicorn bound directly to `0.0.0.0:8000`) |
| TLS | none — HTTP only; no domain was available |

Install/update on the VPS:

```bash
sudo cp deploy/night-watch.service /etc/systemd/system/night-watch.service
sudo systemctl daemon-reload
sudo systemctl enable --now night-watch
python deploy/smoke_check.py http://165.99.219.11:8000 --timeout 90
```

`smoke_check.py` sends a normal `NightWatchSmoke/1.0` User-Agent so it also works
behind bot filters.

## Build and run locally

```bash
docker build -f deploy/Dockerfile -t night-watch:local .
docker run --rm -e PORT=8000 -p 8000:8000 night-watch:local
python deploy/smoke_check.py http://127.0.0.1:8000
```

## Release gate

Deploy only the `main` SHA approved by A1 and Member 1. Record the evidence in
`RELEASE_MANIFEST.md`, then hand the HTTPS base URL to A2 for independent
verification. Never deploy an unmerged `a3/*` branch to production.
