import base64
import io
import re
from html.parser import HTMLParser

import pytest
from fontfactory import build_font, write_font
from fontTools.ttLib import TTFont

from specimen.cli import main
from specimen.indexer import index_directory
from specimen.models import FontFace, ScriptCoverage
from specimen.page import gather, render
from specimen.page.samples import PANGRAMS, page_characters, samples_for
from specimen.page.subset import SubsetRequest, subset_face
from specimen.query import FaceQuery

LATIN = list(range(0x20, 0x7F)) + list(range(0xC0, 0x180))
CYRILLIC = list(range(0x400, 0x460))


def face_with(scripts, coverage=((0x41, 0x5A),)):
    return FontFace(
        face_index=0, family="F", subfamily="Regular", full_name="F", postscript_name="F",
        version=None, vendor=None, weight=400, width=5, italic=False, monospace=False,
        glyph_count=1, codepoint_count=1, coverage=list(coverage),
        scripts=[ScriptCoverage(code, 100, 0.5, supported) for code, supported in scripts],
    )


def test_samples_follow_supported_scripts():
    face = face_with([("Latn", True), ("Cyrl", True), ("Grek", False)])
    assert samples_for(face) == [("Latn", PANGRAMS["Latn"]), ("Cyrl", PANGRAMS["Cyrl"])]


def test_japanese_shows_kana_not_chinese():
    face = face_with([("Hani", True), ("Hira", True), ("Kana", True), ("Latn", True)])
    assert [s for s, _ in samples_for(face)] == ["Hira", "Latn"]


def test_script_without_pangram_shows_its_letters():
    [(script, text)] = samples_for(face_with([("Geor", True)]))
    assert script == "Geor" and text.startswith("ა")


def test_symbol_font_shows_what_it_maps():
    face = face_with([], coverage=[(0x2600, 0x2605)])
    assert samples_for(face) == [("Zyyy", "☀ ☁ ☂ ☃ ☄ ★")]


def test_page_characters_include_basic_letters_and_extra_text():
    face = face_with([("Cyrl", True)])
    chars = page_characters(face, [("Cyrl", "Жж")], extra_text="Ω")
    assert {ord("Ж"), ord("Ω"), ord("0"), 0x430, 0x44F} <= chars


def test_subset_keeps_requested_characters_and_variations(tmp_path):
    font = build_font(codepoints=LATIN, axes=[("wght", 100, 400, 900, "Weight")])
    path = write_font(tmp_path / "v.ttf", font)
    result = subset_face(SubsetRequest(1, str(path), 0, frozenset(map(ord, "Abc"))))
    assert result.error is None
    data = base64.b64decode(result.data_url.split(",", 1)[1])
    subset = TTFont(io.BytesIO(data))
    assert subset.flavor == "woff2"
    assert set(subset.getBestCmap()) == set(map(ord, "Abc"))
    assert "fvar" in subset


def test_subset_reports_errors(tmp_path):
    result = subset_face(SubsetRequest(7, str(tmp_path / "missing.ttf"), 0, frozenset({65})))
    assert result.data_url is None and result.face_id == 7 and "Error" in result.error


@pytest.fixture
def library(store, tmp_path):
    write_font(tmp_path / "A-Regular.ttf", build_font(family="Alpha", codepoints=LATIN + CYRILLIC))
    write_font(tmp_path / "A-Bold.ttf", build_font(family="Alpha", style="Bold", weight=700, codepoints=LATIN))
    write_font(
        tmp_path / "Flex.ttf",
        build_font(
            family="Flex",
            codepoints=LATIN,
            axes=[("wght", 100, 400, 900, "Weight")],
            instances=[("Black", {"wght": 900})],
            features="languagesystem DFLT dflt; feature smcp { sub uni0061 by uni0041; } smcp;",
        ),
    )
    index_directory(store, tmp_path)
    return store


class _Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def parse(html):
    collector = _Collector()
    collector.feed(html)
    return collector.tags


def test_gather_groups_faces_by_family(library):
    page = gather(library, FaceQuery(), title="T")
    assert [f.name for f in page.families] == ["Alpha", "Flex"]
    alpha, flex = page.families
    assert [f.style for f in alpha.faces] == ["Regular", "Bold"]
    assert alpha.scripts == ["Latn", "Cyrl"]
    assert flex.features == ["smcp"] and flex.is_variable
    assert all(face.data_url for family in page.families for face in family.faces)


def test_render_is_one_self_contained_page(library):
    html = render(gather(library, FaceQuery(), title="My <fonts>"))
    tags = parse(html)
    assert "<title>My &lt;fonts&gt;</title>" in html
    assert html.count("@font-face") == 3
    assert "url(\"http" not in html and "src=" not in html  # nothing loaded from outside
    sections = [a for t, a in tags if t == "section"]
    assert [s["data-name"] for s in sections] == ["alpha", "flex"]
    sliders = [a for t, a in tags if t == "input" and a.get("type") == "range" and "data-tag" in a]
    assert sliders == [{"type": "range", "data-tag": "wght", "min": "100", "max": "900",
                        "value": "400", "step": "1", "title": "Weight"}]
    assert [a["data-tag"] for t, a in tags if t == "input" and a.get("type") == "checkbox"] == ["smcp"]
    assert re.search(r'data-coords=\'\{&quot;wght&quot;: 900', html)


def test_page_cli(capsys, tmp_path):
    fonts = tmp_path / "fonts"
    write_font(fonts / "A.ttf", build_font(family="Alpha"))
    write_font(fonts / "B.ttf", build_font(family="Beta", advance=600))
    db = str(tmp_path / "i.db")
    assert main(["--db", db, "index", "-q", str(fonts)]) == 0
    out = tmp_path / "mono.html"
    assert main(["--db", db, "page", "--mono", "-j", "1", "-o", str(out), "--title", "Mono"]) == 0
    html = out.read_text()
    assert "Beta" in html and "Alpha" not in html
    assert main(["--db", db, "page", "--script", "Arab", "-o", str(tmp_path / "none.html")]) == 1
