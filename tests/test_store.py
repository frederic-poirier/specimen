import pytest
from fontfactory import build_font, write_font

from specimen.models import FontFile, FontFormat
from specimen.reader import read_faces
from specimen.store import SCHEMA_VERSION, Store


def make_record(tmp_path, name="a.ttf", **font_args) -> FontFile:
    path = write_font(tmp_path / name, build_font(**font_args))
    fmt, faces = read_faces(path)
    return FontFile(path=str(path), size=1, mtime_ns=1, sha256="x" + name, format=fmt, faces=faces)


def test_round_trip_keeps_details(store, tmp_path):
    record = make_record(
        tmp_path,
        axes=[("wght", 100, 400, 900, "Weight")],
        instances=[("Bold", {"wght": 700})],
        color=True,
        features="languagesystem DFLT dflt; feature liga { sub uni0066 uni0069 by uni0041; } liga;",
    )
    with store.transaction():
        store.save_file(record)
    [summary] = store.faces()
    assert summary.is_variable
    assert summary.face.coverage == []  # summaries skip details

    full = store.face(summary.id)
    original = record.faces[0]
    assert full.face.coverage == original.coverage
    assert full.face.scripts == original.scripts
    assert full.face.axes == original.axes
    assert full.face.instances == original.instances
    assert full.face.features == ["liga"]
    assert full.face.color_formats == summary.face.color_formats == ["COLRv0"]
    assert full.format is FontFormat.TRUETYPE


def test_save_replaces_previous_faces(store, tmp_path):
    record = make_record(tmp_path, family="Old")
    store.save_file(record)
    record.faces[0].family = "New"
    store.save_file(record)
    assert [f.face.family for f in store.faces()] == ["New"]


def test_family_filter_is_substring_and_escapes_wildcards(store, tmp_path):
    store.save_file(make_record(tmp_path, "a.ttf", family="Source Sans"))
    store.save_file(make_record(tmp_path, "b.ttf", family="Source_Serif"))
    assert [f.face.family for f in store.faces(family="sans")] == ["Source Sans"]
    assert [f.face.family for f in store.faces(family="_")] == ["Source_Serif"]


def test_find_face_by_id_or_postscript_name(store, tmp_path):
    store.save_file(make_record(tmp_path, family="Find Me"))
    face_id = store.faces()[0].id
    assert store.find_face(str(face_id)).face.family == "Find Me"
    assert store.find_face("FindMe-Regular").id == face_id
    assert store.find_face("Nope") is None


def test_file_states_scoped_to_directory(store):
    for path in ("/fonts/a.ttf", "/fonts/sub/b.ttf", "/fontsextra/c.ttf"):
        store.save_file(FontFile(path, 1, 1, path, None, error="x"))
    assert set(store.file_states("/fonts")) == {"/fonts/a.ttf", "/fonts/sub/b.ttf"}


def test_remove_cascades_to_faces(store, tmp_path):
    record = make_record(tmp_path)
    store.save_file(record)
    store.remove_files([record.path])
    assert store.faces() == []
    assert store.stats()["faces"] == 0


def test_stats(store, tmp_path):
    store.save_file(make_record(tmp_path, "a.ttf", italic=True, style="Italic"))
    store.save_file(make_record(tmp_path, "m.ttf", family="Mono", advance=600))
    store.save_file(FontFile("/broken.ttf", 3, 1, "y", None, error="bad"))
    stats = store.stats()
    assert stats["files"] == 3
    assert stats["files_with_errors"] == 1
    assert stats["faces"] == 2
    assert stats["families"] == 2
    assert stats["italic_faces"] == 1
    assert stats["monospace_faces"] == 1
    assert stats["formats"] == {"ttf": 2, "unknown": 1}
    assert store.errors() == [("/broken.ttf", "bad")]


def test_rejects_unknown_schema_version(tmp_path):
    db = tmp_path / "index.db"
    Store(db).close()
    import sqlite3

    con = sqlite3.connect(db)
    con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    con.close()
    with pytest.raises(RuntimeError, match="schema version"):
        Store(db)
