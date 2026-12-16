"""Search criteria for faces, and how they translate to SQL.

:class:`FaceQuery` is a plain description of what to look for. Parsing
helpers turn command-line strings ("300-500", "U+20AC", "Cyrillic") into its
fields, and :func:`where_clause` turns it into a SQL condition over the
``faces`` table that :meth:`specimen.store.Store.search` runs.

Variable fonts match on their design space, not only their default
instance: a weight query of 700 finds a font whose ``wght`` axis runs from
100 to 900, and an italic query finds fonts with an ``ital`` or ``slnt``
axis.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from fontTools.unicodedata import script_code, script_name

from .languages import UnknownLanguage, all_languages, find_language
from .models import WEIGHT_NAMES, WIDTH_NAMES

# usWidthClass -> the wdth axis value it stands for (OpenType spec, OS/2).
WIDTH_CLASS_PERCENT = {1: 50, 2: 62.5, 3: 75, 4: 87.5, 5: 100, 6: 112.5, 7: 125, 8: 150, 9: 200}


class QueryError(ValueError):
    """A search term could not be understood."""


@dataclass
class FaceQuery:
    name: str | None = None
    scripts: list[str] = field(default_factory=list)
    codepoints: set[int] = field(default_factory=set)
    languages: list[str] = field(default_factory=list)
    weight: tuple[int, int] | None = None
    width: tuple[int, int] | None = None
    italic: bool | None = None
    monospace: bool | None = None
    variable: bool | None = None
    color: bool | None = None
    axes: list[str] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    limit: int | None = None

    def is_empty(self) -> bool:
        return self == FaceQuery(limit=self.limit)


# -- parsing ---------------------------------------------------------------

_RANGE = re.compile(r"^\s*([^-\s]+)\s*(?:-\s*([^-\s]+))?\s*$")


def parse_weight(text: str) -> tuple[int, int]:
    """``"700"``, ``"bold"``, ``"300-500"`` or ``"light-semibold"``."""
    return _parse_range(text, _weight_value, "weight")


def parse_width(text: str) -> tuple[int, int]:
    """Width class 1-9 or a name such as ``"condensed"``, optionally a range."""
    return _parse_range(text, _width_value, "width")


def parse_script(text: str) -> str:
    """ISO 15924 code (``Cyrl``) or English name (``Cyrillic``)."""
    candidate = text.strip()
    if len(candidate) == 4:
        code = candidate.title()
        if script_name(code, default=None):
            return code
    code = script_code(candidate.replace("_", " "), default=None)
    if code is None:
        raise QueryError(f"unknown script {text!r}")
    return code


def parse_language(text: str) -> str:
    """A language id (``fr_Latn``), code (``fr``, ``pt-BR``) or name (``French``)."""
    try:
        return find_language(text.strip()).id
    except UnknownLanguage:
        raise QueryError(f"unknown language {text!r}") from None


def required_codepoints(query: FaceQuery) -> set[int]:
    """Every character the query needs: explicit ones plus its languages'."""
    needed = set(query.codepoints)
    for lang_id in query.languages:
        needed |= all_languages()[lang_id].codepoints
    return needed


def parse_codepoint(text: str) -> int:
    """``U+20AC``, ``0x20AC``, ``20AC`` or a single character."""
    t = text.strip()
    if len(t) == 1:
        return ord(t)
    m = re.fullmatch(r"(?:[Uu]\+|0[xX])?([0-9A-Fa-f]{1,6})", t)
    if not m or int(m.group(1), 16) > 0x10FFFF:
        raise QueryError(f"not a code point: {text!r}")
    return int(m.group(1), 16)


def text_codepoints(text: str) -> set[int]:
    """The characters needed to set ``text``; whitespace and controls aside."""
    return {ord(c) for c in text if not c.isspace() and ord(c) >= 0x20}


def parse_tag(text: str) -> str:
    """An OpenType tag: up to four characters, padded with spaces."""
    if not 1 <= len(text) <= 4 or not text.isascii():
        raise QueryError(f"not an OpenType tag: {text!r}")
    return text.ljust(4)


def _weight_value(token: str) -> int:
    if token.isdigit():
        value = int(token)
        if 1 <= value <= 1000:
            return value
    names = {name.lower(): value for value, name in WEIGHT_NAMES.items()}
    names.update({"normal": 400, "book": 400, "heavy": 900, "hairline": 100})
    if token.lower() in names:
        return names[token.lower()]
    raise QueryError(f"not a weight: {token!r}")


def _width_value(token: str) -> int:
    if token.isdigit() and 1 <= int(token) <= 9:
        return int(token)
    names = {name.lower(): value for value, name in WIDTH_NAMES.items()}
    if token.lower() in names:
        return names[token.lower()]
    raise QueryError(f"not a width: {token!r}")


def _parse_range(text: str, convert, what: str) -> tuple[int, int]:
    m = _RANGE.match(text)
    if not m:
        raise QueryError(f"not a {what}: {text!r}")
    low = convert(m.group(1))
    high = convert(m.group(2)) if m.group(2) else low
    return (low, high) if low <= high else (high, low)


# -- SQL -------------------------------------------------------------------


def where_clause(query: FaceQuery) -> tuple[str, list[object]]:
    """A condition on ``faces`` (and its child tables) and its parameters."""
    parts: list[str] = []
    params: list[object] = []

    if query.name:
        like = f"%{escape_like(query.name)}%"
        parts.append(
            "(faces.family LIKE ? ESCAPE '\\' OR faces.full_name LIKE ? ESCAPE '\\'"
            " OR faces.postscript_name LIKE ? ESCAPE '\\')"
        )
        params += [like, like, like]

    for code in query.scripts:
        parts.append(
            "EXISTS (SELECT 1 FROM scripts s WHERE s.face_id = faces.id"
            " AND s.script = ? AND s.supported)"
        )
        params.append(code)

    needed = required_codepoints(query)
    if needed:
        # One JSON array parameter rather than a condition per character: a
        # language like Japanese needs over two thousand.
        parts.append(
            "NOT EXISTS (SELECT 1 FROM json_each(?) needed WHERE COALESCE(("
            # Ranges of a face never overlap: only the last one starting at
            # or before the code point can contain it.
            "SELECT c.last FROM coverage c WHERE c.face_id = faces.id"
            " AND c.first <= needed.value ORDER BY c.first DESC LIMIT 1), -1) < needed.value)"
        )
        params.append(json.dumps(sorted(needed)))

    if query.weight:
        low, high = query.weight
        parts.append(
            "(faces.weight BETWEEN ? AND ? OR EXISTS (SELECT 1 FROM axes a"
            " WHERE a.face_id = faces.id AND a.tag = 'wght' AND a.minimum <= ? AND a.maximum >= ?))"
        )
        params += [low, high, high, low]

    if query.width:
        low, high = query.width
        parts.append(
            "(faces.width BETWEEN ? AND ? OR EXISTS (SELECT 1 FROM axes a"
            " WHERE a.face_id = faces.id AND a.tag = 'wdth' AND a.minimum <= ? AND a.maximum >= ?))"
        )
        params += [low, high, WIDTH_CLASS_PERCENT[high], WIDTH_CLASS_PERCENT[low]]

    if query.italic is not None:
        slanted_axis = (
            "EXISTS (SELECT 1 FROM axes a WHERE a.face_id = faces.id AND"
            " ((a.tag = 'ital' AND a.maximum > 0) OR (a.tag = 'slnt' AND a.minimum < 0)))"
        )
        if query.italic:
            parts.append(f"(faces.italic OR {slanted_axis})")
        else:
            # Upright: the default instance is upright (a slnt/ital axis can still
            # reach other styles, but the face's own default is what you get).
            parts.append("NOT faces.italic")

    for column, wanted in (
        ("faces.monospace", query.monospace),
        ("faces.is_variable", query.variable),
        ("faces.color_formats != ''", query.color),
    ):
        if wanted is not None:
            parts.append(column if wanted else f"NOT ({column})")

    for tag in query.axes:
        parts.append("EXISTS (SELECT 1 FROM axes a WHERE a.face_id = faces.id AND a.tag = ?)")
        params.append(tag)

    for tag in query.features:
        parts.append("EXISTS (SELECT 1 FROM features f WHERE f.face_id = faces.id AND f.tag = ?)")
        params.append(tag)

    return (" AND ".join(parts) if parts else "1"), params


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
