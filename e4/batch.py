"""The batch: every unit in order, unattended, with the stops in code.

    uv run python -m e4 batch

Running the same line again continues: a unit whose journal has ended is
skipped, an open unit is replayed and finished, and no live call that
wrote a row is sent again. Each arm and part routes to the endpoints the
preflight pinned for it and to no other. What stops what:

- a refused key, a spent credit limit or balance, the spend cap, or six
  hours with no network: the batch halts with one line and an exit code,
  and the same line continues it once the cause is cleared;
- a model that is gone or whose pins are gone: that arm and part is
  unavailable and the batch goes on;
- five technical failures in a row on one arm and part: it rests (thirty
  minutes, then one hour, then two), at most three times in a batch; a
  fourth run of five failures makes it unavailable;
- a technical failure is never a result: the unit runs once more after
  every other unit has had its turn. A unit that answered never runs
  again;
- a stop a person asks for, by Control-C or a TERM signal: the first ends
  the batch after the unit in hand, so no call is cut in flight, and a
  second ends it without waiting for the unit: at once during a model
  call, a wait, or a proposer run, and at the conversation's next step
  otherwise. Either way the same line continues it.

Nothing here scores anything; the lines it prints report status and
spend only.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from e4 import config, host, orclient, proposer, schedule
from e4.calls import ArmGone, Halt, Spend, ledger_spend
from e4.journal import AlreadyRunning, BatchLock, Journal, iter_unit_files, scrub, unit_attempts, unit_path

EXIT_COMPLETE = 0
EXIT_PRECONDITION = 2
EXIT_SPEND = 3
EXIT_HALT = 4
EXIT_OFFLINE = 5
EXIT_FAULT = 70
EXIT_INTERRUPTED = 130


def detach() -> None:
    """Leave the terminal: a session of its own, and no ear for the two signals a terminal
    sends (a closed window, Control-C). A TERM signal is then the way to ask for a stop."""
    try:
        os.setsid()
    except OSError:
        pass  # already a session leader: nothing to leave
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def keep_awake() -> None:
    """On a Mac, hold the machine awake for as long as this process lives. The helper is the
    system's own (caffeinate, told to wait on this pid); where there is none, nothing happens."""
    exe = shutil.which("caffeinate")
    if exe is None:
        return
    try:
        subprocess.Popen(
            [exe, "-ims", "-w", str(os.getpid())],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )  # fmt: skip
    except OSError:
        pass


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=config.REPO, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise config.ConfigError(f"git {' '.join(args)} failed: {done.stderr.strip()[:200]}")
    return done.stdout.rstrip("\n")  # never the left side: a status line may begin with a space


def git_head() -> str:
    return git("rev-parse", "HEAD")


def tree_problems() -> list[str]:
    """What stands between the worktree and "the committed instruments run"."""
    problems = []
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != config.BRANCH:
        problems.append(f"the branch is {branch}, not {config.BRANCH}")
    for path in ("e4", "docs/experiments/e4"):
        status = git("status", "--porcelain", "--untracked-files=all", "--", path)
        lines = [ln for ln in status.splitlines() if ln.strip() and not ln[3:].strip('"').startswith("e4/ledger/")]
        if lines:
            problems.append(f"{path} differs from the commit: {lines[0].strip()}" + (f" (+{len(lines) - 1} more)" if len(lines) > 1 else ""))
    if not git("ls-files", "--", "docs/experiments/e4/KEY.md"):
        problems.append("the key is not committed")
    return problems


def read_preflight(ledger: Path) -> dict | None:
    path = ledger / "preflight.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def unit_state(ledger: Path, uid: str) -> tuple[str, int]:
    """(new | open | retry | done, the attempt to run next or the last one)."""
    journals = unit_attempts(ledger, uid)
    if not journals:
        return "new", 1
    end = journals[-1].ended
    if end is None:
        return "open", len(journals)
    if end["status"] != "technical_failure":
        return "done", len(journals)
    if len(journals) < config.MAX_ATTEMPTS:
        return "retry", len(journals) + 1
    return "done", len(journals)


def all_journals(ledger: Path) -> list[Journal]:
    found = [Journal(p) for p in iter_unit_files(ledger)]
    pre = ledger / "preflight"
    if pre.is_dir():
        found += [Journal(p) for p in sorted(pre.rglob("*.jsonl"))]
    return found


@dataclass
class ArmState:
    consecutive: int = 0
    opens: int = 0
    reopen_at: float = 0.0
    unavailable: str | None = None


class Batch:
    def __init__(self, out: Callable[[str], None] = print, *, sleep: Callable[[float], None] = time.sleep, max_units: int | None = None, require_preflight: bool | None = None) -> None:
        self.out = out
        self.sleep = sleep
        self.max_units = max_units
        self.require_preflight = config.is_production() if require_preflight is None else require_preflight
        self.ledger = config.ledger_dir()
        self.events = Journal(self.ledger / "batch.jsonl")
        self.arms: dict[tuple[str, str], ArmState] = {(a["id"], part): ArmState() for a in config.arms() for part in a["parts"]}
        self.pins: dict[tuple[str, str], list[str]] = {}
        self.spend = Spend()
        self.key_baseline = 0.0
        self.api_key = ""
        self.head = "unversioned"
        self.ran = 0
        self.durations: dict[str, list[float]] = {"A": [], "B": []}
        self.stopping = False  # a stop was asked for: the batch ends after the unit in hand
        self.interrupted = False  # the batch is ending now: a later request has nothing left to do

    def say(self, line: str) -> None:
        self.out(line)

    # ------------------------------------------------------------ setup

    def prepare(self) -> int | None:
        self.api_key = os.environ.get(config.KEY_ENV, "").strip()
        if not self.api_key:
            self.say(f"E4-STOP {config.KEY_ENV} is not set in this shell")
            return EXIT_PRECONDITION
        if config.is_production():
            problems = tree_problems()
            if problems:
                self.say("E4-STOP the worktree: " + "; ".join(problems))
                return EXIT_PRECONDITION
            self.head = git_head()
        pre = read_preflight(self.ledger)
        if self.require_preflight:
            if pre is None or pre.get("verdict") not in ("GREEN", "GREEN-DEGRADED"):
                self.say("E4-STOP no green preflight on record; run the preflight first")
                return EXIT_PRECONDITION
            if config.is_production() and pre.get("head") != self.head:
                self.say("E4-STOP the preflight on record ran at another commit; run the preflight again")
                return EXIT_PRECONDITION
        ready = None
        pre_ts = ""
        if pre is not None and pre.get("verdict") in ("GREEN", "GREEN-DEGRADED"):
            ready = set()
            for arm_id, info in (pre.get("arms") or {}).items():
                for part, state in (info.get("parts") or {}).items():
                    if state.get("ready") and state.get("pins"):
                        ready.add((arm_id, part))
                        self.pins[(arm_id, part)] = list(state["pins"])
            self.key_baseline = float(pre.get("key_usage_before") or 0.0)
            pre_ts = pre.get("ts") or ""
        self.schedule = schedule.units(ready)
        for row in self.events.rows:
            key = (row.get("arm"), row.get("part"))
            if key not in self.arms or row["ts"] <= pre_ts:
                continue  # a green preflight after the event brings the arm and part back
            if row["e"] == "arm_unavailable":
                self.arms[key].unavailable = row.get("reason") or "unavailable"
            if row["e"] == "breaker_open":
                self.arms[key].opens += 1
        spent, allowance = ledger_spend(all_journals(self.ledger))
        self.spend = Spend(config.SPEND_CAP_USD, spent, allowance)
        return None

    def check_key(self, reason: str) -> None:
        try:
            data = (orclient.get_json("/key", self.api_key).get("data")) or {}
            if not isinstance(data, dict):
                data = {}
        except orclient.ORError as err:
            if err.kind == orclient.AUTH:
                raise Halt("auth", "the API key was refused (401)") from None
            self.events.append("key_check", reason=reason, error=err.kind)
            return
        except Exception as exc:  # the reading is a second opinion; a fault in it never stops the batch
            self.events.append("key_check", reason=reason, error=type(exc).__name__)
            return
        usage = data.get("usage")
        if isinstance(usage, (int, float)):
            self.spend.key_delta = max(0.0, float(usage) - self.key_baseline)
        self.spend.calls_since_check = 0
        self.events.append(
            "key_check", reason=reason, key_usage=usage, limit=data.get("limit"), limit_remaining=data.get("limit_remaining"),
            ledger_spend=round(self.spend.spent, 6), allowance=round(self.spend.allowance, 6),
        )  # fmt: skip

    # ------------------------------------------------------------ one unit

    def run_unit(self, unit: dict, attempt: int) -> dict:
        arm_cfg = config.arm(unit["arm"])
        pins = self.pins.get((unit["arm"], unit["part"]))
        if pins:
            arm_cfg = config.pinned(arm_cfg, pins)
        elif config.is_production():
            raise config.ConfigError(f"no pins on record for {unit['arm']} part {unit['part']}; run the preflight again")
        fx = config.fixture(unit["part"], unit["fixture"])
        journal = Journal(unit_path(self.ledger, unit["id"], attempt))
        runner = host.run_unit if unit["part"] == "A" else proposer.run_unit
        try:
            return runner(unit["id"], attempt, arm_cfg, fx, journal, self.api_key, self.spend, head=self.head, notify=self.say, sleep=self.sleep)
        except (Halt, ArmGone, KeyboardInterrupt):
            raise
        except Exception as exc:  # an instrument fault no rule names: a technical failure, and the batch goes on
            journal = Journal(journal.path)
            if journal.ended:
                return journal.ended
            if journal.first("unit_start") is None:
                journal.append("unit_start", unit=unit["id"], attempt=attempt, part=unit["part"], arm=unit["arm"], fixture=unit["fixture"], head=self.head)
            return journal.append("unit_end", status="technical_failure", cls="harness_error", message=scrub(f"{type(exc).__name__}: {exc}"), **host.summarize(journal))

    def after(self, unit: dict, end: dict) -> None:
        """The breaker, per arm and part: one part's failures never rest the other."""
        state = self.arms[(unit["arm"], unit["part"])]
        if end["status"] != "technical_failure":
            state.consecutive = 0
            return
        state.consecutive += 1
        if state.consecutive >= config.BREAKER_FAILURES:
            state.consecutive = 0
            state.opens += 1
            if state.opens > config.BREAKER_MAX_OPENS:
                self.mark_unavailable(unit, "breaker", f"{config.BREAKER_FAILURES} technical failures in a row, after {config.BREAKER_MAX_OPENS} rests")
                return
            rest = config.BREAKER_COOL_S[min(state.opens - 1, len(config.BREAKER_COOL_S) - 1)]
            state.reopen_at = time.monotonic() + config.scaled(rest)
            self.events.append("breaker_open", arm=unit["arm"], part=unit["part"], opens=state.opens, rest_s=rest)
            self.say(
                f"E4-ARM-RESTING {unit['arm']} part {unit['part']}: {config.BREAKER_FAILURES} technical failures in a row;"
                f" resting {int(rest // 60)} minutes (rest {state.opens} of {config.BREAKER_MAX_OPENS})"
            )

    def mark_unavailable(self, unit: dict, reason: str, message: str) -> None:
        self.arms[(unit["arm"], unit["part"])].unavailable = reason
        self.events.append("arm_unavailable", arm=unit["arm"], part=unit["part"], reason=reason, message=message[:300])
        self.say(f"E4-ARM-UNAVAILABLE {unit['arm']} part {unit['part']}: {reason}; the batch goes on without it")

    # ------------------------------------------------------------ the loop

    def eta(self, remaining: list[dict]) -> str:
        total = 0.0
        for part in ("A", "B"):
            seen = self.durations[part]
            if not seen:
                continue
            total += (sum(seen) / len(seen)) * sum(1 for u in remaining if u["part"] == part)
        if remaining and any(not self.durations[u["part"]] for u in remaining):
            return "eta unmeasured"  # a part with units left and none ended yet
        return f"eta {int(total // 3600)}h{int(total % 3600 // 60):02d}m"

    def loop(self) -> int:
        total = len(self.schedule)
        states = {u["id"]: unit_state(self.ledger, u["id"]) for u in self.schedule}
        sweep = 0
        while True:
            if self.stopping:
                self.interrupted = True
                raise KeyboardInterrupt
            wanted = ("new", "open", "retry") if sweep else ("new", "open")
            pending = [u for u in self.schedule if states[u["id"]][0] in wanted and not self.arms[(u["arm"], u["part"])].unavailable]
            if not pending:
                if sweep == 0:
                    sweep = 1  # every unit has had its turn; a technical failure gets its one more run
                    continue
                return EXIT_COMPLETE
            progressed = False
            for unit in pending:
                arm_state = self.arms[(unit["arm"], unit["part"])]
                if arm_state.unavailable or time.monotonic() < arm_state.reopen_at:
                    continue
                if self.max_units is not None and self.ran >= self.max_units:
                    self.say(f"E4-PARTIAL stopped after {self.ran} units by request")
                    return EXIT_COMPLETE
                if self.stopping:
                    self.interrupted = True
                    raise KeyboardInterrupt
                if self.spend.calls_since_check >= config.KEY_CHECK_EVERY_CALLS:
                    self.check_key("periodic")
                attempt = states[unit["id"]][1]
                started = time.monotonic()
                try:
                    end = self.run_unit(unit, attempt)
                except ArmGone as gone:
                    self.mark_unavailable(unit, gone.reason, gone.message)
                    progressed = True
                    continue
                self.ran += 1
                progressed = True
                self.durations[unit["part"]].append(time.monotonic() - started)
                states[unit["id"]] = unit_state(self.ledger, unit["id"])
                self.after(unit, end)
                done = sum(1 for st in states.values() if st[0] == "done")
                left = [u for u in self.schedule if states[u["id"]][0] != "done" and not self.arms[(u["arm"], u["part"])].unavailable]
                self.say(
                    f"E4 [{done}/{total}] {unit['id']} a{attempt} {end['status']}"
                    f" calls={end.get('calls', 0)} spend=${self.spend.effective():.2f} {self.eta(left)}"
                )
            if not progressed:
                waits = [self.arms[(u["arm"], u["part"])].reopen_at for u in pending]
                pause = max(0.0, min(waits) - time.monotonic()) if waits else 0.0
                self.say(f"E4-WAIT every remaining arm is resting; next try in about {int(pause / max(config.time_scale(), 1e-9) // 60) + 1} minutes")
                self.sleep(max(min(pause, config.scaled(60.0)), 0.01))  # short naps, so a stop asked for is heard

    def _on_stop_signal(self, _signum, _frame) -> None:
        """A stop a person asks for, by Control-C or a TERM signal. The first ends the batch
        after the unit in hand, so no call is cut in flight. A second ends it now: at once
        where this harness's own code is running (a model call, a wait, a proposer run), and
        otherwise at the conversation's next step (see `host.INTERRUPTS`). The handler raises
        at most once, and never once the batch is ending."""
        if self.interrupted:
            return
        if self.stopping:
            self.interrupted = True
            host.interrupt_now()
            return
        self.stopping = True
        try:  # a raw write: a handler must never re-enter a print it interrupted
            os.write(1, b"E4-STOPPING a stop was asked for; the batch ends after the unit in hand. Ask again to end it now.\n")
        except OSError:
            pass

    def run(self, keep_handlers: bool = False) -> int:
        """Run the batch. `keep_handlers` leaves the stop handlers in place when the run ends,
        for the command line: a request that arrives while the process is exiting is then
        ignored, where the interpreter's own handler would end the process on a traceback."""
        lock = BatchLock(self.ledger)
        try:
            lock.acquire()
        except AlreadyRunning as running:
            self.say(f"E4-ALREADY-RUNNING pid {running.pid}; this line did nothing")
            return EXIT_PRECONDITION
        previous: dict = {}
        try:
            for signum in (signal.SIGINT, signal.SIGTERM):
                if signal.getsignal(signum) is signal.SIG_IGN:
                    continue  # a detached batch does not hear Control-C, by design
                previous[signum] = signal.signal(signum, self._on_stop_signal)
        except ValueError:  # not the main thread (a test harness): no handler, nothing else changes
            pass
        if config.is_production():
            keep_awake()
        try:
            code = self.prepare()
            if code is not None:
                return code
            self.events.append("session_start", head=self.head, units=len(self.schedule), production=config.is_production(),
                               spend=round(self.spend.spent, 6), allowance=round(self.spend.allowance, 6))  # fmt: skip
            done = sum(1 for u in self.schedule if unit_state(self.ledger, u["id"])[0] == "done")
            self.say(f"E4-BATCH-START {done} of {len(self.schedule)} units already have a row; spend so far ${self.spend.effective():.2f} of the ${config.SPEND_CAP_USD:.0f} cap")
            try:
                self.check_key("start")
                code = self.loop()
            except Halt as halt:
                self.interrupted = True  # the batch is ending on its own: a stop request changes nothing now
                self.events.append("halt", kind=halt.kind, message=halt.message[:300])
                if halt.kind == "spend":
                    self.say(f"E4-SPEND-STOP {halt.message}")
                    return EXIT_SPEND
                if halt.kind == "offline":
                    self.say(f"E4-PAUSED-OFFLINE {halt.message}")
                    return EXIT_OFFLINE
                self.say(f"E4-HALT {halt.kind}: {halt.message}. Clear the cause, then run the same line again.")
                return EXIT_HALT
            except KeyboardInterrupt:
                self.interrupted = True
                self.events.append("interrupted")
                self.say("E4-INTERRUPTED; run the same line again to continue")
                return EXIT_INTERRUPTED
            try:
                self.check_key("end")
            except Halt:
                pass
            self.interrupted = True  # every unit has had its turn: a stop request changes nothing now
            results = technical = unavailable_units = 0
            for unit in self.schedule:
                journals = unit_attempts(self.ledger, unit["id"])
                end = journals[-1].ended if journals else None
                if end is None:
                    unavailable_units += 1
                elif end["status"] == "technical_failure":
                    technical += 1
                else:
                    results += 1
            self.events.append("session_end", results=results, technical=technical, not_run=unavailable_units, ran=self.ran,
                               spend=round(self.spend.spent, 6), allowance=round(self.spend.allowance, 6), key_delta=self.spend.key_delta)  # fmt: skip
            if self.max_units is None or self.ran < self.max_units:
                self.say(
                    f"E4-BATCH-COMPLETE {results} results, {technical} technical failures, {unavailable_units} not run"
                    f" (unavailable arms); spend ${self.spend.effective():.2f}"
                )
            return code
        finally:
            self.interrupted = True  # the last line is said: a request from here on changes nothing
            if not keep_handlers:
                for signum, handler in previous.items():
                    signal.signal(signum, handler)
            lock.release()


def main(
    out: Callable[[str], None] = print, max_units: int | None = None, require_preflight: bool | None = None, keep_handlers: bool = False
) -> int:
    try:
        return Batch(out, max_units=max_units, require_preflight=require_preflight).run(keep_handlers=keep_handlers)
    except KeyboardInterrupt:  # a stop request that landed between the batch's own handlers
        out("E4-INTERRUPTED; run the same line again to continue")
        return EXIT_INTERRUPTED
    except config.ConfigError as exc:
        out(f"E4-STOP {exc}")
        return EXIT_PRECONDITION
    except Exception as exc:  # a fault of the instrument itself: the trace, then one line; every row written so far stands
        try:
            traceback.print_exc()
        except (OSError, ValueError):
            pass
        out(f"E4-STOP instrument: {scrub(f'{type(exc).__name__}: {exc}', 300)}; the same line continues from the ledger")
        return EXIT_FAULT
    finally:
        if keep_handlers:
            # The process is about to exit. From here a stop request has nothing left to stop, and
            # while the interpreter shuts down it would end the process by the signal itself.
            for signum in (signal.SIGINT, signal.SIGTERM):
                try:
                    signal.signal(signum, signal.SIG_IGN)
                except (ValueError, OSError):
                    pass
