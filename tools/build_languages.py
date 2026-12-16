"""Regenerate src/specimen/data/languages.json from the gflanguages package.

The gflanguages data (Google Fonts, Apache-2.0, built on Unicode CLDR)
lists, for each language, its "base" exemplar characters: the letters a
reader expects to find in any text of that language. We keep only what the
indexer needs: name, script, population and the required codepoints as
compact ranges.

    pip install gflanguages
    python tools/build_languages.py
"""

from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[1] / "src" / "specimen" / "data" / "languages.json"


def exemplar_codepoints(text: str) -> set[int]:
    """Codepoints required by a CLDR exemplar string.

    Tokens are separated by spaces. `{xy}` is a cluster (every codepoint of
    it is needed), `a-z` is a range, anything else is a run of characters.
    Exemplars are NFC: a precomposed letter counts as one codepoint.
    """
    needed: set[int] = set()
    for token in text.split():
        if token.startswith("{") and token.endswith("}"):
            token = token[1:-1]
        token = unicodedata.normalize("NFC", token)
        if len(token) == 3 and token[1] == "-":
            needed.update(range(ord(token[0]), ord(token[2]) + 1))
        else:
            needed.update(ord(ch) for ch in token)
    # Spaces and controls never decide support.
    return {cp for cp in needed if not unicodedata.category(chr(cp)).startswith(("Z", "C"))}


def to_ranges(codepoints: set[int]) -> str:
    parts: list[str] = []
    ordered = sorted(codepoints)
    start = prev = ordered[0]
    for cp in ordered[1:] + [None]:
        if cp is not None and cp == prev + 1:
            prev = cp
            continue
        parts.append(f"{start:X}" if start == prev else f"{start:X}-{prev:X}")
        if cp is not None:
            start = prev = cp
    return " ".join(parts)


def _version() -> str:
    from importlib.metadata import version

    return version("gflanguages")


def main() -> int:
    import gflanguages

    languages = {}
    for lang_id, lang in sorted(gflanguages.LoadLanguages().items()):
        base = lang.exemplar_chars.base
        if not base:
            continue
        codepoints = exemplar_codepoints(base)
        if not codepoints:
            continue
        languages[lang_id] = {
            "name": lang.preferred_name or lang.name,
            "autonym": lang.autonym,
            "script": lang.script,
            "population": lang.population,
            "codepoints": to_ranges(codepoints),
        }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": f"gflanguages {_version()}",
        "license": "Apache-2.0, data derived from Unicode CLDR",
        "languages": languages,
    }
    # One language per line keeps regenerated diffs readable.
    lines = [
        f"  {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
        for key, value in payload.items()
        if key != "languages"
    ]
    entries = ",\n".join(
        f"    {json.dumps(lang_id)}: {json.dumps(data, ensure_ascii=False)}"
        for lang_id, data in languages.items()
    )
    lines.append(f'  "languages": {{\n{entries}\n  }}')
    OUTPUT.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
    print(f"{len(languages)} languages written to {OUTPUT}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
