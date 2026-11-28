"""Status: where the batch stands, read from the ledger.

    uv run python -m e4 status

Read-only and safe to run while the batch runs in another window. It
counts each part's units by what their journals say, sums the ledger's
spend, and derives a time-left estimate from the ledger's own stamps: the
mean span of the units that ended, per part, times the units still open.
Before any unit has ended the estimate is unmeasured, and it says so.

Its last line is the verdict, from the ledger's lock and the batch's own
events: `running`; `complete` (the batch ended on its own); `spend-stop`
(the cap ended it, and nothing more will run); `halted` with the cause to
clear; `incomplete` (it was interrupted: the batch line continues it); or
`not started`.
"""

from __future__ import annotations

from datetime import datetime

from e4 import config, schedule
from e4.batch import all_journals, read_preflight, unit_state
from e4.calls import ledger_spend
from e4.journal import BatchLock, Journal, unit_attempts


def _span(journal: Journal) -> float | None:
    start, end = journal.first("unit_start"), journal.ended
    if not start or not end:
        return None
    return (datetime.fromisoformat(end["ts"]) - datetime.fromisoformat(start["ts"])).total_seconds()


def run(out=print) -> int:
    ledger = config.ledger_dir()
    pre = read_preflight(ledger)
    ready = None
    if pre is not None:
        ready = {(arm_id, part) for arm_id, info in (pre.get("arms") or {}).items() for part, st in (info.get("parts") or {}).items() if st.get("ready")}
    units = schedule.units(ready)
    holder = BatchLock(ledger).holder()
    running = "not running" if holder is None else ("running" if holder < 1 else f"running (pid {holder})")
    out(f"E4-STATUS batch process: {running}; preflight: {(pre or {}).get('verdict', 'none on record')}")
    spans: dict[str, list[float]] = {"A": [], "B": []}
    left: dict[str, int] = {"A": 0, "B": 0}
    for part in ("A", "B"):
        part_units = [u for u in units if u["part"] == part]
        results = technical = open_units = waiting = 0
        for unit in part_units:
            journals = unit_attempts(ledger, unit["id"])
            state, _attempt = unit_state(ledger, unit["id"])
            for journal in journals:
                span = _span(journal)
                if span is not None:
                    spans[part].append(span)
            if state == "done":
                end = journals[-1].ended or {}
                if end.get("status") == "technical_failure":
                    technical += 1
                else:
                    results += 1
            elif state == "open":
                open_units += 1
                left[part] += 1
            else:
                waiting += 1
                left[part] += 1
        out(f"E4-STATUS part {part}: {results} results, {technical} technical failures, {open_units} in progress, {waiting} to run, of {len(part_units)} units")
    spent, allowance = ledger_spend(all_journals(ledger))
    out(f"E4-STATUS spend: ${spent:.4f} recorded, ${allowance:.4f} held for calls cut in flight; cap ${config.SPEND_CAP_USD:.2f}")
    events = Journal(ledger / "batch.jsonl").rows
    for row in [r for r in events if r["e"] in ("arm_unavailable", "breaker_open", "halt")][-5:]:
        out(f"E4-STATUS event {row['ts']} {row['e']} {row.get('arm', '')} {row.get('reason') or row.get('kind') or ''}".rstrip())
    total = 0.0
    measured = True
    for part in ("A", "B"):
        if left[part] and not spans[part]:
            measured = False
        elif spans[part]:
            total += left[part] * sum(spans[part]) / len(spans[part])
    if not any(left.values()):
        out("E4-STATUS time left: none; every scheduled unit has a row")
    elif not measured:
        out("E4-STATUS time left: unmeasured (no unit of a part has ended yet)")
    else:
        out(f"E4-STATUS time left: about {int(total // 3600)} h {int(total % 3600 // 60):02d} min, from the ledger's own stamps")
    out(f"E4-STATUS verdict: {verdict(holder is not None, events)}")
    return 0


def verdict(running: bool, events: list[dict]) -> str:
    """Where the batch stands, in one word and at most a cause."""
    if running:
        return "running"
    marks = [r for r in events if r["e"] in ("session_start", "session_end", "halt", "interrupted")]
    if not marks:
        return "not started"
    last = marks[-1]
    if last["e"] == "session_end":
        return "complete"
    if last["e"] == "halt":
        return "spend-stop" if last.get("kind") == "spend" else f"halted ({last.get('kind')})"
    return "incomplete"
