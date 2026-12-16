import json

import pytest

from specimen.cli import main


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "index.db")


def run(capsys, *args):
    status = main(list(args))
    out = capsys.readouterr()
    return status, out.out, out.err


def test_index_list_show_stats(capsys, db, font_dir):
    status, out, _ = run(capsys, "--db", db, "index", "-j", "1", str(font_dir))
    assert status == 0
    assert "5 added" in out

    _, out, _ = run(capsys, "--db", db, "list")
    assert "Test Mono" in out and "mono" in out

    _, out, _ = run(capsys, "--db", db, "list", "--family", "pair", "--json")
    rows = json.loads(out)
    assert [r["family"] for r in rows] == ["Pair A", "Pair B"]

    status, out, _ = run(capsys, "--db", db, "show", "TestSans-BoldItalic")
    assert status == 0
    assert "Bold Italic" in out and "Latin (Latn)" in out

    _, out, _ = run(capsys, "--db", db, "show", str(rows[0]["id"]), "--json")
    detail = json.loads(out)
    assert detail["coverage"] == [[0x20, 0x7E]]

    _, out, _ = run(capsys, "--db", db, "stats", "--json")
    stats = json.loads(out)
    assert stats["faces"] == 6 and stats["files"] == 5


def test_show_unknown_face(capsys, db):
    status, _, err = run(capsys, "--db", db, "show", "Missing")
    assert status == 1
    assert "no face matches" in err


def test_index_missing_path(capsys, db, tmp_path):
    status, _, err = run(capsys, "--db", db, "index", str(tmp_path / "nowhere"))
    assert status == 1
    assert "no such file" in err


def test_db_from_environment(monkeypatch, capsys, tmp_path, font_dir):
    monkeypatch.setenv("SPECIMEN_DB", str(tmp_path / "env.db"))
    run(capsys, "index", "-q", str(font_dir))
    assert (tmp_path / "env.db").exists()


def test_search_filters(capsys, db, font_dir):
    run(capsys, "--db", db, "index", "-q", str(font_dir))
    status, out, _ = run(capsys, "--db", db, "search", "--mono", "--json")
    assert status == 0
    assert [r["family"] for r in json.loads(out)] == ["Test Mono"]

    status, out, _ = run(capsys, "--db", db, "search", "--weight", "bold", "--italic")
    assert status == 0 and "Bold Italic" in out

    status, out, _ = run(capsys, "--db", db, "search", "--script", "Cyrillic")
    assert status == 1 and "no matching faces" in out


def test_search_rejects_bad_values(capsys, db):
    with pytest.raises(SystemExit) as exc:
        main(["--db", db, "search", "--weight", "heavyish"])
    assert exc.value.code == 2
    assert "not a weight" in capsys.readouterr().err
