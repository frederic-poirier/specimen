"""Smoke test against whatever fonts this machine has installed."""

from pathlib import Path

import pytest

from specimen.indexer import index_directory

SYSTEM_FONTS = Path("/usr/share/fonts")

pytestmark = [
    pytest.mark.system,
    pytest.mark.skipif(not SYSTEM_FONTS.is_dir(), reason="no system fonts"),
]


def test_index_system_fonts(store):
    report = index_directory(store, SYSTEM_FONTS, jobs=4)
    assert report.added > 0
    assert report.faces >= report.added
    assert index_directory(store, SYSTEM_FONTS).changed is False
