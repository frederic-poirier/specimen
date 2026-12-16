import json
import sqlite3

import pytest
from fontfactory import build_font, write_font

from specimen.cli import main
from specimen.indexer import index_directory
from specimen.languages import (
    UnknownLanguage,
    all_languages,
    coverage_set,
    find_language,
    missing_characters,
    search_languages,
    supported_languages,
)
from specimen.query import FaceQuery, QueryError, parse_language, required_codepoints
from specimen.store import SCHEMA_VERSION, Store

ASCII = set(range(0x20, 0x7F))
FRENCH_EXTRA = {ord(c) for c in "àâæçéèêëîïôœùûüÿÀÂÆÇÉÈÊËÎÏÔŒÙÛÜŸ"}
VIETNAMESE = find_language("vi").codepoints


def test_data_loads_and_is_sorted_by_speakers():
    languages = list(all_languages().values())
    assert len(languages) > 1000
    assert languages[0].id == "en_Latn"
    populations = [lang.population for lang in languages]
    assert populations == sorted(populations, reverse=True)


@pytest.mark.parametrize(
    "text,lang_id",
    [("fr", "fr_Latn"), ("fr_Latn", "fr_Latn"), ("fr-Latn", "fr_Latn"), ("French", "fr_Latn"),
     ("français", "fr_Latn"), ("FRANCAIS", "fr_Latn"), ("pt-BR", "pt_Latn"),
     ("sr-Cyrl", "sr_Cyrl"), ("Tiếng Việt", "vi_Latn"), ("ja", "ja_Jpan")],
)
def test_find_language(text, lang_id):
    assert find_language(text).id == lang_id


def test_find_language_unknown():
    with pytest.raises(UnknownLanguage):
        find_language("not a language")
    with pytest.raises(QueryError):
        parse_language("not a language")


def test_search_languages():
    found = {lang.id for lang in search_languages("serbian")}
    assert {"sr_Latn", "sr_Cyrl"} <= found


def test_exemplars_are_letters_not_spaces():
    french = find_language("fr")
    assert ord("é") in french.codepoints and ord("œ") in french.codepoints
    assert ord(" ") not in french.codepoints
    # Clusters like Yoruba's dotted vowels with tone marks come in as the
    # precomposed letter plus the combining mark.
    yoruba = find_language("yo")
    assert 0x1EB9 in yoruba.codepoints  # ẹ


def test_supported_languages_and_missing():
    latin = coverage_set([(0x20, 0x7E)])
    supported = {lang.id for lang in supported_languages(latin)}
    assert "en_Latn" in supported and "fr_Latn" not in supported

    french_font = frozenset(ASCII | FRENCH_EXTRA)
    assert "fr_Latn" in {lang.id for lang in supported_languages(french_font)}
    missing = missing_characters(find_language("fr"), latin)
    assert ord("é") in missing and ord("a") not in missing


def test_required_codepoints_merges_languages_and_text():
    query = FaceQuery(codepoints={0x20AC}, languages=["fr_Latn"])
    needed = required_codepoints(query)
    assert 0x20AC in needed and ord("ç") in needed


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "fonts"
    write_font(root / "Ascii.ttf", build_font(family="Ascii Only", codepoints=ASCII))
    write_font(root / "French.ttf", build_font(family="Gallic", codepoints=ASCII | FRENCH_EXTRA))
    write_font(root / "Viet.ttf", build_font(family="Saigon", codepoints=ASCII | VIETNAMESE))
    return root


def test_search_by_language(store, library):
    index_directory(store, library, jobs=1)
    families = lambda q: [f.face.family for f in store.search(q)]  # noqa: E731
    assert families(FaceQuery(languages=["fr_Latn"])) == ["Gallic"]
    assert families(FaceQuery(languages=["vi_Latn"])) == ["Saigon"]
    assert families(FaceQuery(languages=["en_Latn"])) == ["Ascii Only", "Gallic", "Saigon"]
    assert families(FaceQuery(languages=["fr_Latn", "vi_Latn"])) == []


def test_cli_languages(capsys, tmp_path, library):
    db = str(tmp_path / "index.db")
    assert main(["--db", db, "index", "-q", str(library)]) == 0
    capsys.readouterr()

    assert main(["--db", db, "list", "--lang", "vi", "--json"]) == 0
    assert [r["family"] for r in json.loads(capsys.readouterr().out)] == ["Saigon"]

    assert main(["--db", db, "languages", "--search", "french", "--json"]) == 0
    rows = {r["id"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["fr_Latn"]["faces"] == 1

    assert main(["--db", db, "languages", "Gallic-Regular", "--json"]) == 0
    ids = [r["id"] for r in json.loads(capsys.readouterr().out)]
    assert "fr_Latn" in ids and "vi_Latn" not in ids

    assert main(["--db", db, "show", "Gallic-Regular", "--lang", "vi"]) == 0
    out = capsys.readouterr().out
    assert "Languages:" in out and "Vietnamese: missing" in out

    assert main(["--db", db, "languages", "--search", "zzzz"]) == 1


def test_old_schema_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    with Store(path):
        pass
    con = sqlite3.connect(path)
    con.executescript(
        "DROP INDEX coverage_face; CREATE INDEX coverage_face ON coverage(face_id);"
        "PRAGMA user_version = 1;"
    )
    con.close()
    with Store(path) as store:
        assert store._db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        columns = [r[2] for r in store._db.execute("PRAGMA index_info(coverage_face)")]
        assert columns == ["face_id", "first"]
