# specimen

Index the fonts on disk into a SQLite catalogue you can query.

specimen walks a directory, reads every font it finds (TrueType, OpenType/CFF,
WOFF, WOFF2 and TTC/OTC collections) and records what each face is:

- names: family, style, full name, PostScript name, version, vendor;
- design: weight and width classes, italic, monospaced;
- glyphs: glyph count and the exact Unicode characters mapped;
- scripts: characters per Unicode script, and which scripts are supported;
- variation axes and named instances for variable fonts;
- color technologies (COLRv0/v1, SVG, CBDT, sbix);
- OpenType layout features (`liga`, `smcp`, `ss01`...).

Indexing is incremental. Files whose size and modification time have not
changed are skipped, files that were only touched are recognised by their
SHA-256, moved files keep their entries, and files that disappeared are
removed. Damaged files are recorded with the reason and not retried until
they change.

## Install

```sh
pip install -e .            # Python 3.10+
pip install -e '.[test]'    # with pytest
```

## Use

```sh
specimen index ~/Library/Fonts /usr/share/fonts
specimen list
specimen list --family mono --json
specimen show JetBrainsMono-Regular     # PostScript name or id from `list`
specimen stats --errors
```

```
$ specimen show Nabla-Regular
Full name:    Nabla Regular
Family:       Nabla
Vendor:       TYPT
Flags:        variable,color
Color:        COLRv1 SVG
Glyphs:       3655
...
Axes:
  EDPT  Extrusion Depth  0 .. 100 .. 200
  EHLT  Edge Highlight   0 .. 12 .. 24
```

The index lives at `$SPECIMEN_DB`, or `~/.local/share/specimen/index.db`
(following `$XDG_DATA_HOME`). Pass `--db PATH` to use another file.

`index` reads fonts in parallel (`-j N`, one process per core by default).
Indexing a directory only ever removes entries under that directory, so one
index can hold several font folders refreshed independently. Symbolic links
whose target is already in the walk are skipped, so aliases are not counted
twice.

## Script support

For each face, specimen counts the characters it maps in every Unicode script
(ISO 15924 codes such as `Latn`, `Cyrl`, `Deva`). Digits, punctuation and
combining marks belong to no particular script and are left out.

A script is marked **supported** when the face maps at least 95 % of that
script's basic letters (A–Z and a–z for Latin, А–я for Cyrillic, the
consonants and independent vowels for Indic scripts, the kana for Japanese...).
Han and Hangul are too large for a fixed set: 2 000 characters count as
support. Scripts without a defined set need half of their assigned characters.

## Layout

```
src/specimen/
  models.py     plain records: FontFile, FontFace, Axis, ScriptCoverage...
  formats.py    format detection from magic bytes
  reader.py     fontTools -> FontFace (the only module touching font tables)
  coverage.py   code point ranges, script statistics and support rules
  scanner.py    directory walk and file fingerprints
  store.py      SQLite schema and queries
  indexer.py    plan (compare disk and index) then apply
  display.py    labels and tables for the terminal
  cli.py        argparse commands
```

## Tests

```sh
pytest                     # everything
pytest -m "not system"     # skip the test that reads /usr/share/fonts
```

Most tests build small fonts on the fly with fontTools' `FontBuilder`
(`tests/fontfactory.py`), so they need no font files.
