"""Bring the index in line with what is on disk.

A run walks a directory and sorts every font file into one of these cases:

* unchanged: same size and modification time as last time, not read again;
* touched: the timestamp moved but the content hash did not, metadata only;
* moved: a new path whose content matches a file that disappeared;
* added / updated: new or changed content, parsed with the reader;
* removed: known under this directory but no longer on disk.

Only files under the indexed directory are ever removed, so one index can
hold several directories that are refreshed independently.

A run has two phases. :func:`plan` compares the disk with the store and
decides what to do without writing anything; :func:`index_directory` then
parses what needs parsing and applies the plan.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .models import FontFile
from .reader import read_faces
from .scanner import iter_font_paths, sha256_file
from .store import FileState, Store

ProgressCallback = Callable[[int, int, str], None]

_COMMIT_EVERY = 200


@dataclass(frozen=True)
class FileOnDisk:
    path: str
    size: int
    mtime_ns: int
    sha256: str


@dataclass
class Plan:
    """What a run will do, decided before anything is written."""

    root: str
    unchanged: int = 0
    touched: list[FileOnDisk] = field(default_factory=list)
    moved: list[tuple[str, FileOnDisk]] = field(default_factory=list)
    to_add: list[FileOnDisk] = field(default_factory=list)
    to_update: list[FileOnDisk] = field(default_factory=list)
    to_remove: list[str] = field(default_factory=list)
    unreadable: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class IndexReport:
    """What a run did."""

    root: str
    added: int = 0
    updated: int = 0
    moved: int = 0
    removed: int = 0
    unchanged: int = 0
    faces: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.moved or self.removed)


def plan(store: Store, root: str | Path) -> Plan:
    """Compare ``root`` on disk with the store; write nothing."""
    root_path = Path(root).expanduser().resolve()
    result = Plan(root=str(root_path))

    if root_path.is_dir():
        known = store.file_states(str(root_path))
    else:
        state = store.file_states().get(str(root_path))
        known = {state.path: state} if state else {}

    seen: set[str] = set()
    new_files: list[FileOnDisk] = []

    for path in iter_font_paths(root_path):
        key = str(path)
        seen.add(key)
        try:
            st = path.stat()
            state = known.get(key)
            if state and state.size == st.st_size and state.mtime_ns == st.st_mtime_ns:
                result.unchanged += 1
                continue
            on_disk = FileOnDisk(key, st.st_size, st.st_mtime_ns, sha256_file(path))
        except OSError as exc:
            result.unreadable.append((key, str(exc)))
            continue

        if state is None:
            new_files.append(on_disk)
        elif state.sha256 == on_disk.sha256:
            result.touched.append(on_disk)
            result.unchanged += 1
        else:
            result.to_update.append(on_disk)

    missing = {path: state for path, state in known.items() if path not in seen}
    _pair_moves(result, new_files, missing)
    result.to_remove = sorted(missing)
    return result


def _pair_moves(result: Plan, new_files: list[FileOnDisk], missing: dict[str, FileState]) -> None:
    """A new file with the same content as a vanished one is a move.

    Matched entries are taken out of ``missing``; the rest of ``new_files``
    become additions.
    """
    vanished_by_hash: dict[str, list[str]] = {}
    for path, state in sorted(missing.items()):
        vanished_by_hash.setdefault(state.sha256, []).append(path)

    for on_disk in new_files:
        sources = vanished_by_hash.get(on_disk.sha256)
        if sources:
            old_path = sources.pop(0)
            del missing[old_path]
            result.moved.append((old_path, on_disk))
        else:
            result.to_add.append(on_disk)


def load_font_file(on_disk: FileOnDisk) -> FontFile:
    """Read one file into a :class:`FontFile`, capturing any failure.

    Lives at module level so it can run in a worker process.
    """
    record = FontFile(
        path=on_disk.path,
        size=on_disk.size,
        mtime_ns=on_disk.mtime_ns,
        sha256=on_disk.sha256,
        format=None,
    )
    try:
        record.format, record.faces = read_faces(Path(on_disk.path))
    except Exception as exc:  # a damaged font must not stop the run
        record.error = f"{type(exc).__name__}: {exc}".rstrip(": ")
    return record


def quiet_font_warnings() -> None:
    """fontTools logs a warning for every odd-but-harmless value it meets
    (old timestamps, unusual table versions). An indexer reads thousands of
    fonts, so only errors are worth showing."""
    logging.getLogger("fontTools").setLevel(logging.ERROR)


def _load_all(files: list[FileOnDisk], jobs: int) -> Iterator[FontFile]:
    if jobs <= 1 or len(files) < 2:
        yield from map(load_font_file, files)
        return
    with ProcessPoolExecutor(max_workers=jobs, initializer=quiet_font_warnings) as pool:
        yield from pool.map(load_font_file, files, chunksize=8)


def index_directory(
    store: Store,
    root: str | Path,
    *,
    jobs: int = 1,
    progress: ProgressCallback | None = None,
) -> IndexReport:
    """Index every font under ``root`` incrementally and return what changed."""
    todo = plan(store, root)
    report = IndexReport(
        root=todo.root,
        unchanged=todo.unchanged,
        moved=len(todo.moved),
        removed=len(todo.to_remove),
        failed=list(todo.unreadable),
    )

    with store.transaction():
        for f in todo.touched:
            store.update_location(f.path, f.path, f.size, f.mtime_ns)
        for old_path, f in todo.moved:
            store.update_location(old_path, f.path, f.size, f.mtime_ns)
        store.remove_files(todo.to_remove)

    new_paths = {f.path for f in todo.to_add}
    to_parse = todo.to_add + todo.to_update
    total = len(to_parse)
    pending = 0
    for done, record in enumerate(_load_all(to_parse, jobs), start=1):
        store.save_file(record)
        pending += 1
        if record.error:
            report.failed.append((record.path, record.error))
        else:
            report.faces += len(record.faces)
            if record.path in new_paths:
                report.added += 1
            else:
                report.updated += 1
        if pending >= _COMMIT_EVERY:
            store.commit()
            pending = 0
        if progress:
            progress(done, total, record.path)
    if pending:
        store.commit()

    return report


def index_paths(
    store: Store,
    roots: Iterable[str | Path],
    *,
    jobs: int = 1,
    progress: ProgressCallback | None = None,
) -> list[IndexReport]:
    return [index_directory(store, root, jobs=jobs, progress=progress) for root in roots]
