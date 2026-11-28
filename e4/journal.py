"""The ledger: one append-only journal per unit, and the batch's own file.

A unit is one conversation (Part A) or one proposer run (Part B). Its
journal is a JSONL file under <ledger>/units/. Every live call writes an
`intent` row before it leaves and exactly one outcome row after: `result`,
`error`, or, when the process died in between, `lost` (written by the next
run). Rows are flushed and synced one by one, so a kill costs only the
call in flight. A torn last line is never read as a row. Only a writer
removes it: the process that holds the ledger's lock on open, or any
process at its first append. A reader (the status, the scorer) never
changes a file, so it is safe beside a running batch.

The journal is the transcript and the ledger at once: a re-run replays it
and never repeats a call that wrote a row, and the scorer reads nothing
else. Nothing here scores anything.
"""

from __future__ import annotations

import fcntl
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

from e4 import config


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def scrub(text: object, limit: int = 600) -> str:
    """Text safe for a public ledger: no home or worktree prefix, bounded."""
    out = str(text)
    for prefix, label in ((str(config.REPO), "<repo>"), (str(Path.home()), "<home>")):
        if prefix and prefix != "/":
            out = out.replace(prefix, label)
    return out if len(out) <= limit else out[:limit] + "...[cut]"


# True while this process holds a ledger's lock (BatchLock): it is the writer.
WRITER = False


class Journal:
    """An append-only JSONL file with a durable append and a tolerant read."""

    def __init__(self, path: Path, clock: Callable[[], str] = utc_now) -> None:
        self.path = Path(path)
        self.clock = clock
        self.rows: list[dict] = []
        self._torn_at: int | None = None
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        raw = self.path.read_bytes()
        good_end = 0
        rows: list[dict] = []
        for line in raw.splitlines(keepends=True):
            if not line.endswith(b"\n"):
                break  # a torn final line: the write that a kill interrupted
            try:
                rows.append(json.loads(line))
            except ValueError:
                break
            good_end += len(line)
        self.rows = rows
        if good_end != len(raw):
            self._torn_at = good_end
            if WRITER:
                self._repair()

    def _repair(self) -> None:
        if self._torn_at is None:
            return
        with open(self.path, "r+b") as fh:
            fh.truncate(self._torn_at)
            fh.flush()
            os.fsync(fh.fileno())
        self._torn_at = None

    def append(self, event: str, **fields) -> dict:
        self._repair()
        row = {"e": event, "seq": len(self.rows), "ts": self.clock(), **fields}
        line = json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "ab") as fh:
            fh.write(line.encode("utf-8", "backslashreplace"))  # a lone surrogate is written as its escape
            fh.flush()
            os.fsync(fh.fileno())
        self.rows.append(row)
        return row

    def events(self, event: str) -> list[dict]:
        return [r for r in self.rows if r["e"] == event]

    def first(self, event: str) -> dict | None:
        for r in self.rows:
            if r["e"] == event:
                return r
        return None

    def last(self, event: str) -> dict | None:
        for r in reversed(self.rows):
            if r["e"] == event:
                return r
        return None

    @property
    def ended(self) -> dict | None:
        return self.last("unit_end")

    def outcome_of(self, call_id: str) -> dict | None:
        for r in self.rows:
            if r.get("call") == call_id and r["e"] in ("result", "error", "lost"):
                return r
        return None


def unit_id(part: str, arm_id: str, fixture_id: str, repeat: int) -> str:
    return f"{part}/{arm_id}/{fixture_id}/r{repeat:02d}"


def parse_unit_id(uid: str) -> tuple[str, str, str, int]:
    part, arm_id, fixture_id, rep = uid.split("/")
    return part, arm_id, fixture_id, int(rep[1:])


def unit_path(ledger: Path, uid: str, attempt: int) -> Path:
    part, arm_id, fixture_id, rep = parse_unit_id(uid)
    return ledger / "units" / part / arm_id / fixture_id / f"r{rep:02d}.a{attempt}.jsonl"


def unit_attempts(ledger: Path, uid: str) -> list[Journal]:
    """The unit's journals in attempt order, as far as they exist."""
    found = []
    attempt = 1
    while True:
        path = unit_path(ledger, uid, attempt)
        if not path.exists():
            break
        found.append(Journal(path))
        attempt += 1
    return found


def iter_unit_files(ledger: Path) -> Iterator[Path]:
    root = ledger / "units"
    if root.is_dir():
        yield from sorted(root.rglob("r*.a*.jsonl"))


class AlreadyRunning(RuntimeError):
    def __init__(self, pid: int) -> None:
        super().__init__(f"a batch is already running here (pid {pid})")
        self.pid = pid


class BatchLock:
    """One writer per ledger: an advisory lock (flock) on <ledger>/.lock.

    The system drops the lock when its holder ends, however it ends, so a
    kill leaves nothing to clear and a reused pid is never taken for a
    running batch. The pid written in the file is for the status line
    only; no process is ever looked up by name.
    """

    def __init__(self, ledger: Path) -> None:
        self.path = ledger / ".lock"
        self.fd: int | None = None

    @staticmethod
    def _pid(fd: int) -> int:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            return int(os.read(fd, 32).decode("ascii", "replace").strip() or "0")
        except (OSError, ValueError):
            return 0

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(5):
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                pid = self._pid(fd)
                os.close(fd)
                raise AlreadyRunning(pid) from None
            try:
                same = os.fstat(fd).st_ino == os.stat(self.path).st_ino
            except FileNotFoundError:
                same = False
            if not same:  # the last holder removed the file between our open and our lock
                os.close(fd)
                continue
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.fsync(fd)
            self.fd = fd
            global WRITER
            WRITER = True
            return
        raise AlreadyRunning(0)

    def holder(self) -> int | None:
        """The pid of the batch running on this ledger, or None."""
        try:
            fd = os.open(self.path, os.O_RDWR)
        except OSError:
            return None
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return self._pid(fd) or -1
            fcntl.flock(fd, fcntl.LOCK_UN)
            return None
        finally:
            os.close(fd)

    def release(self) -> None:
        if self.fd is None:
            return
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        global WRITER
        WRITER = False
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)
            self.fd = None
