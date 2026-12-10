"""Read-only health smoke check for a deployed Night Watch instance.

Usage:
    python deploy/smoke_check.py https://example.example
    python deploy/smoke_check.py https://example.example --timeout 90
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def check_health(base_url: str, timeout: float) -> int:
    url = base_url.rstrip("/") + "/health"
    started = time.monotonic()
    request = urllib.request.Request(url)
    request.add_header("User-Agent", "NightWatchSmoke/1.0")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            elapsed = time.monotonic() - started
            body = response.read().decode("utf-8")
            status = response.status
    except urllib.error.URLError as exc:
        print(f"FAIL {url} unreachable: {exc}")
        return 1
    except TimeoutError:
        print(f"FAIL {url} timed out after {timeout}s")
        return 1

    if status != 200:
        print(f"FAIL {url} status={status} body={body!r}")
        return 1
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        print(f"FAIL {url} body is not JSON: {body!r}")
        return 1
    if payload != {"status": "ok"}:
        print(f"FAIL {url} unexpected body: {payload!r}")
        return 1

    print(f"OK {url} status=200 body={payload!r} elapsed={elapsed:.3f}s")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Night Watch health check")
    parser.add_argument("base_url", help="Public HTTPS base URL of the service")
    parser.add_argument("--timeout", type=float, default=90.0, help="Seconds to wait")
    args = parser.parse_args(argv)
    return check_health(args.base_url, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
