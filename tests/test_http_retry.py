"""Retry HTTP: apa yang diulang, berapa kali, dan apa yang tidak boleh diulang."""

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


def test_429_diulang_lalu_berhasil():
    http, transport, jeda = pasang(sekali_jawab(429, times=1))
    response = http.get("https://example.test/jobs")
    assert response.status_code == 200
    assert len(jeda) == 1
    assert "429" in transport.events[0]


def test_503_dan_500_juga_diulang():
    for status in (500, 502, 503, 504):
        http, _, jeda = pasang(sekali_jawab(status, times=1))
        assert http.get("https://example.test/").status_code == 200
        assert len(jeda) == 1, status


def test_403_tidak_pernah_diulang():
    http, transport, jeda = pasang(sekali_jawab(403, times=5))
    assert http.get("https://example.test/").status_code == 403
    assert jeda == []
    assert transport.events == []


def test_404_tidak_diulang():
    http, _, jeda = pasang(sekali_jawab(404))
    assert http.get("https://example.test/").status_code == 404
    assert jeda == []


def test_berhenti_setelah_batas_percobaan():
    http, transport, jeda = pasang(sekali_jawab(429, times=99), attempts=3)
    response = http.get("https://example.test/")
    assert response.status_code == 429
    assert len(jeda) == 2, "dua jeda untuk tiga percobaan"
    assert len(transport.events) == 2


def test_jeda_memanjang():
    _, _, jeda = pasang(sekali_jawab(429, times=2), attempts=3)
    transport = RetryTransport(inner=sekali_jawab(429, times=2), attempts=3, sleep=jeda.append)
    httpx.Client(transport=transport).get("https://example.test/")
    assert jeda == sorted(jeda)
    assert jeda[-1] > jeda[0]


def test_retry_after_dipakai_kalau_ada():
    http, _, jeda = pasang(sekali_jawab(429, times=1, headers={"retry-after": "3"}), attempts=2)
    assert http.get("https://example.test/").status_code == 200
    assert jeda == [3.0]


def test_retry_after_ngawur_diabaikan():
    http, _, jeda = pasang(
        sekali_jawab(429, times=1, headers={"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}),
        attempts=2,
    )
    assert http.get("https://example.test/").status_code == 200
    assert jeda and jeda[0] < 5


@pytest.mark.parametrize("attempts", [1, 2])
def test_batas_percobaan_ikut_dihormati(attempts):
    http, _, jeda = pasang(sekali_jawab(503), attempts=attempts)
    assert http.get("https://example.test/").status_code == 503
    assert len(jeda) == attempts - 1


def test_klien_bawaan_memakai_transport_retry():
    http = client(timeout=5.0)
    assert isinstance(http._transport, RetryTransport)
    http.close()
