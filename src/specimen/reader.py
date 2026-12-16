"""Read face metadata out of a font file with fontTools.

This is the only module that touches fontTools' table objects. Everything
it returns is a plain :class:`~specimen.models.FontFace`.
"""

from __future__ import annotations

from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont

from .coverage import script_coverage, to_ranges
from .formats import sniff_file
from .models import Axis, FontFace, FontFormat, NamedInstance

# name table IDs (OpenType spec, "Name IDs")
NAME_FAMILY = 1
NAME_SUBFAMILY = 2
NAME_FULL = 4
NAME_VERSION = 5
NAME_POSTSCRIPT = 6
NAME_TYPO_FAMILY = 16
NAME_TYPO_SUBFAMILY = 17

FS_SELECTION_ITALIC = 1 << 0
FS_SELECTION_OBLIQUE = 1 << 9
MAC_STYLE_ITALIC = 1 << 1

PANOSE_LATIN_TEXT = 2
PANOSE_MONOSPACED = 9

# Printable ASCII, used to judge whether advance widths are all equal.
_ASCII_PROBE = range(0x21, 0x7F)


class UnsupportedFont(ValueError):
    """The file is not a font format specimen can read."""


def read_faces(path: Path) -> tuple[FontFormat, list[FontFace]]:
    """Return the container format and every face stored in ``path``.

    Raises :class:`UnsupportedFont` for unknown formats; fontTools errors on
    damaged files propagate to the caller.
    """
    fmt = sniff_file(path)
    if fmt is None:
        raise UnsupportedFont("not a recognised font file")

    if fmt is FontFormat.COLLECTION:
        collection = TTCollection(path, lazy=True)
        try:
            return fmt, [face_from_ttfont(font, i) for i, font in enumerate(collection.fonts)]
        finally:
            collection.close()

    font = TTFont(path, lazy=True)
    try:
        return fmt, [face_from_ttfont(font, 0)]
    finally:
        font.close()


def face_from_ttfont(font: TTFont, face_index: int = 0) -> FontFace:
    """Build a :class:`FontFace` from an opened fontTools font."""
    names = _Names(font)
    cmap = font.getBestCmap() or {}
    os2 = font["OS/2"] if "OS/2" in font else None

    family = names.get(NAME_TYPO_FAMILY, NAME_FAMILY) or ""
    subfamily = names.get(NAME_TYPO_SUBFAMILY, NAME_SUBFAMILY) or ""
    full_name = names.get(NAME_FULL) or f"{family} {subfamily}".strip()

    axes, instances = _variations(font, names)

    return FontFace(
        face_index=face_index,
        family=family,
        subfamily=subfamily,
        full_name=full_name,
        postscript_name=names.get(NAME_POSTSCRIPT),
        version=names.get(NAME_VERSION),
        vendor=_vendor(os2),
        weight=os2.usWeightClass if os2 else 400,
        width=os2.usWidthClass if os2 else 5,
        italic=_is_italic(font, os2),
        monospace=_is_monospace(font, os2, cmap),
        glyph_count=font["maxp"].numGlyphs,
        codepoint_count=len(cmap),
        coverage=to_ranges(cmap),
        scripts=script_coverage(cmap),
        axes=axes,
        instances=instances,
    )


class _Names:
    """Lookup in the ``name`` table, preferring English and the first ID that exists."""

    def __init__(self, font: TTFont):
        self._table = font["name"] if "name" in font else None

    def get(self, *name_ids: int) -> str | None:
        if self._table is None:
            return None
        for name_id in name_ids:
            value = self._table.getDebugName(name_id)
            if value:
                return value.strip()
        return None


def _vendor(os2) -> str | None:
    if os2 is None:
        return None
    vendor = os2.achVendID
    if isinstance(vendor, bytes):
        vendor = vendor.decode("latin-1")
    vendor = vendor.strip("\x00 ")
    return vendor or None


def _is_italic(font: TTFont, os2) -> bool:
    if os2 is not None and os2.fsSelection & (FS_SELECTION_ITALIC | FS_SELECTION_OBLIQUE):
        return True
    return bool(font["head"].macStyle & MAC_STYLE_ITALIC)


def _is_monospace(font: TTFont, os2, cmap: dict[int, str]) -> bool:
    """Trust the font's own flags first, then measure the ASCII glyphs.

    ``post.isFixedPitch`` is often missing in otherwise monospaced fonts, so
    when the flags are silent we check whether every printable ASCII glyph
    the font maps has the same advance width.
    """
    if "post" in font and font["post"].isFixedPitch:
        return True
    if os2 is not None:
        panose = getattr(os2, "panose", None)
        if panose and panose.bFamilyType == PANOSE_LATIN_TEXT and panose.bProportion == PANOSE_MONOSPACED:
            return True
    if "hmtx" not in font:
        return False

    metrics = font["hmtx"].metrics
    glyphs = [cmap[cp] for cp in _ASCII_PROBE if cp in cmap]
    if len(glyphs) < len(_ASCII_PROBE) // 2:
        return False
    widths = {metrics[g][0] for g in glyphs if g in metrics and metrics[g][0] > 0}
    return len(widths) == 1


def _variations(font: TTFont, names: _Names) -> tuple[list[Axis], list[NamedInstance]]:
    if "fvar" not in font:
        return [], []
    fvar = font["fvar"]
    axes = [
        Axis(
            tag=a.axisTag,
            name=names.get(a.axisNameID) or a.axisTag,
            minimum=a.minValue,
            default=a.defaultValue,
            maximum=a.maxValue,
        )
        for a in fvar.axes
    ]
    instances = [
        NamedInstance(
            name=names.get(inst.subfamilyNameID) or "",
            postscript_name=(
                names.get(inst.postscriptNameID)
                if inst.postscriptNameID not in (None, 0xFFFF)
                else None
            ),
            coordinates=dict(inst.coordinates),
        )
        for inst in fvar.instances
    ]
    return axes, instances
