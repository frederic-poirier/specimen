import pytest

from specimen.query import (
    FaceQuery,
    QueryError,
    parse_codepoint,
    parse_script,
    parse_tag,
    parse_weight,
    parse_width,
    text_codepoints,
)


@pytest.mark.parametrize(
    "text,expected",
    [("700", (700, 700)), ("bold", (700, 700)), ("300-500", (300, 500)),
     ("Light - SemiBold", (300, 600)), ("900-100", (100, 900)), ("normal", (400, 400))],
)
def test_parse_weight(text, expected):
    assert parse_weight(text) == expected


@pytest.mark.parametrize("text", ["heavyish", "0", "1001", "100-200-300", ""])
def test_parse_weight_rejects(text):
    with pytest.raises(QueryError):
        parse_weight(text)


def test_parse_width():
    assert parse_width("condensed") == (3, 3)
    assert parse_width("condensed-normal") == (3, 5)
    with pytest.raises(QueryError):
        parse_width("10")


@pytest.mark.parametrize("text,code", [("Cyrl", "Cyrl"), ("cyrl", "Cyrl"), ("Cyrillic", "Cyrl"),
                                       ("devanagari", "Deva"), ("Han", "Hani")])
def test_parse_script(text, code):
    assert parse_script(text) == code


def test_parse_script_unknown():
    with pytest.raises(QueryError):
        parse_script("Klingon")


@pytest.mark.parametrize("text,cp", [("U+20AC", 0x20AC), ("u+1F600", 0x1F600), ("0x41", 0x41),
                                     ("20AC", 0x20AC), ("€", 0x20AC), ("7", 0x37)])
def test_parse_codepoint(text, cp):
    assert parse_codepoint(text) == cp


@pytest.mark.parametrize("text", ["U+110000", "hello", "U+"])
def test_parse_codepoint_rejects(text):
    with pytest.raises(QueryError):
        parse_codepoint(text)


def test_text_codepoints_ignore_whitespace():
    assert text_codepoints("a b\tа\n") == {ord("a"), ord("b"), 0x430}


def test_parse_tag_pads():
    assert parse_tag("cv1") == "cv1 "
    with pytest.raises(QueryError):
        parse_tag("toolong")


def test_is_empty():
    assert FaceQuery().is_empty()
    assert FaceQuery(limit=3).is_empty()
    assert not FaceQuery(italic=False).is_empty()
