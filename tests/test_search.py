"""Store.search against a small, varied library."""

import pytest
from fontfactory import build_font, write_font

from specimen.indexer import index_directory
from specimen.query import FaceQuery

LATIN = list(range(0x20, 0x7F))
CYRILLIC = list(range(0x410, 0x450))
GREEK = [cp for cp in range(0x391, 0x3CA) if cp != 0x3A2]


@pytest.fixture
def library(store, tmp_path):
    fonts = {
        "Plain-Regular.ttf": build_font(family="Plain"),
        "Plain-BoldItalic.ttf": build_font(family="Plain", style="Bold Italic", weight=700, italic=True),
        "Cyril-Regular.ttf": build_font(family="Cyril", codepoints=LATIN + CYRILLIC),
        "Greco-Light.ttf": build_font(family="Greco", style="Light", weight=300, codepoints=LATIN + GREEK),
        "Narrow-Regular.ttf": build_font(family="Narrow", width=3, advance=500),
        "Flex.ttf": build_font(
            family="Flex",
            axes=[("wght", 100, 400, 900, "Weight"), ("wdth", 75, 100, 100, "Width"),
                  ("slnt", -10, 0, 0, "Slant")],
        ),
        "Shiny.ttf": build_font(
            family="Shiny",
            color=True,
            features="languagesystem DFLT dflt; feature smcp { sub uni0061 by uni0041; } smcp;",
        ),
    }
    for name, font in fonts.items():
        write_font(tmp_path / name, font)
    index_directory(store, tmp_path)
    return store


def families(store, **criteria):
    return sorted({f.face.family for f in store.search(FaceQuery(**criteria))})


def test_no_criteria_returns_everything(library):
    assert len(library.search(FaceQuery())) == 7


def test_name_matches_family_full_and_postscript(library):
    assert families(library, name="bold") == ["Plain"]  # full name "Plain Bold Italic"
    assert families(library, name="PLAIN-BOLD") == ["Plain"]


def test_script(library):
    assert families(library, scripts=["Cyrl"]) == ["Cyril"]
    assert families(library, scripts=["Grek"]) == ["Greco"]
    assert families(library, scripts=["Grek", "Cyrl"]) == []


def test_codepoints_all_required(library):
    assert families(library, codepoints={0x416}) == ["Cyril"]
    assert families(library, codepoints={0x41, 0x3A9}) == ["Greco"]
    assert families(library, codepoints={0x416, 0x3A9}) == []


def test_weight_matches_static_and_variable(library):
    assert families(library, weight=(700, 700)) == ["Flex", "Plain"]
    assert families(library, weight=(250, 350)) == ["Flex", "Greco"]
    assert families(library, weight=(950, 1000)) == []


def test_width_matches_class_and_axis(library):
    # Condensed is class 3, i.e. 75 % on the wdth axis.
    assert families(library, width=(3, 3)) == ["Flex", "Narrow"]
    assert "Flex" not in families(library, width=(7, 9))


def test_italic_includes_slant_axis(library):
    assert families(library, italic=True) == ["Flex", "Plain"]
    upright = library.search(FaceQuery(italic=False))
    assert all(not f.face.italic for f in upright)


def test_flags(library):
    assert families(library, monospace=True) == ["Narrow"]
    assert families(library, variable=True) == ["Flex"]
    assert "Flex" not in families(library, variable=False)
    assert families(library, color=True) == ["Shiny"]


def test_axes_and_features(library):
    assert families(library, axes=["slnt"]) == ["Flex"]
    assert families(library, axes=["opsz"]) == []
    assert families(library, features=["smcp"]) == ["Shiny"]


def test_limit_and_order(library):
    result = library.search(FaceQuery(limit=2))
    assert [f.face.family for f in result] == ["Cyril", "Flex"]


def test_weight_range_is_reported_for_variable_faces(library):
    [flex] = library.search(FaceQuery(name="Flex"))
    assert flex.weight_range == (100, 900)
    [plain] = library.search(FaceQuery(name="Plain-Regular"))
    assert plain.weight_range is None
