from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fontfactory import build_font, write_collection, write_font  # noqa: E402

from specimen.store import Store  # noqa: E402


@pytest.fixture
def store():
    with Store(":memory:") as s:
        yield s


@pytest.fixture
def font_dir(tmp_path: Path) -> Path:
    """A small library covering every container format."""
    root = tmp_path / "fonts"
    write_font(root / "sans" / "TestSans-Regular.ttf", build_font())
    write_font(
        root / "sans" / "TestSans-BoldItalic.otf",
        build_font(style="Bold Italic", weight=700, italic=True, cff=True),
    )
    write_font(
        root / "web" / "TestMono-Regular.woff2",
        build_font(family="Test Mono", advance=600),
        flavor="woff2",
    )
    write_font(
        root / "web" / "TestSerif-Regular.woff",
        build_font(family="Test Serif"),
        flavor="woff",
    )
    write_collection(
        root / "TestPair.ttc",
        [build_font(family="Pair A"), build_font(family="Pair B", weight=700, style="Bold")],
    )
    return root
