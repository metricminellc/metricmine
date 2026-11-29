"""E4's command door.

    uv run python -m e4 selftest    the instruments' own tests, against a stand-in
    uv run python -m e4 preflight   every check before anything is spent
    uv run python -m e4 batch       the unattended batch; the same line continues it
                                    (--detached: leave the terminal, so a closed window or
                                    Control-C in it does not reach the batch; TERM stops it)
    uv run python -m e4 status      where the batch stands
    uv run python -m e4 screen      every ledger file, before the public branch
    uv run python -m e4 summary     scores.json and scores.md, from the ledger

Run from the repository root, through `uv run`, so the locked environment
is the one that runs.
"""

from __future__ import annotations

import sys


def _line(text: str) -> None:
    """Print one line. A closed terminal or a broken pipe never stops an instrument: the
    ledger is the record, and the line is only a view of it."""
    try:
        print(text, flush=True)
    except (OSError, ValueError):
        pass


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    command, rest = argv[0], argv[1:]
    if command == "selftest":
        from e4 import selftest

        return selftest.run(_line)
    if command == "preflight":
        from e4 import preflight

        return preflight.run(_line)
    if command == "batch":
        from e4 import batch

        if "--detached" in rest:
            batch.detach()
        return batch.main(_line, keep_handlers=True)
    if command == "status":
        from e4 import status

        return status.run(_line)
    if command == "screen":
        from e4 import screen

        return screen.main(rest)
    if command in ("summary", "score"):
        from e4 import config, summary

        json_path, md_path = summary.write()
        _line(f"E4-SUMMARY wrote {config.rel(json_path)} and {config.rel(md_path)}")
        return 0
    print(f"unknown command {command!r}\n{__doc__}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
