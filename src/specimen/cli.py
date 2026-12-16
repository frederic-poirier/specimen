"""Command-line interface: ``specimen index|list|show|stats``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .coverage import format_ranges
from .display import (
    human_size,
    script_label,
    table,
    weight_label,
    weight_range_label,
    width_label,
)
from .families import find_duplicates, summarize_families
from .languages import (
    Language,
    all_languages,
    coverage_set,
    missing_characters,
    search_languages,
    supported_languages,
)
from .indexer import IndexReport, index_directory, quiet_font_warnings
from .query import (
    FaceQuery,
    QueryError,
    parse_codepoint,
    parse_language,
    parse_script,
    parse_tag,
    parse_weight,
    parse_width,
    text_codepoints,
)
from .store import IndexedFace, Store


def default_db_path() -> Path:
    """``$SPECIMEN_DB``, else ``$XDG_DATA_HOME/specimen/index.db``."""
    if env := os.environ.get("SPECIMEN_DB"):
        return Path(env).expanduser()
    data_home = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(data_home) / "specimen" / "index.db"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="specimen", description="Index and query local fonts.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="index file (default: $SPECIMEN_DB or ~/.local/share/specimen/index.db)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("index", help="scan directories and update the index")
    p.add_argument("paths", nargs="+", type=Path, metavar="PATH")
    p.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1, help="parallel readers")
    p.add_argument("-q", "--quiet", action="store_true", help="print nothing but errors")
    p.set_defaults(handler=cmd_index)

    p = sub.add_parser(
        "list",
        aliases=["search"],
        help="list or search indexed faces",
        description="List indexed faces. Every option narrows the list; all must match.",
    )
    _add_filters(p)
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_list)

    p = sub.add_parser("show", help="everything known about one face")
    p.add_argument("face", help="face id (from `list`) or PostScript name")
    p.add_argument("--lang", action="append", default=[], type=_arg(parse_language),
                   metavar="LANG", help="say whether the face can set LANG, and what it lacks")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_show)

    p = sub.add_parser(
        "languages",
        help="languages the index can set, or one face can",
        description="Without FACE: every language with the number of indexed faces that "
        "can set it. With FACE: the languages that face can set. A face can set a "
        "language when it has every letter of the language's alphabet (CLDR exemplars).",
    )
    p.add_argument("face", nargs="?", help="face id (from `list`) or PostScript name")
    p.add_argument("--script", type=_arg(parse_script), metavar="SCRIPT",
                   help="only languages written in SCRIPT")
    p.add_argument("--search", metavar="TEXT", help="only languages whose name contains TEXT")
    p.add_argument("--all", action="store_true",
                   help="also list languages no indexed face can set")
    p.add_argument("--limit", type=int, metavar="N", help="at most N languages")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_languages)

    p = sub.add_parser(
        "page",
        help="write an HTML specimen page",
        description="Write one self-contained HTML page showing the matching faces. "
        "Each face is embedded as a WOFF2 subset of the characters the page uses.",
    )
    _add_filters(p)
    p.add_argument("-o", "--output", type=Path, default=Path("specimen.html"),
                   help="file to write (default: specimen.html)")
    p.add_argument("--title", default="Specimen", help="page title")
    p.add_argument("--sample", default="", metavar="TEXT",
                   help="extra characters to embed so they can be typed on the page")
    p.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1, help="parallel subsetters")
    p.set_defaults(handler=cmd_page)

    p = sub.add_parser("families", help="one line per family")
    p.add_argument("--name", "--family", dest="name", metavar="TEXT",
                   help="family, full or PostScript name contains TEXT")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_families)

    p = sub.add_parser(
        "duplicates",
        help="files indexed twice, clashing PostScript names, redundant static faces",
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_duplicates)

    p = sub.add_parser("stats", help="summary of the index")
    p.add_argument("--errors", action="store_true", help="also list files that failed to load")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_stats)

    return parser


def _add_filters(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("filters")
    g.add_argument("--name", "--family", dest="name", metavar="TEXT",
                   help="family, full or PostScript name contains TEXT")
    g.add_argument("--script", action="append", default=[], type=_arg(parse_script),
                   metavar="SCRIPT", help="supports a script: code (Cyrl) or name (Cyrillic)")
    g.add_argument("--lang", action="append", default=[], type=_arg(parse_language),
                   metavar="LANG", help="can set a language: fr, vi, pt-BR, sr_Cyrl, Yoruba")
    g.add_argument("--text", metavar="TEXT", help="has a glyph for every character of TEXT")
    g.add_argument("--char", action="append", default=[], type=_arg(parse_codepoint),
                   metavar="CHAR", help="has this character: U+20AC, 20AC or €")
    g.add_argument("--weight", type=_arg(parse_weight), metavar="W",
                   help="weight or range: 700, bold, 300-500 (variable fonts match their range)")
    g.add_argument("--width", type=_arg(parse_width), metavar="W",
                   help="width class 1-9 or name, optionally a range: condensed-normal")
    slope = g.add_mutually_exclusive_group()
    slope.add_argument("--italic", dest="italic", action="store_const", const=True,
                       help="italic or oblique (or a variable font that can slant)")
    slope.add_argument("--upright", dest="italic", action="store_const", const=False)
    g.add_argument("--mono", dest="monospace", action="store_const", const=True,
                   help="monospaced")
    g.add_argument("--proportional", dest="monospace", action="store_const", const=False)
    kind = g.add_mutually_exclusive_group()
    kind.add_argument("--variable", dest="variable", action="store_const", const=True)
    kind.add_argument("--static", dest="variable", action="store_const", const=False)
    g.add_argument("--color", dest="color", action="store_const", const=True,
                   help="has color glyphs (COLR, SVG, CBDT or sbix)")
    g.add_argument("--axis", action="append", default=[], type=_arg(parse_tag), metavar="TAG",
                   help="has a variation axis: wght, opsz, GRAD...")
    g.add_argument("--feature", action="append", default=[], type=_arg(parse_tag), metavar="TAG",
                   help="has an OpenType feature: smcp, ss01, tnum...")
    g.add_argument("--limit", type=int, metavar="N", help="at most N results")


def _arg(parse):
    """Wrap a query parser so argparse reports its errors as usage errors."""

    def convert(text: str):
        try:
            return parse(text)
        except QueryError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None

    convert.__name__ = parse.__name__.removeprefix("parse_")
    return convert


def query_from_args(args: argparse.Namespace) -> FaceQuery:
    codepoints = set(args.char)
    if args.text:
        codepoints |= text_codepoints(args.text)
    return FaceQuery(
        name=args.name,
        scripts=args.script,
        codepoints=codepoints,
        languages=args.lang,
        weight=args.weight,
        width=args.width,
        italic=args.italic,
        monospace=args.monospace,
        variable=args.variable,
        color=args.color,
        axes=args.axis,
        features=args.feature,
        limit=args.limit,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    quiet_font_warnings()
    db_path = args.db or default_db_path()
    try:
        with Store(db_path) as store:
            return args.handler(store, args)
    except BrokenPipeError:
        # Output piped into `head` and the like: stop quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


# -- commands ----------------------------------------------------------------


def cmd_index(store: Store, args: argparse.Namespace) -> int:
    status = 0
    for path in args.paths:
        if not path.exists():
            print(f"specimen: {path}: no such file or directory", file=sys.stderr)
            status = 1
            continue
        progress = None if args.quiet or not sys.stderr.isatty() else _progress
        report = index_directory(store, path, jobs=args.jobs, progress=progress)
        if progress:
            print(file=sys.stderr)
        if not args.quiet:
            print(_report_line(report))
        for failed_path, reason in report.failed:
            print(f"  could not read {failed_path}: {reason}", file=sys.stderr)
    return status


def cmd_list(store: Store, args: argparse.Namespace) -> int:
    query = query_from_args(args)
    faces = store.search(query)
    if args.json:
        _print_json([_face_summary(f) for f in faces])
        return 0
    if not faces:
        print("no faces indexed" if query.is_empty() else "no matching faces")
        return 1 if not query.is_empty() else 0
    rows = [
        (
            f.id,
            f.face.family,
            f.face.subfamily,
            weight_range_label(*f.weight_range) if f.weight_range else weight_label(f.face.weight),
            _flags(f),
            f.face.glyph_count,
        )
        for f in faces
    ]
    print(table(("ID", "FAMILY", "STYLE", "WEIGHT", "FLAGS", "GLYPHS"), rows))
    return 0


def cmd_show(store: Store, args: argparse.Namespace) -> int:
    indexed = store.find_face(args.face)
    if indexed is None:
        print(f"specimen: no face matches {args.face!r}", file=sys.stderr)
        return 1
    face = indexed.face
    codepoints = coverage_set(face.coverage)
    languages = supported_languages(codepoints)
    checks = [_language_check(all_languages()[lang_id], codepoints) for lang_id in args.lang]
    if args.json:
        data = _face_summary(indexed)
        data.update(
            languages=[lang.id for lang in languages],
            coverage=[list(r) for r in face.coverage],
            scripts=[asdict(s) for s in face.scripts],
            axes=[asdict(a) for a in face.axes],
            instances=[asdict(i) for i in face.instances],
            features=face.features,
        )
        if checks:
            data["language_checks"] = checks
        _print_json(data)
        return 0

    fields = [
        ("Full name", face.full_name),
        ("Family", face.family),
        ("Style", face.subfamily),
        ("PostScript", face.postscript_name),
        ("Version", face.version),
        ("Vendor", face.vendor),
        ("Weight", weight_label(face.weight)
         + (f", axis {weight_range_label(*indexed.weight_range)}" if indexed.weight_range else "")),
        ("Width", width_label(face.width)),
        ("Flags", _flags(indexed) or "-"),
        ("Color", " ".join(face.color_formats)),
        ("Glyphs", face.glyph_count),
        ("Code points", face.codepoint_count),
        ("File", indexed.path + (f" #{face.face_index}" if face.face_index else "")),
        ("Format", indexed.format.value if indexed.format else "?"),
    ]
    for label, value in fields:
        if value not in (None, ""):
            print(f"{label + ':':13} {value}")

    supported = [s for s in face.scripts if s.supported]
    partial = [s for s in face.scripts if not s.supported]
    if supported:
        print("\nScripts:")
        for s in supported:
            print(f"  {script_label(s.script):32} {s.count:6} characters")
    if partial:
        names = ", ".join(f"{s.script} ({s.count})" for s in partial[:12])
        more = f" and {len(partial) - 12} more" if len(partial) > 12 else ""
        print(f"Partly covered: {names}{more}")
    if languages:
        names = ", ".join(lang.name for lang in languages[:10])
        more = f" and {len(languages) - 10} more" if len(languages) > 10 else ""
        print(f"\nLanguages: {len(languages)}, most spoken first: {names}{more}")
    for check in checks:
        if check["supported"]:
            print(f"{check['name']}: supported")
        else:
            missing = check["missing"]
            shown = " ".join(missing[:30]) + (" ..." if len(missing) > 30 else "")
            print(f"{check['name']}: missing {len(missing)} of {check['needed']}: {shown}")
    if face.axes:
        print("\nAxes:")
        width = max(len(a.name) for a in face.axes)
        for a in face.axes:
            print(f"  {a.tag}  {a.name:{width}}  {a.minimum:g} .. {a.default:g} .. {a.maximum:g}")
    if face.instances:
        print(f"\nNamed instances: {', '.join(i.name for i in face.instances)}")
    if face.features:
        print(f"\nFeatures: {' '.join(face.features)}")
    if face.coverage:
        ranges = format_ranges(face.coverage)
        print(f"\nCoverage: {ranges if len(ranges) < 400 else ranges[:400] + ' ...'}")
    return 0


def _language_check(lang: Language, codepoints: frozenset[int]) -> dict[str, object]:
    missing = missing_characters(lang, codepoints)
    return {
        "id": lang.id,
        "name": lang.name,
        "supported": not missing,
        "needed": len(lang.codepoints),
        "missing": [chr(cp) for cp in missing],
    }


def cmd_languages(store: Store, args: argparse.Namespace) -> int:
    pool: list[Language] = (
        search_languages(args.search) if args.search else list(all_languages().values())
    )
    if args.script:
        pool = [lang for lang in pool if lang.script == args.script]

    if args.face:
        indexed = store.find_face(args.face)
        if indexed is None:
            print(f"specimen: no face matches {args.face!r}", file=sys.stderr)
            return 1
        rows = [(lang, None) for lang in supported_languages(coverage_set(indexed.face.coverage), pool)]
    else:
        faces = [coverage_set(ranges) for ranges in store.coverage_by_face().values()]
        rows = [(lang, sum(1 for cps in faces if lang.codepoints <= cps)) for lang in pool]
        if not args.all:
            rows = [(lang, count) for lang, count in rows if count]
        # Most widely available first, then most spoken.
        rows.sort(key=lambda row: -row[1])
    if args.limit is not None:
        rows = rows[: args.limit]

    if args.json:
        _print_json([
            {
                "id": lang.id,
                "name": lang.name,
                "autonym": lang.autonym,
                "script": lang.script,
                "population": lang.population,
                **({} if count is None else {"faces": count}),
            }
            for lang, count in rows
        ])
        return 0
    if not rows:
        print("no language matches", file=sys.stderr)
        return 1
    headers = ["ID", "LANGUAGE", "AUTONYM", "SPEAKERS"] + ([] if args.face else ["FACES"])
    body = [
        [lang.id, lang.name, lang.autonym, _population_label(lang.population)]
        + ([] if count is None else [str(count)])
        for lang, count in rows
    ]
    print(table(headers, body))
    return 0


def _population_label(population: int) -> str:
    if population >= 1_000_000:
        return f"{population / 1_000_000:.0f}M"
    if population >= 1_000:
        return f"{population / 1_000:.0f}k"
    return str(population) if population else "-"


def cmd_page(store: Store, args: argparse.Namespace) -> int:
    from .page import gather, render  # fontTools.subset is slow to import

    query = query_from_args(args)
    progress = None
    if sys.stderr.isatty():
        def progress(done: int, total: int) -> None:
            print(f"\r\033[K[{done}/{total}] embedding fonts", end="", file=sys.stderr, flush=True)

    page = gather(store, query, title=args.title, text=args.sample, jobs=args.jobs, progress=progress)
    if progress:
        print(file=sys.stderr)
    if not page.families:
        print("no matching faces", file=sys.stderr)
        return 1
    html = render(page)
    args.output.write_text(html, encoding="utf-8")
    failed = [face for family in page.families for face in family.faces if face.error]
    print(f"{args.output}: {len(page.families)} families, {page.face_count} faces, "
          f"{human_size(len(html.encode()))}")
    for face in failed:
        print(f"  could not embed {face.full_name}: {face.error}", file=sys.stderr)
    return 0


def cmd_families(store: Store, args: argparse.Namespace) -> int:
    summaries = summarize_families(store, args.name)
    if args.json:
        _print_json([
            {
                "family": s.name,
                "faces": s.faces,
                "files": s.files,
                "weights": s.weights,
                "weight_range": list(s.weight_range) if s.weight_range else None,
                "upright": s.upright,
                "italic": s.italic,
                "variable_faces": s.variable_faces,
                "formats": s.formats,
                "scripts": s.scripts,
            }
            for s in summaries
        ])
        return 0
    if not summaries:
        print("no families indexed" if not args.name else "no matching families")
        return 0 if not args.name else 1
    rows = []
    for s in summaries:
        low, high = s.weight_span
        weights = weight_range_label(low, high)
        slopes = "+".join(label for label, on in (("upright", s.upright), ("italic", s.italic)) if on)
        kind = ("variable" if s.variable_faces == s.faces
                else "static" if not s.variable_faces else "mixed")
        scripts = " ".join(s.scripts[:6]) + (" …" if len(s.scripts) > 6 else "")
        rows.append((s.name, s.faces, weights, slopes, kind, ",".join(s.formats), scripts))
    print(table(("FAMILY", "FACES", "WEIGHTS", "SLOPE", "KIND", "FORMAT", "SCRIPTS"), rows))
    return 0


def cmd_duplicates(store: Store, args: argparse.Namespace) -> int:
    report = find_duplicates(store)
    if args.json:
        _print_json({
            "same_files": [{"sha256": d.sha256, "paths": d.paths} for d in report.same_files],
            "same_postscript_names": [
                {"postscript_name": d.postscript_name,
                 "faces": [{"id": f.id, "path": f.path, "version": f.face.version} for f in d.faces]}
                for d in report.same_names
            ],
            "covered_by_variable": [
                {"static": {"id": c.static.id, "path": c.static.path, "full_name": c.static.face.full_name},
                 "variable": {"id": c.variable.id, "path": c.variable.path}}
                for c in report.covered
            ],
        })
        return 0
    if report.empty:
        print("no duplicates")
        return 0
    if report.same_files:
        print(f"Same file at several paths ({len(report.same_files)}):")
        for d in report.same_files:
            print(f"  {d.sha256[:12]}")
            for path in d.paths:
                print(f"    {path}")
    if report.same_names:
        print(f"\nOne PostScript name, different files ({len(report.same_names)}):")
        for d in report.same_names:
            print(f"  {d.postscript_name}")
            for f in d.faces:
                print(f"    {f.face.version or '?':32} {f.path}")
    if report.covered:
        print(f"\nStatic faces a variable face can replace ({len(report.covered)}):")
        for c in report.covered:
            print(f"  {c.static.face.full_name:36} {c.static.path}")
            print(f"  {'':36} -> {c.variable.path}")
    return 0


def cmd_stats(store: Store, args: argparse.Namespace) -> int:
    stats = store.stats()
    if args.json:
        if args.errors:
            stats["errors"] = [{"path": p, "error": e} for p, e in store.errors()]
        _print_json(stats)
        return 0
    print(f"{stats['files']} files ({human_size(stats['bytes'])}), "
          f"{stats['faces']} faces in {stats['families']} families")
    print(f"variable: {stats['variable_faces']}  monospace: {stats['monospace_faces']}  "
          f"italic: {stats['italic_faces']}  color: {stats['color_faces']}")
    if stats["formats"]:
        print("formats: " + ", ".join(f"{k} {v}" for k, v in stats["formats"].items()))
    if stats["top_scripts"]:
        print("faces per supported script:")
        for code, count in stats["top_scripts"].items():
            print(f"  {script_label(code):32} {count}")
    if stats["files_with_errors"]:
        print(f"{stats['files_with_errors']} files could not be read"
              + ("" if args.errors else " (see --errors)"))
        if args.errors:
            for path, error in store.errors():
                print(f"  {path}: {error}")
    return 0


# -- helpers -----------------------------------------------------------------


def _flags(indexed: IndexedFace) -> str:
    face = indexed.face
    flags = []
    if face.italic:
        flags.append("italic")
    if face.monospace:
        flags.append("mono")
    if indexed.is_variable:
        flags.append("variable")
    if face.color_formats:
        flags.append("color")
    return ",".join(flags)


def _face_summary(indexed: IndexedFace) -> dict[str, object]:
    face = indexed.face
    return {
        "id": indexed.id,
        "path": indexed.path,
        "format": indexed.format.value if indexed.format else None,
        "face_index": face.face_index,
        "family": face.family,
        "subfamily": face.subfamily,
        "full_name": face.full_name,
        "postscript_name": face.postscript_name,
        "version": face.version,
        "vendor": face.vendor,
        "weight": face.weight,
        "width": face.width,
        "italic": face.italic,
        "monospace": face.monospace,
        "variable": indexed.is_variable,
        "weight_range": list(indexed.weight_range) if indexed.weight_range else None,
        "glyph_count": face.glyph_count,
        "codepoint_count": face.codepoint_count,
        "color_formats": face.color_formats,
    }


def _report_line(report: IndexReport) -> str:
    parts = [
        f"{n} {label}"
        for n, label in (
            (report.added, "added"),
            (report.updated, "updated"),
            (report.moved, "moved"),
            (report.removed, "removed"),
            (report.unchanged, "unchanged"),
            (len(report.failed), "failed"),
        )
        if n
    ]
    return f"{report.root}: {', '.join(parts) or 'no font files'}"


def _progress(done: int, total: int, path: str) -> None:
    name = Path(path).name
    print(f"\r\033[K[{done}/{total}] {name[:60]}", end="", file=sys.stderr, flush=True)


def _print_json(data: object) -> None:
    json.dump(data, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    sys.exit(main())
