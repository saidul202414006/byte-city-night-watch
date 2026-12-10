# Night Watch Deployment

Owner: A3 (`Arif-Sadik`). Contract: `v1.0`. See `docs/architecture.md` (`DEC-02`).

## Hard constraints

- **Single process only.** Session state is in memory. Always run
  `uvicorn night_watch.main:app --host 0.0.0.0 --port $PORT --workers 1`.
- **No sleep, no scale-to-zero, no auto-restart/redeploy** during the evaluation
  window (`2026-12-10 22:00` through `2026-12-12 22:00 BDT`). A restart drops all
  in-memory sessions.
- **Public HTTPS** must expose `GET /health` and `POST /decide`.
- **No secrets** in this directory or in Git. Configuration is via env vars only.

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
