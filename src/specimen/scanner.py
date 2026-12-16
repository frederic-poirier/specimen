"""Walk directories for font files and fingerprint them."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

from .formats import has_font_extension

_CHUNK = 1 << 20


def iter_font_paths(root: Path) -> Iterator[Path]:
    """Yield font files under ``root`` (or ``root`` itself if it is a file).

    Hidden files and directories are skipped. Symbolic links to directories
    are not followed, which keeps a walk from looping or leaving the tree.
    A symbolic link to a font is yielded only when its target is not already
    part of the walk, so aliases such as ``fonts-japanese-gothic.ttf`` don't
    index the same face twice. Results are sorted so runs are reproducible.
    """
    root = Path(root)
    if root.is_file():
        if has_font_extension(root):
            yield root
        return

    files: list[Path] = []
    links: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            path = Path(dirpath, name)
            if not has_font_extension(path) or not path.is_file():
                continue
            (links if path.is_symlink() else files).append(path)

    targets = {os.path.realpath(p) for p in files}
    for path in links:
        target = os.path.realpath(path)
        if target not in targets:
            targets.add(target)
            files.append(path)
    yield from sorted(files)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()
