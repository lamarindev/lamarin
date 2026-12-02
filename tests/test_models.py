"""HTML cleaner, including tags delivered in escaped form."""

from lamarin.models import plain


def test_plain_tags_removed():
    assert plain("<p>Halo <b>dunia</b></p>") == "Halo dunia"


def test_escaped_tags_do_not_leak_as_text():
    result = plain("&lt;p&gt;Kirim CV terbaru&lt;/p&gt;")
    assert "Kirim CV terbaru" in result
    assert "<p>" not in result


def test_double_escaped_markup():
    result = plain("&amp;lt;p&amp;gt;Halo&amp;lt;/p&amp;gt;")
    assert "Halo" in result
    assert "<" not in result


def test_basic_entities():
    assert plain("a &amp; b &quot;c&quot;") == 'a & b "c"'


def test_whitespace_collapsed():
    assert plain("a   b\n\tc") == "a b c"


def test_empty_input():
    assert plain("") == ""
    assert plain(None) == ""
