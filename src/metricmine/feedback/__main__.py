"""The command door: the same code as the server's prepare_feedback tool,
for anyone with the repository and no agent at all.

    python -m metricmine.feedback prepare --field invoice_lines.quantity --kind rule_wanted \\
        --claim "..." --query "select * from gold.mart_invoice_lines_typed where ..." [--db <served file>] [--out <file>]
    python -m metricmine.feedback verify --build <warehouse.duckdb> --message <file> \\
        [--key-field <category>.<column>] [--key-kind <kind>] [--key-count <n>] [--json <out>]

prepare prints the message (and writes it to --out when asked, the one
write a person requests); verify prints its measurement lines. The
served file for prepare resolves as the server does: MM_SERVE_DB, then
demo/demo.duckdb, or --db. Exit 0 whenever a command ran; a refused
prepare prints REFUSED with the reason and the remedy and exits 2; a
file the door cannot open or read prints ERROR with the reason and the
remedy and exits 2. Both end on one line that names what would pass.

A file the door writes is written as its encoded bytes, never through
the platform's text mode, so the message a person sends and the report a
producer keeps read the same bytes on every platform (F-75's rule).
"""

from __future__ import annotations

import argparse
import sys
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path

import duckdb

from metricmine.query import GoldWarehouse
from metricmine.tasks import command

from .layout import fold
from .prepare import FeedbackRefused, prepare, render
from .verify import print_report, report_json, verify


class DoorError(Exception):
    """A file the door could not open or read: what failed, and what would pass."""

    def __init__(self, reason: str, remedy: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.remedy = remedy


def _version() -> str:
    try:
        return package_version("metricmine")
    except PackageNotFoundError:  # pragma: no cover
        return "0.0.0"


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return fold(text.splitlines()[0]) if text else type(exc).__name__


def _write_bytes(path: str, text: str) -> None:
    """The text as its UTF-8 bytes: no newline translation on any platform."""
    try:
        Path(path).write_bytes(text.encode("utf-8"))
    except OSError as exc:
        raise DoorError(
            f"the file {Path(path).name!r} could not be written ({type(exc).__name__})",
            "name a path in a folder that exists and that you may write to",
        ) from exc


def _built_file_remedy(flag: str) -> str:
    return (
        f"pass {flag} a gold database: restore the release asset with `{command('demo-fetch')}`"
        f" or build one with `{command('demo')}`"
    )


def _prepare(a: argparse.Namespace) -> int:
    try:
        wh = GoldWarehouse(path=a.db)
    except FileNotFoundError as exc:
        raise DoorError("the served file was not found", _built_file_remedy("--db")) from exc
    except ValueError as exc:
        raise DoorError(_first_line(exc), "unset MM_SERVE_SCOPE, or set it to gold or all") from exc
    except duckdb.Error as exc:
        raise DoorError(
            f"the served file could not be opened read-only ({type(exc).__name__}: {_first_line(exc)})",
            _built_file_remedy("--db"),
        ) from exc
    with wh:
        try:
            prepared = prepare(wh, a.field, a.kind, a.claim, a.query, _version())
        except FeedbackRefused as exc:
            print(f"REFUSED: {exc.reason}. Remedy: {exc.remedy}")
            return 2
        except duckdb.Error as exc:
            raise DoorError(
                f"the served file does not read as a gold star ({type(exc).__name__}: {_first_line(exc)})",
                _built_file_remedy("--db"),
            ) from exc
    text = render(prepared)
    if a.out:
        _write_bytes(a.out, text)
    sys.stdout.write(text)
    return 0


def _verify(a: argparse.Namespace) -> int:
    try:
        text = Path(a.message).read_bytes().decode("utf-8-sig")  # a byte-order mark, which Windows editors write, is not text
    except (OSError, UnicodeDecodeError) as exc:
        raise DoorError(
            f"the message file {Path(a.message).name!r} could not be read ({type(exc).__name__})",
            "pass --message a UTF-8 text file that holds the message, the FEEDBACK block included",
        ) from exc
    try:
        report = verify(Path(a.build), text, a.key_field, a.key_kind, a.key_count)
    except FileNotFoundError as exc:
        raise DoorError("the build was not found", _built_file_remedy("--build")) from exc
    except duckdb.Error as exc:
        raise DoorError(
            f"the build does not read as a gold star ({type(exc).__name__}: {_first_line(exc)})",
            _built_file_remedy("--build"),
        ) from exc
    if a.json:
        _write_bytes(a.json, report_json(report))
    print_report(report)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m metricmine.feedback", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="render the five-part message from the served file; writes nothing unless --out")
    p.add_argument("--field", required=True)
    p.add_argument("--kind", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--query", required=True)
    p.add_argument("--db", default=None, help="the served file (default: MM_SERVE_DB, then demo/demo.duckdb)")
    p.add_argument("--out", default="", help="also write the message here")
    v = sub.add_parser("verify", help="re-measure a message on the producer's build")
    v.add_argument("--build", required=True, help="the producer's build (a DuckDB file), opened read-only")
    v.add_argument("--message", required=True, help="a file holding the message (the FEEDBACK block, or a text that contains one)")
    v.add_argument("--key-field", default=None)
    v.add_argument("--key-kind", default=None)
    v.add_argument("--key-count", type=int, default=None)
    v.add_argument("--json", default="", help="write the report as JSON here")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # a character the console's code page lacks prints as its escape
            stream.reconfigure(errors="backslashreplace")
    try:
        return _prepare(a) if a.command == "prepare" else _verify(a)
    except DoorError as exc:
        print(f"ERROR: {exc.reason}. Remedy: {exc.remedy}")
        return 2
    except RecursionError:
        print("ERROR: the query nests too deeply to read. Remedy: write a flatter query that returns the same rows")
        return 2


if __name__ == "__main__":
    sys.exit(main())
