import shutil

import pytest
from fontfactory import build_font, write_font

from specimen.cli import main
from specimen.families import _covers, _without_private_use, find_duplicates, summarize_families
from specimen.indexer import index_directory

LATIN = list(range(0x20, 0x7F))
WGHT = [("wght", 100, 400, 900, "Weight")]


@pytest.fixture
def library(store, tmp_path):
    write_font(tmp_path / "static" / "Sans-Regular.ttf", build_font(family="Sans"))
    write_font(tmp_path / "static" / "Sans-Bold.ttf", build_font(family="Sans", style="Bold", weight=700))
    write_font(
        tmp_path / "static" / "Sans-Italic.ttf",
        build_font(family="Sans", style="Italic", italic=True),
    )
    # A variable upright with more characters than the statics.
    write_font(tmp_path / "var" / "Sans[wght].ttf", build_font(family="Sans", axes=WGHT,
                                                               codepoints=LATIN + [0xE9]))
    # Same file twice.
    write_font(tmp_path / "a" / "Mono.ttf", build_font(family="Mono", advance=600))
    shutil.copy(tmp_path / "a" / "Mono.ttf", tmp_path / "b-copy.ttf")
    # Same PostScript name, different content (another version).
    write_font(tmp_path / "old" / "Serif.ttf", build_font(family="Serif", codepoints=LATIN[:40]))
    write_font(tmp_path / "new" / "Serif.ttf", build_font(family="Serif"))
    index_directory(store, tmp_path)
    return store


def test_family_summary(library):
    by_name = {s.name: s for s in summarize_families(library)}
    sans = by_name["Sans"]
    assert (sans.faces, sans.files) == (4, 4)
    assert sans.weights == [400, 700]
    assert sans.weight_range == (100, 900)
    assert sans.weight_span == (100, 900)
    assert sans.upright and sans.italic
    assert sans.variable_faces == 1
    assert sans.formats == ["ttf"]
    assert sans.scripts == ["Latn"]
    assert [s.name for s in summarize_families(library, "ser")] == ["Serif"]


def test_same_file_twice(library, tmp_path):
    report = find_duplicates(library)
    assert [sorted(d.paths) for d in report.same_files] == [
        [str(tmp_path / "a" / "Mono.ttf"), str(tmp_path / "b-copy.ttf")]
    ]


def test_same_postscript_name_with_other_content(library):
    names = {d.postscript_name: d for d in find_duplicates(library).same_names}
    assert "Serif-Regular" in names
    assert len(names["Serif-Regular"].faces) == 2
    assert "Mono-Regular" not in names  # identical copies are reported as same files only


def test_statics_covered_by_variable(library):
    covered = {(c.static.face.full_name, c.variable.path.endswith("Sans[wght].ttf"))
               for c in find_duplicates(library).covered}
    # The italic has no variable italic sibling; the uprights are covered.
    assert covered == {("Sans Regular", True), ("Sans Bold", True)}


def test_static_with_extra_characters_is_not_covered(store, tmp_path):
    write_font(tmp_path / "S.ttf", build_font(family="X", codepoints=LATIN + [0x416]))
    write_font(tmp_path / "V.ttf", build_font(family="X", axes=WGHT))
    index_directory(store, tmp_path)
    assert find_duplicates(store).covered == []


def test_covers():
    assert _covers([(0, 10), (20, 30)], [(2, 5), (20, 30)])
    assert not _covers([(0, 10)], [(5, 11)])
    assert not _covers([(0, 10), (12, 20)], [(9, 13)])
    assert _covers([(0, 10)], [])


def test_without_private_use():
    assert _without_private_use([(0x41, 0x5A), (0xDFFF, 0xE005), (0xF8FE, 0xF900)]) == [
        (0x41, 0x5A), (0xDFFF, 0xDFFF), (0xF900, 0xF900)
    ]


def test_cli(capsys, tmp_path, library):
    db = str(tmp_path / "cli.db")
    main(["--db", db, "index", "-q", "-j", "1", str(tmp_path)])
    capsys.readouterr()
    assert main(["--db", db, "families"]) == 0
    out = capsys.readouterr().out
    assert "Sans" in out and "Thin-Black" in out and "mixed" in out
    assert main(["--db", db, "duplicates"]) == 0
    out = capsys.readouterr().out
    assert "Same file at several paths (1)" in out
    assert "Serif-Regular" in out
    assert "Static faces a variable face can replace (2)" in out
