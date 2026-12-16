"""Unicode coverage: compact range lists and per-script statistics."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from functools import lru_cache

from fontTools.unicodedata import Scripts, script

from .models import ScriptCoverage

# Scripts that say nothing about which writing systems a font supports:
# punctuation and digits (Common), combining marks (Inherited), unassigned.
NEUTRAL_SCRIPTS = frozenset({"Zyyy", "Zinh", "Zzzz"})

# Basic letters of the most used scripts, as inclusive ranges. A face
# "supports" a script when it maps nearly all of them. Unassigned code points
# inside a range are dropped when the set is built, so ranges can be loose.
_CORE_RANGES: dict[str, list[tuple[int, int]]] = {
    "Latn": [(0x41, 0x5A), (0x61, 0x7A)],
    "Grek": [(0x391, 0x3A9), (0x3B1, 0x3C9)],
    "Cyrl": [(0x410, 0x44F)],
    "Armn": [(0x531, 0x556), (0x561, 0x586)],
    "Hebr": [(0x5D0, 0x5EA)],
    "Arab": [(0x621, 0x63A), (0x641, 0x64A)],
    "Syrc": [(0x710, 0x72C)],
    "Thaa": [(0x780, 0x7A5)],
    "Nkoo": [(0x7CA, 0x7EA)],
    "Deva": [(0x905, 0x939)],
    "Beng": [(0x985, 0x9B9)],
    "Guru": [(0xA05, 0xA39)],
    "Gujr": [(0xA85, 0xAB9)],
    "Orya": [(0xB05, 0xB39)],
    "Taml": [(0xB85, 0xBB9)],
    "Telu": [(0xC05, 0xC39)],
    "Knda": [(0xC85, 0xCB9)],
    "Mlym": [(0xD05, 0xD39)],
    "Sinh": [(0xD85, 0xDC6)],
    "Thai": [(0xE01, 0xE2E)],
    "Laoo": [(0xE81, 0xEAE)],
    "Tibt": [(0xF40, 0xF6C)],
    "Mymr": [(0x1000, 0x102A)],
    "Geor": [(0x10D0, 0x10FA)],
    "Ethi": [(0x1200, 0x135A)],
    "Cher": [(0x13A0, 0x13F4)],
    "Khmr": [(0x1780, 0x17B3)],
    "Mong": [(0x1820, 0x1878)],
    "Tfng": [(0x2D30, 0x2D67)],
    "Hira": [(0x3041, 0x3096)],
    "Kana": [(0x30A1, 0x30FA)],
    "Bopo": [(0x3105, 0x3129)],
}

# Scripts too large for a fixed letter set: enough characters to set
# ordinary text (roughly the size of the national basic sets).
_CORE_MIN_COUNT = {"Hani": 2000, "Hang": 2000}

_CORE_SHARE = 0.95   # of the basic letters, to allow a missing rarity
_OTHER_SHARE = 0.5   # of all assigned characters, for scripts without a core set


def to_ranges(codepoints: Iterable[int]) -> list[tuple[int, int]]:
    """Collapse code points into sorted, inclusive ``(start, end)`` ranges."""
    ranges: list[tuple[int, int]] = []
    for cp in sorted(set(codepoints)):
        if ranges and cp == ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], cp)
        else:
            ranges.append((cp, cp))
    return ranges


def format_ranges(ranges: Iterable[tuple[int, int]]) -> str:
    """Render ranges the usual way: ``U+0020-007E, U+00A0``."""
    parts = []
    for start, end in ranges:
        parts.append(f"U+{start:04X}" if start == end else f"U+{start:04X}-{end:04X}")
    return ", ".join(parts)


@lru_cache(maxsize=1)
def script_sizes() -> dict[str, int]:
    """Number of characters Unicode assigns to each script.

    fontTools stores the Scripts.txt data as a sorted list of range starts
    with one script code per range, so the size of a script is the sum of
    the lengths of its ranges.
    """
    starts = Scripts.RANGES
    sizes: Counter[str] = Counter()
    for i, code in enumerate(Scripts.VALUES):
        end = starts[i + 1] if i + 1 < len(starts) else 0x110000
        sizes[code] += end - starts[i]
    return dict(sizes)


@lru_cache(maxsize=1)
def core_letters() -> dict[str, frozenset[int]]:
    """The basic letter set of each script that has one."""
    return {
        code: frozenset(
            cp for first, last in ranges for cp in range(first, last + 1) if script(cp) == code
        )
        for code, ranges in _CORE_RANGES.items()
    }


def script_coverage(codepoints: Iterable[int]) -> list[ScriptCoverage]:
    """Count code points per script; supported scripts first, then by count.

    Neutral scripts (Common, Inherited, Unknown) are left out because every
    font has some punctuation and that tells nothing about language support.
    """
    cps = set(codepoints)
    counts = Counter(script(cp) for cp in cps)
    sizes = script_sizes()
    cores = core_letters()
    result = []
    for code, n in counts.items():
        if code in NEUTRAL_SCRIPTS:
            continue
        ratio = round(n / sizes[code], 4) if sizes.get(code) else 0.0
        if code in cores:
            supported = len(cores[code] & cps) >= _CORE_SHARE * len(cores[code])
        elif code in _CORE_MIN_COUNT:
            supported = n >= _CORE_MIN_COUNT[code]
        else:
            supported = ratio >= _OTHER_SHARE
        result.append(ScriptCoverage(code, n, ratio, supported))
    result.sort(key=lambda s: (not s.supported, -s.count, s.script))
    return result


def contains(ranges: list[tuple[int, int]], codepoint: int) -> bool:
    """True if ``codepoint`` falls inside a sorted range list."""
    i = bisect_right(ranges, (codepoint, 0x10FFFF)) - 1
    return i >= 0 and ranges[i][0] <= codepoint <= ranges[i][1]
