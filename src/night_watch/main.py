"""FastAPI entrypoint for Night Watch.

Owner: A1 (saidul202414006).
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import ORJSONResponse

app = FastAPI(title="Byte City Night Watch", default_response_class=ORJSONResponse)


@app.get("/health")
async def health() -> dict[str, str]:
    """Readiness probe required by Problem Statement §5."""
    return {"status": "ok"}
