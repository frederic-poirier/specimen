"""SQLite persistence for indexed font files and faces.

The store owns the schema and is the only place that writes SQL. Callers
work with :mod:`specimen.models` records and :class:`IndexedFace` results.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .models import Axis, FontFace, FontFile, FontFormat, NamedInstance, ScriptCoverage
from .query import FaceQuery, where_clause

SCHEMA_VERSION = 2

# Steps from one schema version to the next; MIGRATIONS[n] upgrades n to n + 1.
MIGRATIONS = {
    1: """
DROP INDEX coverage_face;
CREATE INDEX coverage_face ON coverage(face_id, first);
""",
}

SCHEMA = """
CREATE TABLE files (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,
    size        INTEGER NOT NULL,
    mtime_ns    INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    format      TEXT,
    error       TEXT,
    indexed_at  TEXT NOT NULL
);
CREATE INDEX files_sha256 ON files(sha256);

CREATE TABLE faces (
    id               INTEGER PRIMARY KEY,
    file_id          INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    face_index       INTEGER NOT NULL,
    family           TEXT NOT NULL,
    subfamily        TEXT NOT NULL,
    full_name        TEXT NOT NULL,
    postscript_name  TEXT,
    version          TEXT,
    vendor           TEXT,
    weight           INTEGER NOT NULL,
    width            INTEGER NOT NULL,
    italic           INTEGER NOT NULL,
    monospace        INTEGER NOT NULL,
    glyph_count      INTEGER NOT NULL,
    codepoint_count  INTEGER NOT NULL,
    is_variable      INTEGER NOT NULL,
    color_formats    TEXT NOT NULL,  -- space-separated, e.g. "COLRv1 SVG"
    UNIQUE (file_id, face_index)
);
CREATE INDEX faces_family ON faces(family COLLATE NOCASE);
CREATE INDEX faces_postscript ON faces(postscript_name);

-- Unicode coverage as inclusive code point ranges.
CREATE TABLE coverage (
    face_id  INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
    first    INTEGER NOT NULL,
    last     INTEGER NOT NULL
);
-- (face_id, first) lets a lookup jump to the one range that may hold a
-- code point instead of scanning every range of a large CJK face.
CREATE INDEX coverage_face ON coverage(face_id, first);
CREATE INDEX coverage_first ON coverage(first, last);

CREATE TABLE scripts (
    face_id  INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
    script   TEXT NOT NULL,
    count    INTEGER NOT NULL,
    ratio    REAL NOT NULL,
    supported INTEGER NOT NULL,
    PRIMARY KEY (face_id, script)
);
CREATE INDEX scripts_script ON scripts(script, supported);

-- OpenType layout features (GSUB and GPOS).
CREATE TABLE features (
    face_id  INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
    tag      TEXT NOT NULL,
    PRIMARY KEY (face_id, tag)
);
CREATE INDEX features_tag ON features(tag);

CREATE TABLE axes (
    face_id  INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    tag      TEXT NOT NULL,
    name     TEXT NOT NULL,
    minimum  REAL NOT NULL,
    def      REAL NOT NULL,
    maximum  REAL NOT NULL,
    PRIMARY KEY (face_id, position)
);
CREATE INDEX axes_tag ON axes(tag);

CREATE TABLE instances (
    face_id          INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
    position         INTEGER NOT NULL,
    name             TEXT NOT NULL,
    postscript_name  TEXT,
    coordinates      TEXT NOT NULL,  -- JSON object {axis tag: value}
    PRIMARY KEY (face_id, position)
);
"""


@dataclass(frozen=True)
class FileState:
    """What the store remembers about a file, enough to detect changes."""

    id: int
    path: str
    size: int
    mtime_ns: int
    sha256: str


@dataclass
class IndexedFace:
    """A face as stored, with the file it came from."""

    id: int
    path: str
    format: FontFormat | None
    face: FontFace
    is_variable: bool
    weight_range: tuple[float, float] | None = None  # the wght axis, if any


class Store:
    """A font index backed by one SQLite file (or ``:memory:``)."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._migrate()

    # -- lifecycle -------------------------------------------------------

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Group writes; commits on success, rolls back on error."""
        with self._db:
            yield

    def commit(self) -> None:
        self._db.commit()

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"index at {self.path} has schema version {version}, "
                f"this specimen expects {SCHEMA_VERSION} or older"
            )
        with self._db:
            if version == 0:
                self._db.executescript(SCHEMA)
            else:
                for step in range(version, SCHEMA_VERSION):
                    self._db.executescript(MIGRATIONS[step])
            self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # -- files -----------------------------------------------------------

    def file_states(self, root: str | None = None) -> dict[str, FileState]:
        """Known files, optionally limited to those under directory ``root``."""
        rows = self._db.execute("SELECT id, path, size, mtime_ns, sha256 FROM files")
        prefix = None if root is None else root.rstrip("/") + "/"
        return {
            row["path"]: FileState(**dict(row))
            for row in rows
            if prefix is None or row["path"].startswith(prefix)
        }

    def save_file(self, font_file: FontFile) -> None:
        """Insert or replace a file and all of its faces."""
        db = self._db
        db.execute("DELETE FROM files WHERE path = ?", (font_file.path,))
        cur = db.execute(
            "INSERT INTO files (path, size, mtime_ns, sha256, format, error, indexed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                font_file.path,
                font_file.size,
                font_file.mtime_ns,
                font_file.sha256,
                font_file.format.value if font_file.format else None,
                font_file.error,
                _now(),
            ),
        )
        file_id = cur.lastrowid
        for face in font_file.faces:
            self._insert_face(file_id, face)

    def update_location(self, old_path: str, new_path: str, size: int, mtime_ns: int) -> None:
        """Record that a known file moved, or was touched without changing."""
        self._db.execute(
            "UPDATE files SET path = ?, size = ?, mtime_ns = ? WHERE path = ?",
            (new_path, size, mtime_ns, old_path),
        )

    def remove_files(self, paths: Iterable[str]) -> None:
        self._db.executemany("DELETE FROM files WHERE path = ?", ((p,) for p in paths))

    def _insert_face(self, file_id: int, face: FontFace) -> None:
        db = self._db
        cur = db.execute(
            "INSERT INTO faces (file_id, face_index, family, subfamily, full_name,"
            " postscript_name, version, vendor, weight, width, italic, monospace,"
            " glyph_count, codepoint_count, is_variable, color_formats)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                file_id,
                face.face_index,
                face.family,
                face.subfamily,
                face.full_name,
                face.postscript_name,
                face.version,
                face.vendor,
                face.weight,
                face.width,
                int(face.italic),
                int(face.monospace),
                face.glyph_count,
                face.codepoint_count,
                int(face.is_variable),
                " ".join(face.color_formats),
            ),
        )
        face_id = cur.lastrowid
        db.executemany(
            "INSERT INTO coverage (face_id, first, last) VALUES (?, ?, ?)",
            ((face_id, first, last) for first, last in face.coverage),
        )
        db.executemany(
            "INSERT INTO scripts (face_id, script, count, ratio, supported) VALUES (?, ?, ?, ?, ?)",
            ((face_id, s.script, s.count, s.ratio, int(s.supported)) for s in face.scripts),
        )
        db.executemany(
            "INSERT INTO features (face_id, tag) VALUES (?, ?)",
            ((face_id, tag) for tag in face.features),
        )
        db.executemany(
            "INSERT INTO axes (face_id, position, tag, name, minimum, def, maximum)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                (face_id, i, a.tag, a.name, a.minimum, a.default, a.maximum)
                for i, a in enumerate(face.axes)
            ),
        )
        db.executemany(
            "INSERT INTO instances (face_id, position, name, postscript_name, coordinates)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                (face_id, i, inst.name, inst.postscript_name, json.dumps(inst.coordinates))
                for i, inst in enumerate(face.instances)
            ),
        )

    # -- reading ---------------------------------------------------------

    def faces(self, family: str | None = None) -> list[IndexedFace]:
        """All faces, or those whose family, full or PostScript name contains ``family``."""
        return self.search(FaceQuery(name=family))

    def search(self, query: FaceQuery) -> list[IndexedFace]:
        """Faces matching every criterion of ``query``.

        Sorted by family, then width, weight and slope. The returned faces
        carry their summary fields only; use :meth:`face` for coverage,
        scripts, features and variation data.
        """
        condition, params = where_clause(query)
        sql = (
            f"{_FACE_SELECT} WHERE {condition}"
            " ORDER BY faces.family COLLATE NOCASE, faces.width, faces.weight,"
            " faces.italic, files.path, faces.face_index"
        )
        if query.limit:
            sql += " LIMIT ?"
            params.append(query.limit)
        return [_row_to_indexed(row) for row in self._db.execute(sql, params)]

    def face(self, face_id: int) -> IndexedFace | None:
        """One face with every detail loaded."""
        row = self._db.execute(_FACE_SELECT + " WHERE faces.id = ?", (face_id,)).fetchone()
        if row is None:
            return None
        indexed = _row_to_indexed(row)
        self._load_details(indexed)
        return indexed

    def find_face(self, key: str) -> IndexedFace | None:
        """Look a face up by numeric id or exact PostScript name."""
        if key.isdigit():
            return self.face(int(key))
        row = self._db.execute(
            "SELECT id FROM faces WHERE postscript_name = ? ORDER BY id LIMIT 1", (key,)
        ).fetchone()
        return self.face(row["id"]) if row else None

    def _load_details(self, indexed: IndexedFace) -> None:
        db, face, fid = self._db, indexed.face, indexed.id
        face.coverage = self.coverage(fid)
        face.scripts = [
            ScriptCoverage(r["script"], r["count"], r["ratio"], bool(r["supported"]))
            for r in db.execute(
                "SELECT script, count, ratio, supported FROM scripts WHERE face_id = ?"
                " ORDER BY supported DESC, count DESC, script",
                (fid,),
            )
        ]
        face.features = [
            r["tag"] for r in db.execute("SELECT tag FROM features WHERE face_id = ? ORDER BY tag", (fid,))
        ]
        face.axes = [
            Axis(r["tag"], r["name"], r["minimum"], r["def"], r["maximum"])
            for r in db.execute("SELECT * FROM axes WHERE face_id = ? ORDER BY position", (fid,))
        ]
        face.instances = [
            NamedInstance(r["name"], r["postscript_name"], json.loads(r["coordinates"]))
            for r in db.execute("SELECT * FROM instances WHERE face_id = ? ORDER BY position", (fid,))
        ]

    def coverage(self, face_id: int) -> list[tuple[int, int]]:
        return [
            (r["first"], r["last"])
            for r in self._db.execute(
                "SELECT first, last FROM coverage WHERE face_id = ? ORDER BY first", (face_id,)
            )
        ]

    def coverage_by_face(self) -> dict[int, list[tuple[int, int]]]:
        """Coverage ranges of every face, in one pass."""
        result: dict[int, list[tuple[int, int]]] = {}
        for r in self._db.execute("SELECT face_id, first, last FROM coverage ORDER BY face_id, first"):
            result.setdefault(r["face_id"], []).append((r["first"], r["last"]))
        return result

    def supported_scripts_by_face(self) -> dict[int, list[str]]:
        """Supported scripts of every face, most characters first."""
        result: dict[int, list[str]] = {}
        for r in self._db.execute(
            "SELECT face_id, script FROM scripts WHERE supported ORDER BY face_id, count DESC, script"
        ):
            result.setdefault(r["face_id"], []).append(r["script"])
        return result

    def file_hashes(self) -> dict[str, str]:
        return {r["path"]: r["sha256"] for r in self._db.execute("SELECT path, sha256 FROM files")}

    def files_sharing_content(self) -> list[tuple[str, list[str]]]:
        """``(sha256, paths)`` for content stored at more than one path."""
        rows = self._db.execute(
            "SELECT sha256, path FROM files WHERE sha256 IN"
            " (SELECT sha256 FROM files GROUP BY sha256 HAVING COUNT(*) > 1)"
            " ORDER BY sha256, path"
        )
        groups: dict[str, list[str]] = {}
        for r in rows:
            groups.setdefault(r["sha256"], []).append(r["path"])
        return list(groups.items())

    def stats(self) -> dict[str, object]:
        """Counts that summarise the index."""
        db = self._db

        def scalar(sql: str) -> int:
            return db.execute(sql).fetchone()[0] or 0

        return {
            "files": scalar("SELECT COUNT(*) FROM files"),
            "files_with_errors": scalar("SELECT COUNT(*) FROM files WHERE error IS NOT NULL"),
            "bytes": scalar("SELECT SUM(size) FROM files"),
            "faces": scalar("SELECT COUNT(*) FROM faces"),
            "families": scalar("SELECT COUNT(DISTINCT family COLLATE NOCASE) FROM faces"),
            "variable_faces": scalar("SELECT COUNT(*) FROM faces WHERE is_variable"),
            "monospace_faces": scalar("SELECT COUNT(*) FROM faces WHERE monospace"),
            "italic_faces": scalar("SELECT COUNT(*) FROM faces WHERE italic"),
            "color_faces": scalar("SELECT COUNT(*) FROM faces WHERE color_formats != ''"),
            "formats": dict(
                db.execute(
                    "SELECT COALESCE(format, 'unknown'), COUNT(*) FROM files GROUP BY 1 ORDER BY 2 DESC"
                ).fetchall()
            ),
            "top_scripts": dict(
                db.execute(
                    "SELECT script, COUNT(*) FROM scripts WHERE supported"
                    " GROUP BY script ORDER BY 2 DESC, script LIMIT 10"
                ).fetchall()
            ),
        }

    def errors(self) -> list[tuple[str, str]]:
        """Files that could not be read, with the reason."""
        return [
            (r["path"], r["error"])
            for r in self._db.execute("SELECT path, error FROM files WHERE error IS NOT NULL ORDER BY path")
        ]


_FACE_SELECT = """
SELECT faces.*, files.path AS path, files.format AS format,
       wght.minimum AS wght_min, wght.maximum AS wght_max
FROM faces
JOIN files ON files.id = faces.file_id
LEFT JOIN axes AS wght ON wght.face_id = faces.id AND wght.tag = 'wght'
"""


def _row_to_indexed(row: sqlite3.Row) -> IndexedFace:
    face = FontFace(
        face_index=row["face_index"],
        family=row["family"],
        subfamily=row["subfamily"],
        full_name=row["full_name"],
        postscript_name=row["postscript_name"],
        version=row["version"],
        vendor=row["vendor"],
        weight=row["weight"],
        width=row["width"],
        italic=bool(row["italic"]),
        monospace=bool(row["monospace"]),
        glyph_count=row["glyph_count"],
        codepoint_count=row["codepoint_count"],
        color_formats=row["color_formats"].split(),
    )
    fmt = FontFormat(row["format"]) if row["format"] else None
    return IndexedFace(
        id=row["id"],
        path=row["path"],
        format=fmt,
        face=face,
        is_variable=bool(row["is_variable"]),
        weight_range=(row["wght_min"], row["wght_max"]) if row["wght_min"] is not None else None,
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
