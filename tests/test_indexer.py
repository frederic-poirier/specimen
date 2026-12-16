import os
import shutil

from fontfactory import build_font, write_font

from specimen.indexer import index_directory, plan


def bump_mtime(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))


def test_first_run_indexes_every_format(store, font_dir):
    report = index_directory(store, font_dir)
    assert report.added == 5
    assert report.failed == []
    assert report.faces == 6  # the TTC holds two faces
    families = sorted({f.face.family for f in store.faces()})
    assert families == ["Pair A", "Pair B", "Test Mono", "Test Sans", "Test Serif"]


def test_second_run_reads_nothing(store, font_dir):
    index_directory(store, font_dir)
    report = index_directory(store, font_dir)
    assert report.unchanged == 5
    assert not report.changed


def test_touched_file_is_not_reparsed(store, font_dir):
    index_directory(store, font_dir)
    bump_mtime(font_dir / "TestPair.ttc")
    todo = plan(store, font_dir)
    assert [f.path for f in todo.touched] == [str(font_dir / "TestPair.ttc")]
    assert todo.to_update == []
    index_directory(store, font_dir)
    assert plan(store, font_dir).touched == []


def test_changed_file_is_reparsed(store, font_dir):
    index_directory(store, font_dir)
    path = font_dir / "sans" / "TestSans-Regular.ttf"
    write_font(path, build_font(family="Renamed"))
    bump_mtime(path)
    report = index_directory(store, font_dir)
    assert report.updated == 1 and report.added == 0
    assert "Renamed" in {f.face.family for f in store.faces()}
    assert "Test Sans" in {f.face.family for f in store.faces()}  # the bold italic


def test_deleted_file_is_removed(store, font_dir):
    index_directory(store, font_dir)
    (font_dir / "web" / "TestSerif-Regular.woff").unlink()
    report = index_directory(store, font_dir)
    assert report.removed == 1
    assert "Test Serif" not in {f.face.family for f in store.faces()}


def test_moved_file_keeps_its_faces(store, font_dir):
    index_directory(store, font_dir)
    before = {f.face.full_name: f.id for f in store.faces()}
    src = font_dir / "web" / "TestMono-Regular.woff2"
    dst = font_dir / "mono" / "TestMono-Regular.woff2"
    dst.parent.mkdir()
    shutil.move(src, dst)
    report = index_directory(store, font_dir)
    assert (report.moved, report.added, report.removed) == (1, 0, 0)
    after = {f.face.full_name: (f.id, f.path) for f in store.faces()}
    assert after["Test Mono Regular"] == (before["Test Mono Regular"], str(dst))


def test_other_directories_are_left_alone(store, tmp_path):
    a = write_font(tmp_path / "a" / "A.ttf", build_font(family="A"))
    write_font(tmp_path / "b" / "B.ttf", build_font(family="B"))
    index_directory(store, tmp_path / "a")
    index_directory(store, tmp_path / "b")
    a.unlink()
    report = index_directory(store, tmp_path / "b")
    assert report.removed == 0
    assert {f.face.family for f in store.faces()} == {"A", "B"}


def test_broken_file_is_recorded_once(store, tmp_path):
    bad = tmp_path / "bad.otf"
    bad.write_bytes(b"OTTO" + b"\0" * 40)
    report = index_directory(store, tmp_path)
    assert len(report.failed) == 1
    assert store.stats()["files_with_errors"] == 1
    assert index_directory(store, tmp_path).failed == []  # unchanged: not retried


def test_symlinked_duplicate_is_skipped(store, tmp_path):
    real = write_font(tmp_path / "real" / "R.ttf", build_font(family="Real"))
    (tmp_path / "alias.ttf").symlink_to(real)
    report = index_directory(store, tmp_path)
    assert report.added == 1


def test_parallel_matches_serial(tmp_path, font_dir):
    from specimen.store import Store

    with Store(tmp_path / "serial.db") as serial, Store(tmp_path / "parallel.db") as parallel:
        index_directory(serial, font_dir, jobs=1)
        index_directory(parallel, font_dir, jobs=3)
        key = lambda f: (f.path, f.face.face_index, f.face.full_name, f.face.glyph_count)  # noqa: E731
        assert sorted(map(key, serial.faces())) == sorted(map(key, parallel.faces()))


def test_single_file_root(store, font_dir):
    report = index_directory(store, font_dir / "TestPair.ttc")
    assert report.added == 1 and report.faces == 2
