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

## Search

`specimen search` (an alias of `list`) narrows the list; every option must
match:

```sh
specimen search --script Devanagari --weight bold
specimen search --text "Ŀl·l ẞ" --mono          # can set this text
specimen search --char U+20B9 --char U+20BD     # has ₹ and ₽
specimen search --axis opsz --italic            # optical sizes, italic
specimen search --feature smcp --feature onum   # small caps and oldstyle figures
specimen search --color --json
specimen search --lang vi --lang yo             # can set Vietnamese and Yoruba
```

Variable fonts match on their whole design space: `--weight 700` finds a
font whose `wght` axis runs from 100 to 900, `--width condensed` one whose
`wdth` axis reaches 75 %, and `--italic` one with an `ital` or negative `slnt`
axis. Weights and widths take numbers, names (`light`, `semibold`,
`condensed`) or ranges (`300-500`, `condensed-normal`).

## Families and duplicates

```
$ specimen families --name inter
FAMILY         FACES  WEIGHTS     SLOPE           KIND    FORMAT   SCRIPTS
Inter          20     Thin-Black  upright+italic  mixed   otf,ttf  Latn Grek Cyrl
Inter Display  18     Thin-Black  upright+italic  static  otf      Latn Grek Cyrl
```

`specimen duplicates` reports three things worth cleaning up:

- the same file stored at several paths;
- one PostScript name carried by different files, usually two versions of a
  font installed side by side (applications then pick one at random);
- static faces that a variable face of the same family can produce: same
  slope, weight inside its `wght` axis, and every character of the static
  face present in the variable one (private-use characters aside).

## Specimen page

`specimen page` writes one HTML file that shows the matching faces, grouped
by family. It takes the same filters as `search`.

```sh
specimen page -o fonts.html
specimen page --variable --title "Variable fonts" -o variable.html
specimen page --script Arabic --sample "ﷺ"
```

Each face is embedded as a WOFF2 subset of the characters the page needs
(its samples, the basic letters of its scripts, digits and punctuation), so
the file opens anywhere, with no server and no access to the original
fonts. Every face shows a sample line in each script it supports; text can
be typed into any sample or into the bar at the top. Variable faces get one
slider per axis and buttons for their named instances, and families with
optional OpenType features (small caps, stylistic sets, figure styles...)
get switches for them.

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

## Language support

Script support says a face has Latin letters; language support says whether
those are the right ones. A face can set a language when it maps every
letter of that language's alphabet, its CLDR *base exemplar* characters:
French needs é, è, ç and œ, Vietnamese needs ơ, ư and the stacked tone marks,
Yoruba needs ẹ and ọ.

```sh
specimen languages                          # what the whole index can set
specimen languages --script Cyrl --limit 10
specimen languages Inter-Regular            # what one face can set
specimen show Inter-Regular --lang vi --lang ka   # and what it lacks
specimen search --lang pt-BR --mono
```

Languages are named by code (`fr`, `pt-BR`, `sr_Cyrl`), English name
(`French`) or their own name (`français`). A bare code picks the script most
of its speakers use.

The character sets cover 1 068 languages and come from Google Fonts'
[language data](https://github.com/googlefonts/lang) (Apache 2.0, built on
Unicode CLDR). They ship as `src/specimen/data/languages.json`;
`tools/build_languages.py` regenerates that file from the `gflanguages`
package.

## Layout

```
src/specimen/
  models.py     plain records: FontFile, FontFace, Axis, ScriptCoverage...
  formats.py    format detection from magic bytes
  reader.py     fontTools -> FontFace (the only module touching font tables)
  coverage.py   code point ranges, script statistics and support rules
  languages.py  per-language character sets and support checks
  data/         languages.json, generated by tools/build_languages.py
  query.py      search criteria, parsing of their values, SQL conditions
  scanner.py    directory walk and file fingerprints
  store.py      SQLite schema and queries
  indexer.py    plan (compare disk and index) then apply
  display.py    labels and tables for the terminal
  families.py   family summaries and duplicate detection
  page/         specimen page: samples, subsetting, HTML rendering
  cli.py        argparse commands
```

## Tests

```sh
pytest                     # everything
pytest -m "not system"     # skip the test that reads /usr/share/fonts
```

Most tests build small fonts on the fly with fontTools' `FontBuilder`
(`tests/fontfactory.py`), so they need no font files.
