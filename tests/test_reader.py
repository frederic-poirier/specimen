from pathlib import Path

import pytest
from fontfactory import build_font, write_collection, write_font

from specimen.models import FontFormat
from specimen.reader import UnsupportedFont, read_faces


def read_one(path: Path):
    fmt, faces = read_faces(path)
    assert len(faces) == 1
    return fmt, faces[0]


def test_basic_metadata(tmp_path):
    path = write_font(tmp_path / "a.ttf", build_font(family="Alpha", style="Bold", weight=700))
    fmt, face = read_one(path)
    assert fmt is FontFormat.TRUETYPE
    assert face.family == "Alpha"
    assert face.subfamily == "Bold"
    assert face.full_name == "Alpha Bold"
    assert face.postscript_name == "Alpha-Bold"
    assert face.version == "Version 1.000"
    assert face.vendor == "TEST"
    assert face.weight == 700
    assert face.width == 5
    assert not face.italic
    assert not face.monospace
    assert face.glyph_count == 96
    assert face.codepoint_count == 95
    assert face.coverage == [(0x20, 0x7E)]
    assert [s.script for s in face.scripts] == ["Latn"]
    assert not face.is_variable


def test_cff_italic(tmp_path):
    path = write_font(tmp_path / "a.otf", build_font(italic=True, style="Italic", cff=True))
    fmt, face = read_one(path)
    assert fmt is FontFormat.OPENTYPE_CFF
    assert face.italic


@pytest.mark.parametrize("flavor,fmt", [("woff", FontFormat.WOFF), ("woff2", FontFormat.WOFF2)])
def test_web_fonts(tmp_path, flavor, fmt):
    path = write_font(tmp_path / f"a.{flavor}", build_font(family="Webby"), flavor=flavor)
    got, face = read_one(path)
    assert got is fmt
    assert face.family == "Webby"


def test_monospace_from_widths(tmp_path):
    path = write_font(tmp_path / "m.ttf", build_font(advance=600))
    assert read_one(path)[1].monospace


def test_monospace_from_post_flag(tmp_path):
    path = write_font(tmp_path / "m.ttf", build_font(fixed_pitch_flag=True))
    assert read_one(path)[1].monospace


def test_proportional_font_without_ascii_is_not_monospace(tmp_path):
    greek = range(0x391, 0x3AA)
    path = write_font(tmp_path / "g.ttf", build_font(codepoints=greek, advance=600))
    assert not read_one(path)[1].monospace


def test_variable_font(tmp_path):
    font = build_font(
        axes=[("wght", 100, 400, 900, "Weight"), ("wdth", 75, 100, 125, "Width")],
        instances=[("Thin", {"wght": 100, "wdth": 100}), ("Black", {"wght": 900, "wdth": 100})],
    )
    _, face = read_one(write_font(tmp_path / "v.ttf", font))
    assert face.is_variable
    assert [(a.tag, a.name, a.minimum, a.default, a.maximum) for a in face.axes] == [
        ("wght", "Weight", 100, 400, 900),
        ("wdth", "Width", 75, 100, 125),
    ]
    assert [i.name for i in face.instances] == ["Thin", "Black"]
    assert face.instances[1].coordinates == {"wght": 900, "wdth": 100}
    assert face.instances[1].postscript_name == "TestSans-Black"


def test_collection_yields_one_face_per_font(tmp_path):
    path = write_collection(
        tmp_path / "c.ttc",
        [build_font(family="One"), build_font(family="Two", weight=700, style="Bold")],
    )
    fmt, faces = read_faces(path)
    assert fmt is FontFormat.COLLECTION
    assert [(f.face_index, f.family, f.weight) for f in faces] == [(0, "One", 400), (1, "Two", 700)]


def test_unknown_format(tmp_path):
    path = tmp_path / "fake.ttf"
    path.write_bytes(b"not a font at all")
    with pytest.raises(UnsupportedFont):
        read_faces(path)


def test_color_and_features(tmp_path):
    fea = """
    languagesystem DFLT dflt;
    feature smcp { sub uni0061 by uni0041; } smcp;
    feature kern { pos uni0041 uni0056 -80; } kern;
    """
    path = write_font(tmp_path / "c.ttf", build_font(color=True, features=fea))
    _, face = read_one(path)
    assert face.color_formats == ["COLRv0"]
    assert face.features == ["kern", "smcp"]


def test_plain_font_has_no_color_or_features(tmp_path):
    _, face = read_one(write_font(tmp_path / "p.ttf", build_font()))
    assert face.color_formats == []
    assert face.features == []


def test_empty_file(tmp_path):
    path = tmp_path / "empty.otf"
    path.touch()
    with pytest.raises(UnsupportedFont, match="empty"):
        read_faces(path)


def test_format_follows_content_not_extension(tmp_path):
    path = write_font(tmp_path / "really-woff2.ttf", build_font(), flavor="woff2")
    assert read_one(path)[0] is FontFormat.WOFF2
