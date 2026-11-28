"""The screen: every ledger file passes it before the public branch.

    uv run python -m e4 screen [--authored] [path ...]

A ledger committed on a public branch is public. This command reads every
file under the ledger (or the paths given) and ends on one line:

- SCREEN-CLEAN: nothing found; the evidence commit and the push go ahead.
- SCREEN-HOLD: a model's own text carries a word of the copy rule's class
  (career or employer language). The evidence commit goes ahead locally;
  the push waits for the Architect's reading. A model's quoted words are
  evidence, never the project's copy, so they hold and do not block.
- SCREEN-BLOCKED: a key shape, the API key's own value, an account or
  machine name, a local path, or an email address. Nothing is committed.

It prints the class and the line numbers, never the matched text. The
account and machine names are read from this machine when the screen runs
and are never written anywhere. With --authored (the key, the README, the
instruments' own source) the copy rule's words and an em dash block too.
Deterministic: no clock, no network.

A JSON or JSONL file is screened by the strings it holds, decoded, never
by its raw text: an escaped line break after a colon is not a drive path.
The patterns are narrow on purpose, because a false block stops the close
as surely as a miss leaks: a path is a path only at the start of a token,
an address at a reserved example domain or a contract's own file name
(name@1.2.0.odcs.yaml) is not a mailbox, and a bearer token has a digit.
"""

from __future__ import annotations

import getpass
import json
import os
import re
import socket
import sys
from pathlib import Path

from e4 import config

_START = r"(?<![\w./:~-])"  # a path counts only where a token starts, never inside a URL or a longer path
BLOCK = {
    "local path": re.compile(
        _START + r"/(?:Users|home|private|Volumes)/[A-Za-z0-9._-]"
        r"|" + _START + r"/var/folders/"
        r"|(?<![\w/])[A-Za-z]:\\[A-Za-z0-9_$.]"
        r"|(?<![\w/.~])~/[A-Za-z._]"
    ),
    "token or key": re.compile(
        r"(sk-or-[A-Za-z0-9_-]{8,}|sk-ant-|\bsk-[A-Za-z0-9]{20,}|\bghp_|\bgho_|\bghu_|\bghs_|github_pat_|\bAKIA[0-9A-Z]{16}\b|\bxox[abp]-"
        r"|Bearer\s+(?=[A-Za-z0-9._-]*\d)[A-Za-z0-9._-]{20,}|OPENROUTER_API_KEY\s*[=:]\s*\S|ANTHROPIC_API_KEY\s*[=:]\s*\S)"
    ),
}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
_FILE_ENDINGS = {"yaml", "yml", "json", "jsonl", "md", "py", "sql", "txt", "csv", "duckdb", "sh", "toml"}
_RESERVED = ("example.com", "example.org", "example.net", "example.invalid")
# The copy rule's words. In a model's own text the unaccented verb "resume" is ordinary
# English, so only authored text is held to it.
COPY = re.compile(r"\b(portfolio|hiring|job[ -]search|résumé|linkedin|career|interview|employer)\b", re.I)
COPY_AUTHORED = re.compile(r"\b(portfolio|hiring|job[ -]search|r[eé]sum[eé]|linkedin|career|interview|employer)\b", re.I)
EM_DASH = re.compile("\u2014")
MIN_NAME = 4
TEXT_SUFFIXES = {".jsonl", ".json", ".md", ".txt", ".yaml", ".yml", ".py", ".sh", ".csv", ""}


def machine_names() -> list[str]:
    """This machine's account name, host name, and the account's full name."""
    names: list[str] = []
    try:
        names.append(getpass.getuser())
    except (OSError, KeyError):
        pass
    try:
        names.append(socket.gethostname().split(".")[0])
    except OSError:
        pass
    try:
        import pwd

        full = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
        if full:
            names.append(full)
    except (ImportError, KeyError, OSError):
        pass
    seen: list[str] = []
    for name in names:
        if len(name) >= MIN_NAME and name.lower() not in ("root", "user", "localhost", "runner") and name not in seen:
            seen.append(name)
    return seen


def name_pattern(names: list[str]) -> re.Pattern | None:
    if not names:
        return None
    return re.compile(r"(?<![\w-])(" + "|".join(re.escape(n) for n in names) + r")(?![\w-])", re.I)


def _mailbox(text: str) -> bool:
    """Does the text hold an address that could be a person's mailbox?"""
    for found in EMAIL.finditer(text):
        domain = found.group(1).lower()
        if re.match(r"v?\d+\.\d", domain) or domain.rsplit(".", 1)[-1] in _FILE_ENDINGS:
            continue  # a contract's own file name, never an address
        if domain in _RESERVED or domain.endswith(tuple("." + r for r in _RESERVED)):
            continue  # a reserved example domain: nobody's mailbox
        return True
    return False


def _strings(node):
    """Every string a parsed JSON value holds, keys included."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def decoded_lines(text: str, suffix: str) -> list[str]:
    """The text as the screen reads it, one entry per line of the file. A JSONL line, or a
    whole JSON file, is read as the strings it holds; anything that does not parse is read raw."""
    if suffix == ".jsonl":
        out = []
        for line in text.splitlines():
            try:
                out.append("\n".join(_strings(json.loads(line))))
            except (ValueError, RecursionError):
                out.append(line)
        return out
    if suffix == ".json":
        try:
            return ["\n".join(_strings(json.loads(text)))]
        except (ValueError, RecursionError):
            pass
    return text.splitlines()


def screen_text(text: str, *, authored: bool, names: re.Pattern | None, secret: str | None, suffix: str = "") -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    """(what blocks, what holds), each as class -> line numbers."""
    blocks: dict[str, list[int]] = {}
    holds: dict[str, list[int]] = {}
    copy = COPY_AUTHORED if authored else COPY
    for n, line in enumerate(decoded_lines(text, suffix), 1):
        for label, rx in BLOCK.items():
            if rx.search(line):
                blocks.setdefault(label, []).append(n)
        if _mailbox(line):
            blocks.setdefault("email address", []).append(n)
        if names is not None and names.search(line):
            blocks.setdefault("account or machine name", []).append(n)
        if secret and secret in line:
            blocks.setdefault("the API key's own value", []).append(n)
        if copy.search(line):
            (blocks if authored else holds).setdefault("career or employer language", []).append(n)
        if authored and EM_DASH.search(line):
            blocks.setdefault("em dash", []).append(n)
    return blocks, holds


def files_under(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for path in paths:
        if path.is_dir():
            out.extend(sorted(q for q in path.rglob("*") if q.is_file() and "__pycache__" not in q.parts and q.name != ".lock"))
        elif path.is_file():
            out.append(path)
    return out


def run(paths: list[Path], *, authored: bool = False, out=print) -> int:
    names = name_pattern(machine_names())
    secret = os.environ.get(config.KEY_ENV, "").strip() or None
    files = files_under(paths)
    blocked = held = 0
    for path in files:
        if path.suffix not in TEXT_SUFFIXES:
            out(f"SCREEN {config.rel(path)}: BLOCKED not a text file the screen reads")
            blocked += 1
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        blocks, holds = screen_text(text, authored=authored, names=names, secret=secret, suffix=path.suffix)
        if blocks:
            blocked += 1
            detail = "; ".join(f"{k}: line(s) {', '.join(map(str, v[:10]))}" for k, v in sorted(blocks.items()))
            out(f"SCREEN {config.rel(path)}: BLOCKED {detail}")
        elif holds:
            held += 1
            detail = "; ".join(f"{k}: line(s) {', '.join(map(str, v[:10]))}" for k, v in sorted(holds.items()))
            out(f"SCREEN {config.rel(path)}: HOLD {detail}")
    if blocked:
        out(f"SCREEN-BLOCKED {blocked} of {len(files)} files; nothing is committed")
        return 1
    if held:
        out(f"SCREEN-HOLD {held} of {len(files)} files carry a copy-rule word in a model's text; commit locally, do not push")
        return 3
    out(f"SCREEN-CLEAN {len(files)} files")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    authored = "--authored" in argv
    paths = [Path(a) for a in argv if not a.startswith("--")] or [config.ledger_dir()]
    return run(paths, authored=authored)
