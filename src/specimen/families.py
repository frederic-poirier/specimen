"""Families and duplicates: views across faces rather than of one face.

A *family* here is every face sharing a typographic family name, whatever
file or folder it came from. The duplicate report looks for three things:

* the same file stored at several paths (same SHA-256);
* one PostScript name carried by different files, usually two versions of
  the same font installed side by side;
* static faces that a variable face of the same family can already produce,
  e.g. ``Inter Bold`` next to ``Inter[wght]``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .models import FontFormat
from .store import IndexedFace, Store


@dataclass
class FamilySummary:
    name: str
    faces: int = 0
    files: int = 0
    weights: list[int] = field(default_factory=list)  # static weights
    weight_range: tuple[float, float] | None = None   # union of wght axes
    upright: bool = False
    italic: bool = False
    variable_faces: int = 0
    formats: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)  # supported by at least one face

    @property
    def weight_span(self) -> tuple[float, float]:
        values = list(self.weights)
        if self.weight_range:
            values += list(self.weight_range)
        return (min(values), max(values)) if values else (0, 0)


@dataclass
class SameFile:
    sha256: str
    paths: list[str]


@dataclass
class SameName:
    postscript_name: str
    faces: list[IndexedFace]


@dataclass
class CoveredStatic:
    static: IndexedFace
    variable: IndexedFace


@dataclass
class DuplicateReport:
    same_files: list[SameFile]
    same_names: list[SameName]
    covered: list[CoveredStatic]

    @property
    def empty(self) -> bool:
        return not (self.same_files or self.same_names or self.covered)


def summarize_families(store: Store, name: str | None = None) -> list[FamilySummary]:
    """One summary per family, sorted by name."""
    faces = store.faces(family=name)
    scripts = store.supported_scripts_by_face()
    files_by_family: dict[str, set[str]] = defaultdict(set)
    summaries: dict[str, FamilySummary] = {}

    for f in faces:
        key = f.face.family.casefold()
        s = summaries.setdefault(key, FamilySummary(name=f.face.family))
        s.faces += 1
        files_by_family[key].add(f.path)
        if f.face.italic:
            s.italic = True
        else:
            s.upright = True
        if f.is_variable:
            s.variable_faces += 1
        if f.weight_range:
            low, high = f.weight_range
            s.weight_range = (
                (min(low, s.weight_range[0]), max(high, s.weight_range[1]))
                if s.weight_range
                else (low, high)
            )
        elif f.face.weight not in s.weights:
            s.weights.append(f.face.weight)
        fmt = f.format.value if isinstance(f.format, FontFormat) else "?"
        if fmt not in s.formats:
            s.formats.append(fmt)
        for code in scripts.get(f.id, ()):
            if code not in s.scripts:
                s.scripts.append(code)

    for key, s in summaries.items():
        s.files = len(files_by_family[key])
        s.weights.sort()
        s.formats.sort()
    return sorted(summaries.values(), key=lambda s: s.name.casefold())


def find_duplicates(store: Store) -> DuplicateReport:
    faces = store.faces()
    return DuplicateReport(
        same_files=[SameFile(sha, paths) for sha, paths in store.files_sharing_content()],
        same_names=_same_postscript_names(store, faces),
        covered=_covered_statics(faces, store),
    )


def _same_postscript_names(store: Store, faces: list[IndexedFace]) -> list[SameName]:
    """Faces sharing a PostScript name but not the same file content."""
    hashes = store.file_hashes()
    groups: dict[str, list[IndexedFace]] = defaultdict(list)
    for f in faces:
        if f.face.postscript_name:
            groups[f.face.postscript_name].append(f)
    result = []
    for ps_name, group in sorted(groups.items()):
        if len({hashes[f.path] for f in group}) > 1:
            result.append(SameName(ps_name, sorted(group, key=lambda f: f.path)))
    return result


def _covered_statics(faces: list[IndexedFace], store: Store) -> list[CoveredStatic]:
    """Static faces whose weight and slope a variable sibling can produce.

    Only the weight axis is considered: a static face at weight 700 is
    covered by a variable face of the same family and slope whose ``wght``
    axis reaches 700. The variable face must also map every character the
    static one does, so dropping the static face loses nothing. Private Use
    Area code points are left out of that check: they hold vendor-specific
    glyphs (logos, alternates) rather than text.
    """
    variables: dict[tuple[str, bool], list[IndexedFace]] = defaultdict(list)
    for f in faces:
        if f.weight_range:
            variables[(f.face.family.casefold(), f.face.italic)].append(f)
    if not variables:
        return []

    coverage_cache: dict[int, list[tuple[int, int]]] = {}

    def coverage(face: IndexedFace) -> list[tuple[int, int]]:
        if face.id not in coverage_cache:
            coverage_cache[face.id] = store.coverage(face.id)
        return coverage_cache[face.id]

    result = []
    for f in faces:
        if f.is_variable:
            continue
        for v in variables.get((f.face.family.casefold(), f.face.italic), ()):
            low, high = v.weight_range
            if low <= f.face.weight <= high and _covers(coverage(v), _without_private_use(coverage(f))):
                result.append(CoveredStatic(f, v))
                break
    return result


_PRIVATE_USE = [(0xE000, 0xF8FF), (0xF0000, 0x10FFFF)]


def _without_private_use(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Cut the Private Use Areas out of a sorted range list."""
    result = []
    for first, last in ranges:
        pieces = [(first, last)]
        for pua_first, pua_last in _PRIVATE_USE:
            next_pieces = []
            for a, b in pieces:
                if b < pua_first or a > pua_last:
                    next_pieces.append((a, b))
                    continue
                if a < pua_first:
                    next_pieces.append((a, pua_first - 1))
                if b > pua_last:
                    next_pieces.append((pua_last + 1, b))
            pieces = next_pieces
        result.extend(pieces)
    return result


def _covers(outer: list[tuple[int, int]], inner: list[tuple[int, int]]) -> bool:
    """True if every range of ``inner`` lies within the union of ``outer``.

    Both lists are sorted and their ranges don't touch, as
    :func:`specimen.coverage.to_ranges` produces them.
    """
    i = 0
    for first, last in inner:
        while i < len(outer) and outer[i][1] < first:
            i += 1
        if i == len(outer) or outer[i][0] > first or outer[i][1] < last:
            return False
    return True
