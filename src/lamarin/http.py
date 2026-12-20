"""HTTP transport that retries requests worth retrying.

Indonesian portals occasionally answer 429 or 503 for a moment, then go back to
normal. Without retries, one small hiccup drops a whole portal from the search
results.

Only 429, 500, 502, 503 and 504 are retried. 403 never is: that is a rejection,
not a temporary hiccup, and retrying it only adds to the footprint.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 3
FIRST_DELAY = 0.6
MAX_DELAY = 8.0


def retry_after(response: httpx.Response) -> float | None:
    """Read the Retry-After header in seconds. The date format is ignored."""
    raw = response.headers.get("retry-after", "").strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


class RetryTransport(httpx.BaseTransport):
    def __init__(
        self,
        inner: httpx.BaseTransport | None = None,
        attempts: int = MAX_ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._inner = inner if inner is not None else httpx.HTTPTransport()
        self._attempts = max(1, attempts)
        self._sleep = sleep
        self.events: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        delay = FIRST_DELAY
        for attempt in range(1, self._attempts + 1):
            response = self._inner.handle_request(request)
            if response.status_code not in RETRY_STATUS or attempt == self._attempts:
                return response
            wait = min(MAX_DELAY, retry_after(response) or delay)
            self.events.append(f"{request.url.host} {response.status_code}, retry in {wait:.1f}s")
            response.close()
            self._sleep(wait)
            delay *= 2
        raise AssertionError("unreachable")

    def close(self) -> None:
        self._inner.close()


def client(
    timeout: float = 25.0, headers: dict[str, str] | None = None, proxy: str = ""
) -> httpx.Client:
    transport = RetryTransport(httpx.HTTPTransport(proxy=proxy) if proxy else None)
    return httpx.Client(
        headers=headers,
        timeout=timeout,
        follow_redirects=True,
        transport=transport,
    )
