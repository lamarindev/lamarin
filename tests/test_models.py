"""Pembersih HTML, termasuk tag yang dikirim dalam keadaan di-escape."""

from lamarin.models import plain


def test_tag_biasa_dibuang():
    assert plain("<p>Halo <b>dunia</b></p>") == "Halo dunia"


def test_tag_yang_di_escape_tidak_bocor_jadi_teks():
    hasil = plain("&lt;p&gt;Kirim CV terbaru&lt;/p&gt;")
    assert "Kirim CV terbaru" in hasil
    assert "<p>" not in hasil


def test_dua_lapis_escape():
    hasil = plain("&amp;lt;p&amp;gt;Halo&amp;lt;/p&amp;gt;")
    assert "Halo" in hasil
    assert "<" not in hasil


def test_entity_dasar():
    assert plain("a &amp; b &quot;c&quot;") == 'a & b "c"'


def test_spasi_dirapikan():
    assert plain("a   b\n\tc") == "a b c"


def test_kosong():
    assert plain("") == ""
    assert plain(None) == ""
