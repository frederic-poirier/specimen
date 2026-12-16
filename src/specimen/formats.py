"""Recognise font files by extension and by their leading bytes."""

from __future__ import annotations

from pathlib import Path

from .models import FontFormat

# Extensions worth opening at all. The real format is decided by sniff(),
# so a mislabelled file is still read correctly.
FONT_EXTENSIONS = frozenset({".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2"})

_MAGIC: dict[bytes, FontFormat] = {
    b"\x00\x01\x00\x00": FontFormat.TRUETYPE,
    b"true": FontFormat.TRUETYPE,  # legacy Apple TrueType
    b"OTTO": FontFormat.OPENTYPE_CFF,
    b"ttcf": FontFormat.COLLECTION,
    b"wOFF": FontFormat.WOFF,
    b"wOF2": FontFormat.WOFF2,
}


def has_font_extension(path: Path) -> bool:
    return path.suffix.lower() in FONT_EXTENSIONS


def sniff(header: bytes) -> FontFormat | None:
    """Return the container format for the first bytes of a file, if known."""
    return _MAGIC.get(header[:4])


def sniff_file(path: Path) -> FontFormat | None:
    with open(path, "rb") as fh:
        return sniff(fh.read(4))
