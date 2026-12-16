"""Sample text for each script, and the characters a page needs from a face."""

from __future__ import annotations

from ..coverage import core_letters
from ..models import FontFace

# Pangrams and classic sample lines, keyed by ISO 15924 script code. A face
# that supports a script with no entry here shows the script's basic letters.
PANGRAMS: dict[str, str] = {
    "Latn": "Portez ce vieux whisky au juge blond qui fume",
    "Cyrl": "Съешь же ещё этих мягких французских булок, да выпей чаю",
    "Grek": "Ξεσκεπάζω την ψυχοφθόρα βδελυγμία",
    "Hebr": "דג סקרן שט בים מאוכזב ולפתע מצא חברה",
    "Arab": "نص حكيم له سر قاطع وذو شأن عظيم مكتوب على ثوب أخضر ومغلف بجلد أزرق",
    "Deva": "ऋषियों को सताने वाले दुष्ट राक्षसों के राजा रावण का सर्वनाश करने वाले विष्णु",
    "Thai": "เป็นมนุษย์สุดประเสริฐเลิศคุณค่า กว่าบรรดาฝูงสัตว์เดรัจฉาน",
    "Hira": "いろはにほへと ちりぬるを わかよたれそ つねならむ",
    "Kana": "イロハニホヘト チリヌルヲ ワカヨタレソ ツネナラム",
    "Hani": "天地玄黃 宇宙洪荒 日月盈昃 辰宿列張",
    "Hang": "다람쥐 헌 쳇바퀴에 타고파",
}

# Scripts that live together in one writing system: a Japanese face is shown
# with kana, not with a Chinese line, even though it also supports Han.
_PREFERRED_OVER = {"Hira": {"Kana", "Hani"}}

# Shown for faces that support no script with letters (symbols, emoji...).
FALLBACK_SAMPLE = "0123456789 !?&@#%"

# Characters every page offers on top of the samples: digits, punctuation
# and the letters people type to try a font.
_EXTRA = (
    "0123456789 .,:;!?¡¿'\"‘’“”«»‹›()[]{}&@#%*+-–—=/\\|<>_~^$€£¥¢§¶©®™°…·•"
)


def samples_for(face: FontFace, max_lines: int = 3) -> list[tuple[str, str]]:
    """``(script, text)`` lines to show for a face, most significant script first."""
    supported = [s.script for s in face.scripts if s.supported]
    hidden: set[str] = set()
    for script, covers in _PREFERRED_OVER.items():
        if script in supported:
            hidden |= covers
    lines = []
    for script in supported:
        if script in hidden:
            continue
        lines.append((script, PANGRAMS.get(script) or _letters(script)))
        if len(lines) == max_lines:
            break
    if not lines:
        lines.append(("Zyyy", _mapped_sample(face)))
    return lines


def page_characters(face: FontFace, samples: list[tuple[str, str]], extra_text: str = "") -> set[int]:
    """Characters to keep when subsetting a face for the page.

    The samples, any text the page will display, and the basic letters of
    each supported alphabetic script, so visitors can type their own text.
    Han and Hangul are too large to keep whole; only the samples are kept.
    """
    chars = {ord(c) for _, text in samples for c in text}
    chars |= {ord(c) for c in extra_text}
    chars |= {ord(c) for c in _EXTRA}
    cores = core_letters()
    for s in face.scripts:
        if s.supported and s.script in cores:
            chars |= cores[s.script]
            if s.script == "Latn":
                chars |= set(range(0xC0, 0x180))  # accented Latin-1 and Extended-A
    return chars


def _letters(script: str, limit: int = 40) -> str:
    letters = sorted(core_letters().get(script, ()))
    return "".join(chr(cp) for cp in letters[:limit])


def _mapped_sample(face: FontFace, limit: int = 24) -> str:
    """A run of characters the face actually maps, for symbol and emoji fonts."""
    picked: list[str] = []
    for first, last in face.coverage:
        for cp in range(max(first, 0x21), last + 1):
            if chr(cp).isprintable() and not chr(cp).isspace():
                picked.append(chr(cp))
                if len(picked) == limit:
                    return " ".join(picked)
    return " ".join(picked) or FALLBACK_SAMPLE
