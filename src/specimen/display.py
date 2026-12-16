"""Human-readable labels and plain-text tables for the command line."""

from __future__ import annotations

from collections.abc import Sequence

from fontTools.unicodedata import script_name

from .models import WEIGHT_NAMES, WIDTH_NAMES

def weight_label(weight: int) -> str:
    """Nearest standard weight name, e.g. 380 -> 'Regular (380)'."""
    nearest = min(WEIGHT_NAMES, key=lambda w: abs(w - weight))
    name = WEIGHT_NAMES[nearest]
    return name if nearest == weight else f"{name} ({weight})"


def weight_range_label(low: float, high: float) -> str:
    """'Thin-Black' for a variable weight axis running 100-900."""
    if low == high:
        return weight_label(round(low))
    return f"{weight_label(round(low)).split(' ')[0]}-{weight_label(round(high)).split(' ')[0]}"


def width_label(width: int) -> str:
    return WIDTH_NAMES.get(width, str(width))


def script_label(code: str) -> str:
    name = script_name(code, default=None)
    return f"{name} ({code})" if name else code


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    raise AssertionError("unreachable")


def table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    """Left-aligned columns separated by two spaces."""
    cells = [[str(h) for h in headers]] + [["" if c is None else str(c) for c in row] for row in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in cells]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)
