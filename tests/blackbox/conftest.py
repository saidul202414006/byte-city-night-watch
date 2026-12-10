import os

import httpx
import pytest

from .support import REQUEST_TIMEOUT


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    base_url = os.environ.get("NIGHT_WATCH_BASE_URL")
    if base_url:
        transport = None
    else:
        from night_watch.main import app

        base_url = "http://night-watch.test"
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)

    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/") + "/",
        transport=transport,
        timeout=REQUEST_TIMEOUT,
        limits=httpx.Limits(max_connections=40, max_keepalive_connections=30),
    ) as client:
        yield client
