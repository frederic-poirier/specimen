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


def script_coverage(codepoints: Iterable[int]) -> list[ScriptCoverage]:
    """Count code points per script, largest share of the script first.

    Neutral scripts (Common, Inherited, Unknown) are left out because every
    font has some punctuation and that tells nothing about language support.
    """
    counts = Counter(script(cp) for cp in codepoints)
    sizes = script_sizes()
    result = [
        ScriptCoverage(code, n, round(n / sizes[code], 4) if sizes.get(code) else 0.0)
        for code, n in counts.items()
        if code not in NEUTRAL_SCRIPTS
    ]
    result.sort(key=lambda s: (-s.ratio, -s.count, s.script))
    return result


def contains(ranges: list[tuple[int, int]], codepoint: int) -> bool:
    """True if ``codepoint`` falls inside a sorted range list."""
    i = bisect_right(ranges, (codepoint, 0x10FFFF)) - 1
    return i >= 0 and ranges[i][0] <= codepoint <= ranges[i][1]
