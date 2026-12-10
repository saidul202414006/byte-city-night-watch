"""FastAPI entrypoint for Night Watch.

Owner: A1 (saidul202414006).
Contract: docs/contract.md §1–§2.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, Request, Response

from night_watch.coordinator import NightWatchCoordinator
from night_watch.validation import ApiError


class SafeJSONResponse(Response):
    """JSON response supporting arbitrary-precision Python ints (>64-bit) without 500 errors."""

    media_type = "application/json"

    def render(self, content: Any) -> bytes:
        return json.dumps(
            content,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")


app = FastAPI(title="Byte City Night Watch", default_response_class=SafeJSONResponse)
coordinator = NightWatchCoordinator()


@app.get("/")
async def root() -> dict[str, Any]:
    """Human-friendly root status pointing to the Night Watch API endpoints."""
    return {
        "service": "night-watch",
        "status": "ok",
        "endpoints": {"health": "/health", "decide": "/decide", "docs": "/docs"},
    }


@app.get("/health")
async def health() -> dict[str, str]:
    """Readiness probe required by Problem Statement §5."""
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> SafeJSONResponse:
    """Process one event synchronously in per-session seq order."""
    raw_body = await request.body()
    try:
        status_code, body = await coordinator.handle_raw_request(raw_body)
        return SafeJSONResponse(content=body, status_code=status_code)
    except ApiError as exc:
        return SafeJSONResponse(content={"error": exc.code}, status_code=exc.status_code)
