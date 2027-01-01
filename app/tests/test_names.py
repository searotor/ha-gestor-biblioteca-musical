import pytest

from mlm.names import safe_name, same_name, similar


@pytest.mark.parametrize("text, expected", [
    ("AC/DC", "AC_DC"), ("..", "Sin nombre"), ("", "Sin nombre"), ("_Oculto", "Oculto"), (".hack", "hack"),
    ("Fin...", "Fin"), ("CON", "CON_"), ("nul.txt", "nul_txt_"), ("a\0b\nc", "a_b_c"), ("¿Qué?", "¿Qué_"),
    ("Hola 😀 mundo", "Hola mundo"), ("  a   b ", "a b"), ("!!!", "!!!"), ("e\u0301", "é"), ("a\u202eb", "ab"),
])
def test_safe_names(text, expected):
    assert safe_name(text) == expected


def test_long_names_are_cut_at_a_character():
    assert len(safe_name("ñ" * 500).encode()) <= 180


def test_names_a_share_confuses():
    assert same_name("ABBA") == same_name("abba") and same_name("e\u0301") == same_name("É")
    assert same_name("Beyoncé") != same_name("Beyonce")


def test_similar_titles():
    assert similar("The Beatles") == similar("BEATLES") and similar("Señor: 1") == similar("senor 1")
    assert similar("!!!") != similar("???") and similar("東京") != similar("大阪")
