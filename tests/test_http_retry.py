"""HTTP retry: what is retried, how often, and what must never be retried."""

import httpx
import pytest

from lamarin.http import RetryTransport, client


def sekali_jawab(status: int, times: int = 99, headers: dict[str, str] | None = None):
    """Transport palsu yang membalas status tertentu beberapa kali, lalu 200."""
    sisa = {"n": times}

    def handler(request: httpx.Request) -> httpx.Response:
        if sisa["n"] > 0:
            sisa["n"] -= 1
            return httpx.Response(status, headers=headers or {}, json={"ok": False})
        return httpx.Response(200, json={"ok": True})

    return httpx.MockTransport(handler)


def pasang(inner, attempts: int = 3) -> tuple[httpx.Client, RetryTransport, list[float]]:
    jeda: list[float] = []
    transport = RetryTransport(inner=inner, attempts=attempts, sleep=jeda.append)
    return httpx.Client(transport=transport), transport, jeda


def test_429_retried_then_succeeds():
    http, transport, jeda = pasang(sekali_jawab(429, times=1))
    response = http.get("https://example.test/jobs")
    assert response.status_code == 200
    assert len(jeda) == 1
    assert "429" in transport.events[0]


def test_503_and_500_also_retried():
    for status in (500, 502, 503, 504):
        http, _, jeda = pasang(sekali_jawab(status, times=1))
        assert http.get("https://example.test/").status_code == 200
        assert len(jeda) == 1, status


def test_403_never_retried():
    http, transport, jeda = pasang(sekali_jawab(403, times=5))
    assert http.get("https://example.test/").status_code == 403
    assert jeda == []
    assert transport.events == []


def test_404_never_retried():
    http, _, jeda = pasang(sekali_jawab(404))
    assert http.get("https://example.test/").status_code == 404
    assert jeda == []


def test_stops_after_attempt_limit():
    http, transport, jeda = pasang(sekali_jawab(429, times=99), attempts=3)
    response = http.get("https://example.test/")
    assert response.status_code == 429
    assert len(jeda) == 2, "dua jeda untuk tiga percobaan"
    assert len(transport.events) == 2


def test_delay_grows_each_attempt():
    _, _, jeda = pasang(sekali_jawab(429, times=2), attempts=3)
    transport = RetryTransport(inner=sekali_jawab(429, times=2), attempts=3, sleep=jeda.append)
    httpx.Client(transport=transport).get("https://example.test/")
    assert jeda == sorted(jeda)
    assert jeda[-1] > jeda[0]


def test_retry_after_header_used_when_present():
    http, _, jeda = pasang(sekali_jawab(429, times=1, headers={"retry-after": "3"}), attempts=2)
    assert http.get("https://example.test/").status_code == 200
    assert jeda == [3.0]


def test_broken_retry_after_ignored():
    http, _, jeda = pasang(
        sekali_jawab(429, times=1, headers={"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}),
        attempts=2,
    )
    assert http.get("https://example.test/").status_code == 200
    assert jeda and jeda[0] < 5


@pytest.mark.parametrize("attempts", [1, 2])
def test_attempt_limit_respected(attempts):
    http, _, jeda = pasang(sekali_jawab(503), attempts=attempts)
    assert http.get("https://example.test/").status_code == 503
    assert len(jeda) == attempts - 1


def test_default_client_uses_retry_transport():
    http = client(timeout=5.0)
    assert isinstance(http._transport, RetryTransport)
    http.close()
