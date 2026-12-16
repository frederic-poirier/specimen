"""What a specimen page shows, gathered from the index before rendering."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from ..models import Axis, NamedInstance
from ..query import FaceQuery
from ..store import IndexedFace, Store
from .samples import page_characters, samples_for
from .subset import SubsetRequest, SubsetResult, subset_face

ProgressCallback = Callable[[int, int], None]

# Features worth a switch on the page: the ones a designer turns on by choice.
# Required shaping features (ccmp, locl, mark, init, rlig...) stay on silently.
TOGGLE_FEATURES = (
    "liga", "dlig", "hlig", "calt", "smcp", "c2sc", "pcap", "c2pc", "unic", "titl",
    "case", "onum", "lnum", "pnum", "tnum", "zero", "frac", "afrc", "sups", "subs",
    "ordn", "sinf", "salt", "swsh", "cswh", "nalt", "ornm", "hist",
)
TOGGLE_FEATURES += tuple(f"ss{i:02d}" for i in range(1, 21))
TOGGLE_FEATURES += tuple(f"cv{i:02d}" for i in range(1, 100))
_ON_BY_DEFAULT = {"liga", "calt"}


@dataclass
class FaceCard:
    id: int
    style: str
    full_name: str
    postscript_name: str | None
    weight: int
    italic: bool
    samples: list[tuple[str, str]]
    axes: list[Axis]
    instances: list[NamedInstance]
    codepoint_count: int
    glyph_count: int
    color_formats: list[str]
    path: str
    data_url: str | None = None
    error: str | None = None

    @property
    def css_family(self) -> str:
        return f"sp{self.id}"


@dataclass
class FamilyCard:
    name: str
    vendor: str | None
    faces: list[FaceCard] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    features: list[str] = field(default_factory=list)

    @property
    def anchor(self) -> str:
        return "f-" + "".join(c if c.isalnum() else "-" for c in self.name.lower()).strip("-")

    @property
    def is_variable(self) -> bool:
        return any(face.axes for face in self.faces)

    @property
    def is_color(self) -> bool:
        return any(face.color_formats for face in self.faces)


@dataclass
class Page:
    title: str
    families: list[FamilyCard]

    @property
    def face_count(self) -> int:
        return sum(len(f.faces) for f in self.families)


def gather(
    store: Store,
    query: FaceQuery,
    *,
    title: str = "Specimen",
    text: str = "",
    jobs: int = 1,
    progress: ProgressCallback | None = None,
) -> Page:
    """Load the matching faces, pick their samples and embed their subsets."""
    families: dict[str, FamilyCard] = {}
    requests: list[SubsetRequest] = []
    cards: dict[int, FaceCard] = {}

    for summary in store.search(query):
        indexed = store.face(summary.id)
        assert indexed is not None
        card = _face_card(indexed)
        cards[card.id] = card
        family = families.setdefault(
            indexed.face.family.casefold(),
            FamilyCard(name=indexed.face.family, vendor=indexed.face.vendor),
        )
        family.faces.append(card)
        _merge_family_details(family, indexed)
        requests.append(
            SubsetRequest(
                face_id=card.id,
                path=indexed.path,
                face_index=indexed.face.face_index,
                codepoints=frozenset(page_characters(indexed.face, card.samples, text)),
            )
        )

    for result in _run_subsets(requests, jobs, progress):
        cards[result.face_id].data_url = result.data_url
        cards[result.face_id].error = result.error

    ordered = sorted(families.values(), key=lambda f: f.name.casefold())
    return Page(title=title, families=ordered)


def _face_card(indexed: IndexedFace) -> FaceCard:
    face = indexed.face
    return FaceCard(
        id=indexed.id,
        style=face.subfamily or "Regular",
        full_name=face.full_name,
        postscript_name=face.postscript_name,
        weight=face.weight,
        italic=face.italic,
        samples=samples_for(face),
        axes=face.axes,
        instances=face.instances,
        codepoint_count=face.codepoint_count,
        glyph_count=face.glyph_count,
        color_formats=face.color_formats,
        path=indexed.path,
    )


def _merge_family_details(family: FamilyCard, indexed: IndexedFace) -> None:
    for s in indexed.face.scripts:
        if s.supported and s.script not in family.scripts:
            family.scripts.append(s.script)
    toggles = [t for t in indexed.face.features if t in TOGGLE_FEATURES]
    family.features = sorted(set(family.features) | set(toggles), key=TOGGLE_FEATURES.index)


def features_on_by_default(tags: Iterable[str]) -> set[str]:
    return {t for t in tags if t in _ON_BY_DEFAULT}


def _run_subsets(
    requests: list[SubsetRequest], jobs: int, progress: ProgressCallback | None
) -> Iterable[SubsetResult]:
    if jobs <= 1 or len(requests) < 2:
        results = map(subset_face, requests)
        pool = None
    else:
        pool = ProcessPoolExecutor(max_workers=jobs)
        results = pool.map(subset_face, requests, chunksize=4)
    try:
        for done, result in enumerate(results, start=1):
            if progress:
                progress(done, len(requests))
            yield result
    finally:
        if pool:
            pool.shutdown()
