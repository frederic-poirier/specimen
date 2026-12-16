"""Plain data records shared by the reader, the store and the CLI.

Nothing here knows about fontTools or SQLite: the reader produces these
records, the store persists them, and everything else consumes them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class FontFormat(str, Enum):
    """Container format, detected from the file's magic bytes."""

    TRUETYPE = "ttf"
    OPENTYPE_CFF = "otf"
    COLLECTION = "ttc"
    WOFF = "woff"
    WOFF2 = "woff2"


@dataclass(frozen=True)
class Axis:
    """One axis of a variable font (from the ``fvar`` table)."""

    tag: str
    name: str
    minimum: float
    default: float
    maximum: float


@dataclass(frozen=True)
class NamedInstance:
    """A predefined position in a variable font's design space."""

    name: str
    postscript_name: str | None
    coordinates: dict[str, float]


@dataclass(frozen=True)
class ScriptCoverage:
    """How much of a Unicode script a face covers.

    ``ratio`` is ``count`` divided by the number of characters Unicode assigns
    to the script, so 1.0 means every assigned character has a glyph. Few
    fonts come close for large scripts, so ``supported`` says whether the face
    covers the script's basic letters (see :mod:`specimen.coverage`).
    """

    script: str  # ISO 15924 code, e.g. "Latn"
    count: int
    ratio: float
    supported: bool = False


@dataclass
class FontFace:
    """Metadata of a single face.

    A plain font file holds one face; a collection (TTC/OTC) holds several,
    told apart by ``face_index``.
    """

    face_index: int
    family: str
    subfamily: str
    full_name: str
    postscript_name: str | None
    version: str | None
    vendor: str | None
    weight: int
    width: int
    italic: bool
    monospace: bool
    glyph_count: int
    codepoint_count: int
    color_formats: list[str] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    coverage: list[tuple[int, int]] = field(default_factory=list)
    scripts: list[ScriptCoverage] = field(default_factory=list)
    axes: list[Axis] = field(default_factory=list)
    instances: list[NamedInstance] = field(default_factory=list)

    @property
    def is_variable(self) -> bool:
        return bool(self.axes)


@dataclass
class FontFile:
    """A font file on disk and the faces read from it.

    When the file could not be parsed, ``faces`` is empty and ``error`` says
    why. Failed files are still recorded so that an unchanged broken file is
    not re-read on every run.
    """

    path: str
    size: int
    mtime_ns: int
    sha256: str
    format: FontFormat | None
    faces: list[FontFace] = field(default_factory=list)
    error: str | None = None
