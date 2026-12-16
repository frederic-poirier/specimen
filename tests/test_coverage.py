from specimen.coverage import (
    contains,
    core_letters,
    format_ranges,
    script_coverage,
    script_sizes,
    to_ranges,
)


def test_to_ranges_merges_consecutive_code_points():
    assert to_ranges([0x41, 0x42, 0x43, 0x61, 0x63, 0x62, 0x41]) == [(0x41, 0x43), (0x61, 0x63)]


def test_to_ranges_empty():
    assert to_ranges([]) == []


def test_format_ranges():
    assert format_ranges([(0x20, 0x7E), (0xA0, 0xA0)]) == "U+0020-007E, U+00A0"


def test_contains():
    ranges = [(0x20, 0x7E), (0x100, 0x17F)]
    assert contains(ranges, 0x41)
    assert contains(ranges, 0x17F)
    assert not contains(ranges, 0x80)
    assert not contains(ranges, 0x1F)
    assert not contains([], 0x41)


def test_script_sizes_are_plausible():
    sizes = script_sizes()
    assert 1000 < sizes["Latn"] < 3000
    assert sizes["Hira"] < 400
    assert sizes["Hani"] > 80_000


def test_script_coverage_ignores_common_and_ranks_by_ratio():
    # A-Z, a-z, digits, plus the whole Greek block's letters.
    cps = list(range(0x41, 0x5B)) + list(range(0x30, 0x3A)) + list(range(0x391, 0x3AA))
    result = {s.script: s for s in script_coverage(cps)}
    assert "Zyyy" not in result  # digits are Common
    assert result["Latn"].count == 26
    assert result["Grek"].count == 24  # U+03A2 is unassigned
    assert 0 < result["Latn"].ratio < 0.05


def test_core_letters_skip_unassigned_code_points():
    assert len(core_letters()["Grek"]) == 49  # U+03A2 has never been assigned
    assert len(core_letters()["Latn"]) == 52


def test_support_needs_the_basic_letters():
    ascii_letters = list(range(0x41, 0x5B)) + list(range(0x61, 0x7B))
    greek_caps = list(range(0x391, 0x3AA))
    result = {s.script: s for s in script_coverage(ascii_letters + greek_caps)}
    assert result["Latn"].supported
    assert not result["Grek"].supported  # lowercase missing


def test_support_for_han_is_a_count():
    few = script_coverage(range(0x4E00, 0x4E00 + 500))
    many = script_coverage(range(0x4E00, 0x4E00 + 3000))
    assert not few[0].supported and many[0].supported


def test_supported_scripts_come_first():
    cps = list(range(0x41, 0x50)) + list(range(0x400, 0x500))
    result = script_coverage(cps)
    assert result[0].script == "Cyrl" and result[0].supported
    assert result[1].script == "Latn" and not result[1].supported
