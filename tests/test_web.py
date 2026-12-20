"""Panel lokal: halaman, endpoint, dan asisten yang hanya membaca database."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from typing import Any

import pytest

from lamarin.models import Job
from lamarin.web import Handler, answer, page_html


def job(**kwargs: Any) -> Job:
    base: dict[str, Any] = dict(
        portal="kalibrr",
        external_id="a1",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        location="Jakarta",
        score=72,
        notes=["judul cocok: backend"],
    )
    base.update(kwargs)
    return Job(**base)


def test_halaman_punya_tombol_dan_panel_tanya():
    html = page_html()
    assert 'id="chat-launch"' in html
    assert 'role="dialog"' in html
    assert 'aria-expanded="false"' in html
    assert "Ask lamarin" in html


def test_halaman_bisa_diganti_bahasa_indonesia():
    html = page_html(lang="id")
    assert "Tanya lamarin" in html
    assert 'lang="id"' in html


def test_halaman_kosong_menjelaskan_langkah_berikutnya():
    html = page_html()
    assert "No saved jobs yet" in html
    assert "lamarin search" in html


def test_halaman_tidak_memakai_em_dash_atau_lorem():
    html = page_html()
    assert "\u2014" not in html
    assert "lorem" not in html.lower()


def test_halaman_menampilkan_lowongan_yang_ada():
    html = page_html({"jobs": 1}, [job()], [])
    assert "Backend Engineer" in html
    assert "PT Contoh" in html
    assert 'class="bar"' in html


def test_halaman_menandai_lowongan_yang_sudah_tutup():
    html = page_html({"jobs": 1}, [job(closes_at="2020-01-01")], [])
    assert "chip late" in html


def test_halaman_memuat_status_lamaran():
    from lamarin.models import Application

    app = Application(job_id="x", portal="kalibrr", mode="assisted", status="submitted")
    html = page_html({"applications": 1}, [job()], [(app, job())])
    assert "pill submitted" in html


def test_halaman_tanpa_server_tidak_menyalakan_polling():
    assert 'data-live="false"' in page_html()
    assert 'data-live="true"' in page_html(port=8788)


def test_jawaban_kuota():
    assert "terkirim" in answer("sisa kuota hari ini?", {"submitted": 3}, [], [], lang="id")
    assert "submitted" in answer("quota left?", {"submitted": 3}, [], [])


def test_jawaban_skor_menyebut_lowongan_tertinggi_dan_terendah():
    jawab = answer("kenapa skornya rendah?", {}, [job(score=80), job(title="Data", score=30)], [])
    assert "80" in jawab and "30" in jawab


def test_jawaban_tanpa_data():
    assert "No saved jobs" in answer("skor", {}, [], [], lang="en")


def test_jawaban_lubang_form():
    jawab = answer("pertanyaan apa yang belum dijawab?", {"unanswered": 4}, [], [])
    assert "4" in jawab


def test_jawaban_perintah():
    assert "lamarin search" in answer("cara pakai?", {}, [], [])


def test_jawaban_pertanyaan_ngawur_jujur():
    jawab = answer("siapa presiden pertama indonesia?", {}, [], [])
    assert "language model" in jawab


def test_jawaban_kosong():
    assert "Type the question" in answer("   ", {}, [], [])


@pytest.fixture()
def server():
    handler = type("TestHandler", (Handler,), {})
    handler.state = {
        "stats": {"jobs": 1, "applications": 0, "submitted": 0, "unanswered": 2},
        "jobs": [job(closes_at="2999-01-01")],
        "apps": [],
        "port": 0,
    }
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def get(url: str) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=5) as res:
        return res.status, res.read().decode()


def test_server_menyajikan_halaman(server):
    kode, html = get(server + "/")
    assert kode == 200
    assert "lamarin" in html and "chat-launch" in html


def test_server_api_state(server):
    kode, body = get(server + "/api/state")
    data = json.loads(body)
    assert kode == 200
    assert data["stats"]["jobs"] == 1
    assert data["jobs"][0]["title"] == "Backend Engineer"


def test_server_api_chat(server):
    req = urllib.request.Request(
        server + "/api/chat",
        data=json.dumps({"question": "sisa kuota?"}).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        data = json.loads(res.read())
    assert data["source"] == "database"
    assert "cap" in data["reply"].lower() or "quota" in data["reply"].lower()


def test_server_menolak_json_rusak(server):
    req = urllib.request.Request(
        server + "/api/chat", data=b"bukan json", headers={"content-type": "application/json"}
    )
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(req, timeout=5)
    assert info.value.code == 400


def test_server_menyajikan_font_lokal(server):
    with urllib.request.urlopen(server + "/fonts/poppins-400.woff2", timeout=5) as res:
        assert res.status == 200
        assert res.headers["content-type"] == "font/woff2"
        assert res.read(4) == b"wOF2"


def test_server_menolak_font_di_luar_daftar(server):
    for path in ("/fonts/../config.py", "/fonts/poppins-900.woff2", "/fonts/OFL.txt.bak"):
        with pytest.raises(urllib.error.HTTPError) as info:
            urllib.request.urlopen(server + path, timeout=5)
        assert info.value.code == 404


def test_halaman_memakai_poppins_satu_keluarga(server):
    _, html = get(server + "/")
    assert "@font-face" in html
    assert '--sans: "Poppins"' in html
    assert html.count('font-family: "Poppins"') == 3


def test_server_menolak_jalur_lain(server):
    for path in ("/etc/passwd", "/../src/lamarin/config.py", "/api/nope"):
        with pytest.raises(urllib.error.HTTPError) as info:
            urllib.request.urlopen(server + path, timeout=5)
        assert info.value.code == 404


def test_server_menolak_badan_terlalu_besar(server):
    req = urllib.request.Request(
        server + "/api/chat",
        data=b"x" * 9000,
        headers={"content-type": "application/json", "content-length": "9000"},
    )
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(req, timeout=5)
    assert info.value.code == 413


class FakeLLM:
    enabled = True

    def __init__(self) -> None:
        self.prompt = ""

    def who(self) -> str:
        return "deepseek:deepseek-chat"

    def complete(self, system: str, user: str, timeout=None, temperature=None) -> str:
        self.prompt = user
        return "Ada 2 pertanyaan form yang belum dijawab."


class BrokenLLM(FakeLLM):
    def complete(self, system: str, user: str, timeout=None, temperature=None) -> str:
        from lamarin.llm import LLMError

        raise LLMError("upstream down")


def test_halaman_menyebut_model_yang_terpasang():
    html = page_html(model="deepseek:deepseek-chat")
    assert "answered by deepseek:deepseek-chat from local data" in html


def test_jawaban_pakai_model_dengan_data_yang_sama():
    llm = FakeLLM()
    reply = answer("berapa lubang form?", {"unanswered": 2}, [job()], [], llm=llm)
    assert reply.startswith("Ada 2")
    assert "FACTS" in llm.prompt
    assert "Backend Engineer" in llm.prompt


def test_jawaban_turun_ke_database_saat_model_gagal():
    reply = answer("sisa kuota", {"submitted": 2}, [], [], llm=BrokenLLM())
    assert "submitted" in reply
