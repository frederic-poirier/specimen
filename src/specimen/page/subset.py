"""Cut a face down to the characters a page shows, as embeddable WOFF2."""

from __future__ import annotations

import base64
import io
import logging
from dataclasses import dataclass

from fontTools import subset
from fontTools.ttLib import TTFont


@dataclass(frozen=True)
class SubsetRequest:
    face_id: int
    path: str
    face_index: int
    codepoints: frozenset[int]


@dataclass(frozen=True)
class SubsetResult:
    face_id: int
    data_url: str | None
    error: str | None = None


def subset_face(request: SubsetRequest) -> SubsetResult:
    """Return a ``data:`` URL holding the subset face, or the error.

    Variation tables, color tables and every OpenType feature are kept, so
    the page can drive axes and toggle features on the subset.
    """
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    try:
        font = TTFont(request.path, fontNumber=request.face_index)
        options = subset.Options()
        options.layout_features = ["*"]
        options.name_IDs = ["*"]
        options.name_languages = ["*"]
        options.notdef_outline = True
        options.flavor = "woff2"
        subsetter = subset.Subsetter(options)
        subsetter.populate(unicodes=request.codepoints)
        subsetter.subset(font)
        buffer = io.BytesIO()
        font.flavor = "woff2"
        font.save(buffer)
        font.close()
    except Exception as exc:  # one odd font should not sink the page
        return SubsetResult(request.face_id, None, f"{type(exc).__name__}: {exc}")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return SubsetResult(request.face_id, f"data:font/woff2;base64,{encoded}")
