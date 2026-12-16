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
from .display import human_size, script_label, table, weight_label, width_label
from .indexer import IndexReport, index_directory, quiet_font_warnings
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

    p = sub.add_parser("list", help="list indexed faces")
    p.add_argument("--family", help="only families whose name contains this text")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_list)

    p = sub.add_parser("show", help="everything known about one face")
    p.add_argument("face", help="face id (from `list`) or PostScript name")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_show)

    p = sub.add_parser("stats", help="summary of the index")
    p.add_argument("--errors", action="store_true", help="also list files that failed to load")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(handler=cmd_stats)

    return parser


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
    faces = store.faces(family=args.family)
    if args.json:
        _print_json([_face_summary(f) for f in faces])
        return 0
    if not faces:
        print("no faces indexed" if not args.family else "no matching faces")
        return 0
    rows = [
        (
            f.id,
            f.face.family,
            f.face.subfamily,
            weight_label(f.face.weight),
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
    if args.json:
        data = _face_summary(indexed)
        data.update(
            coverage=[list(r) for r in face.coverage],
            scripts=[asdict(s) for s in face.scripts],
            axes=[asdict(a) for a in face.axes],
            instances=[asdict(i) for i in face.instances],
            features=face.features,
        )
        _print_json(data)
        return 0

    fields = [
        ("Full name", face.full_name),
        ("Family", face.family),
        ("Style", face.subfamily),
        ("PostScript", face.postscript_name),
        ("Version", face.version),
        ("Vendor", face.vendor),
        ("Weight", weight_label(face.weight)),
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
