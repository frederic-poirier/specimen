"""Build small, valid font files on the fly for tests."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTCollection, TTFont

LATIN_BASIC = list(range(0x20, 0x7F))


def build_font(
    *,
    family: str = "Test Sans",
    style: str = "Regular",
    weight: int = 400,
    width: int = 5,
    italic: bool = False,
    codepoints: Iterable[int] = LATIN_BASIC,
    advance: int | None = None,
    cff: bool = False,
    axes: list[tuple[str, float, float, float, str]] | None = None,
    instances: list[tuple[str, dict[str, float]]] | None = None,
    fixed_pitch_flag: bool = False,
    features: str | None = None,
    color: bool = False,
) -> TTFont:
    """Return an in-memory font.

    ``advance`` fixes every glyph's width (a monospaced font); otherwise
    widths vary with the code point. ``axes`` takes ``(tag, min, default,
    max, name)`` tuples and makes the font variable. ``features`` is
    OpenType feature syntax compiled into GSUB/GPOS; ``color`` adds a
    one-layer COLRv0 table.
    """
    codepoints = sorted(set(codepoints))
    glyph_order = [".notdef"] + [f"uni{cp:04X}" for cp in codepoints]
    cmap = {cp: f"uni{cp:04X}" for cp in codepoints}

    fb = FontBuilder(1000, isTTF=not cff)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)

    def width_of(name: str) -> int:
        if advance is not None:
            return advance
        return 500 + (sum(map(ord, name)) % 7) * 50 if name != ".notdef" else 500

    if cff:
        charstrings = {}
        for name in glyph_order:
            pen = T2CharStringPen(width_of(name), None)
            _box(pen)
            charstrings[name] = pen.getCharString()
        ps_name = _ps_name(family, style)
        fb.setupCFF(ps_name, {"FullName": f"{family} {style}"}, charstrings, {})
    else:
        glyphs = {}
        for name in glyph_order:
            pen = TTGlyphPen(None)
            _box(pen)
            glyphs[name] = pen.glyph()
        fb.setupGlyf(glyphs)

    fb.setupHorizontalMetrics({name: (width_of(name), 50) for name in glyph_order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)

    fs_selection = 0x01 if italic else (0x40 if style == "Regular" else 0)
    fb.setupOS2(
        usWeightClass=weight,
        usWidthClass=width,
        fsSelection=fs_selection,
        achVendID="TEST",
        sTypoAscender=800,
        sTypoDescender=-200,
    )
    fb.setupPost(isFixedPitch=int(fixed_pitch_flag), italicAngle=-12 if italic else 0)
    fb.setupNameTable(
        {
            "familyName": family,
            "styleName": style,
            "uniqueFontIdentifier": f"{family}-{style};test",
            "fullName": f"{family} {style}",
            "psName": _ps_name(family, style),
            "version": "Version 1.000",
        }
    )
    if features:
        fb.addOpenTypeFeatures(features)
    if color:
        first = glyph_order[1]
        fb.setupCPAL([[(1.0, 0.0, 0.0, 1.0)]])
        fb.setupCOLR({first: [(first, 0)]}, version=0)
    if axes:
        fb.setupFvar(
            axes,
            [
                {"stylename": name, "location": location, "postscriptfontname": _ps_name(family, name)}
                for name, location in (instances or [])
            ],
        )
    return fb.font


def write_font(path: Path, font: TTFont, flavor: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    font.flavor = flavor
    font.save(path)
    return path


def write_collection(path: Path, fonts: list[TTFont]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    collection = TTCollection()
    collection.fonts = fonts
    collection.save(path)
    return path


def _box(pen) -> None:
    pen.moveTo((50, 0))
    pen.lineTo((50, 700))
    pen.lineTo((450, 700))
    pen.lineTo((450, 0))
    pen.closePath()


def _ps_name(family: str, style: str) -> str:
    return f"{family}-{style}".replace(" ", "")
