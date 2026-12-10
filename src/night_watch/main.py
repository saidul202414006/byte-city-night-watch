"""FastAPI entrypoint for Night Watch.

Owner: A1 (saidul202414006).
Contract: docs/contract.md §1–§2.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import ORJSONResponse

from night_watch.coordinator import NightWatchCoordinator
from night_watch.validation import ApiError

app = FastAPI(title="Byte City Night Watch", default_response_class=ORJSONResponse)
coordinator = NightWatchCoordinator()


@app.get("/health")
async def health() -> dict[str, str]:
    """Readiness probe required by Problem Statement §5."""
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> ORJSONResponse:
    """Process one event synchronously in per-session seq order."""
    raw_body = await request.body()
    try:
        status_code, body = await coordinator.handle_raw_request(raw_body)
        return ORJSONResponse(content=body, status_code=status_code)
    except ApiError as exc:
        return ORJSONResponse(content={"error": exc.code}, status_code=exc.status_code)
