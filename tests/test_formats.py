from pathlib import Path

from specimen.formats import has_font_extension, sniff
from specimen.models import FontFormat


def test_sniff_known_magic():
    assert sniff(b"\x00\x01\x00\x00rest") is FontFormat.TRUETYPE
    assert sniff(b"OTTO") is FontFormat.OPENTYPE_CFF
    assert sniff(b"ttcf") is FontFormat.COLLECTION
    assert sniff(b"wOFF") is FontFormat.WOFF
    assert sniff(b"wOF2") is FontFormat.WOFF2


def test_sniff_unknown():
    assert sniff(b"%PDF") is None
    assert sniff(b"") is None


def test_extensions_are_case_insensitive():
    assert has_font_extension(Path("A.TTF"))
    assert has_font_extension(Path("a.woff2"))
    assert not has_font_extension(Path("a.pfb"))
