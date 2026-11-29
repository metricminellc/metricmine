"""The batch end to end against the stand-in: the stops, the rests, the
second chance, a seeded chaos run, and a kill in the middle."""

from __future__ import annotations

import gc
import json
import os
import signal
import time

import pytest

from e4 import batch, config, host, schedule, score, status
from e4.journal import BatchLock, Journal, iter_unit_files, unit_attempts
from e4.tests import support
from e4.tests.conftest import needs_served_file

pytestmark = needs_served_file

PLAN = {
    "arms": ["sonnet-5.5", "qwen3.8-27b-fp8", "deepseek-v4.1-flash-fp8"],
    "fixtures": ["a01-jfk-cancelled", "a11-abstain-missing-field", "silver-cleanup-nyc-airlines", "mapping-propose-airport-weather"],
    "repeats_a": 2,
    "repeats_b": 1,
}
UNITS = 3 * 2 * 2 + 2 * 2 * 1


def run_batch(**kwargs) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = batch.main(lines.append, **kwargs)
    return code, lines


def ledger_facts(ledger):
    """What the ledger says, for the consistency checks."""
    intents, outcomes, results, ends = [], [], [], {}
    for path in iter_unit_files(ledger):
        j = Journal(path)
        for row in j.rows:
            if row["e"] == "intent":
                intents.append(row["call"])
            elif row["e"] in ("result", "error", "lost"):
                outcomes.append(row["call"])
                if row["e"] == "result":
                    results.append(row)
        ends[str(path)] = j.ended
    return intents, outcomes, results, ends


def assert_consistent(stub, ledger):
    intents, outcomes, results, _ends = ledger_facts(ledger)
    assert len(intents) == len(set(intents)), "an intent id was written twice"
    assert sorted(intents) == sorted(outcomes), "every intent has exactly one outcome row"
    served = [e["call"] for e in stub.served if not e["call"].startswith("anon-")]
    assert len(served) == len(set(served)), "a call id reached the model twice"
    assert set(served) <= set(intents), "a request left without an intent row"
    result_ids = {r["call"] for r in results}
    assert result_ids <= set(served)
    billed = {e["call"]: e["cost"] for e in stub.served}
    for row in results:
        assert row["cost"] == pytest.approx(billed[row["call"]], abs=1e-7)


def test_the_schedule_is_fixed_and_whole():
    units = schedule.units()
    ids = [u["id"] for u in units]
    assert len(ids) == len(set(ids)) == 7 * 14 * 10 + 4 * 14 * 5
    assert ids == [u["id"] for u in schedule.units()]
    order = [u["pass"] for u in units]
    assert order == sorted(order, key=lambda p: (int(p[1:]), p[0]))  # A01, B01, A02, B02, ... A10
    first_pass = [u["arm"] for u in units if u["pass"] == "A01"]
    assert len(set(first_pass[:14])) > 1, "the arms are interleaved inside a pass"


def test_a_batch_completes_and_a_second_run_sends_nothing(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals}, plan=PLAN)
    code, lines = run_batch()
    assert code == 0 and lines[-1].startswith(f"E4-BATCH-COMPLETE {UNITS} results, 0 technical failures, 0 not run")
    assert_consistent(stub, stub.ledger)
    served = len(stub.served)
    code, lines = run_batch()
    assert code == 0 and f"E4-BATCH-START {UNITS} of {UNITS} units already have a row" in lines[0]
    assert len(stub.served) == served
    scores = score.score(stub.ledger)
    assert scores["part_a"]["arms"]["sonnet-5.5"]["right"] == 4
    lines = []
    assert status.run(lines.append) == 0
    assert any("part A: 12 results, 0 technical failures" in ln for ln in lines) and any("time left: none" in ln for ln in lines)


def test_a_seeded_chaos_run_ends_whole_and_consistent(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "chaos": {"seed": "e4-chaos-1", "rate": 0.3}}, plan=PLAN)
    code, lines = run_batch()
    assert code == 0 and lines[-1].startswith("E4-BATCH-COMPLETE")
    assert_consistent(stub, stub.ledger)
    faults = [e["fault"] for e in stub.served if e["fault"]]
    assert len(faults) >= 10, "the chaos run injected failures"
    _i, _o, _r, ends = ledger_facts(stub.ledger)
    assert all(end is not None for end in ends.values()), "every journal ended"
    for unit in schedule.units():
        journals = unit_attempts(stub.ledger, unit["id"])
        assert journals and len(journals) <= config.MAX_ATTEMPTS
        if len(journals) == 2:
            assert journals[0].ended["status"] == "technical_failure"


def test_a_technical_failure_runs_once_more_after_everything_else(stand_in, recorded_proposals):
    uid = "A/sonnet-5.5/a01-jfk-cancelled/r01"
    script = {f"{uid}#a1/c01/t{n}": "500" for n in range(1, 5)}
    stub = stand_in({"proposals": recorded_proposals, "script": script}, plan=PLAN)
    code, lines = run_batch()
    assert code == 0 and lines[-1].startswith(f"E4-BATCH-COMPLETE {UNITS} results, 0 technical")
    first, second = unit_attempts(stub.ledger, uid)
    assert first.ended["status"] == "technical_failure" and second.ended["status"] == "answered"
    ran = [ln.split()[2] for ln in lines if ln.startswith("E4 [")]
    assert ran[-1] == uid, "the second run came after every other unit had its turn"
    rows, _ = score.unit_rows(stub.ledger)
    assert sum(1 for r in rows if r["unit"] == uid) == 1 and [r for r in rows if r["unit"] == uid][0]["right"]


def test_a_providers_own_payment_refusal_rests_that_arm_and_never_halts_the_batch(stand_in, recorded_proposals, monkeypatch):
    """A 402 from a provider's own pool is not the account's credit. An unattended batch must
    not stop on it: the arm rests and leaves like any failing arm, and the others finish."""
    monkeypatch.setattr(config, "BREAKER_FAILURES", 2)
    monkeypatch.setattr(config, "BREAKER_MAX_OPENS", 1)
    stub = stand_in({"proposals": recorded_proposals, "always": {"deepseek/deepseek-v4.1-flash-1017": "402_upstream"}}, plan=PLAN, scale="0.0002")
    code, lines = run_batch()
    assert code == 0 and not [ln for ln in lines if ln.startswith(("E4-HALT", "E4-SPEND-STOP", "E4-STOP"))], lines[-5:]
    assert any(ln.startswith("E4-ARM-UNAVAILABLE deepseek-v4.1-flash-fp8 part A: breaker") for ln in lines)
    arms = score.score(stub.ledger)["part_a"]["arms"]
    assert arms["sonnet-5.5"]["results"] == 4 and arms["qwen3.8-27b-fp8"]["results"] == 4 and arms["deepseek-v4.1-flash-fp8"]["results"] == 0
    assert "halt" not in [r["e"] for r in Journal(stub.ledger / "batch.jsonl").rows]


def test_an_arm_that_keeps_failing_rests_then_leaves_and_the_batch_goes_on(stand_in, recorded_proposals, monkeypatch):
    monkeypatch.setattr(config, "BREAKER_FAILURES", 2)
    monkeypatch.setattr(config, "BREAKER_MAX_OPENS", 1)
    stub = stand_in({"proposals": recorded_proposals, "always": {"deepseek/deepseek-v4.1-flash-1017": "502"}}, plan=PLAN, scale="0.0002")
    code, lines = run_batch()
    assert code == 0
    for part in ("A", "B"):
        assert any(ln.startswith(f"E4-ARM-RESTING deepseek-v4.1-flash-fp8 part {part}: 2 technical failures in a row; resting 30 minutes (rest 1 of 1)") for ln in lines)
        assert any(ln.startswith(f"E4-ARM-UNAVAILABLE deepseek-v4.1-flash-fp8 part {part}: breaker") for ln in lines)
    arms = score.score(stub.ledger)["part_a"]["arms"]
    assert arms["sonnet-5.5"]["results"] == 4 and arms["qwen3.8-27b-fp8"]["results"] == 4 and arms["deepseek-v4.1-flash-fp8"]["results"] == 0
    events = [r["e"] for r in Journal(stub.ledger / "batch.jsonl").rows]
    assert "breaker_open" in events and "arm_unavailable" in events
    # a later run does not try the arm again
    served = len(stub.served)
    code, lines = run_batch()
    assert code == 0 and len(stub.served) == served


def test_a_model_that_is_gone_takes_its_arm_out_and_the_batch_goes_on(stand_in, recorded_proposals):
    stand_in({"proposals": recorded_proposals, "personas": {"deepseek/deepseek-v4.1-flash-1017": "gone"}}, plan=PLAN)
    code, lines = run_batch()
    assert code == 0 and all(any(ln.startswith(f"E4-ARM-UNAVAILABLE deepseek-v4.1-flash-fp8 part {part}: unavailable") for ln in lines) for part in ("A", "B"))
    assert lines[-1].startswith("E4-BATCH-COMPLETE 10 results, 0 technical failures, 6 not run")


def test_the_spend_cap_stops_the_batch_and_keeps_it_stopped(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "cost_scale": 3_000_000.0}, plan=PLAN)
    code, lines = run_batch()
    assert code == batch.EXIT_SPEND and lines[-1].startswith("E4-SPEND-STOP")
    served = len(stub.served)
    assert 1 <= served <= 3
    code, lines = run_batch()
    assert code == batch.EXIT_SPEND and len(stub.served) == served
    assert_consistent(stub, stub.ledger)


def test_the_keys_own_usage_lifts_the_spend(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "key_usage": 94.999}, plan=PLAN)
    code, lines = run_batch()
    assert code == batch.EXIT_SPEND and stub.served == [], "the key's reported usage alone stops the batch"


def test_a_refused_key_halts_with_one_line(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "auth": "refuse"}, plan=PLAN)
    code, lines = run_batch()
    assert code == batch.EXIT_HALT and lines[-1].startswith("E4-HALT auth") and stub.served == []


def test_spent_credit_halts_and_the_same_line_picks_up(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "script": {"*#3": "402_key"}}, plan=PLAN)
    code, lines = run_batch()
    assert code == batch.EXIT_HALT and lines[-1].startswith("E4-HALT credit")
    stub.scenario["script"] = {}
    code, lines = run_batch()
    assert code == 0 and lines[-1].startswith(f"E4-BATCH-COMPLETE {UNITS} results")
    assert_consistent(stub, stub.ledger)


def test_a_dead_network_pauses_the_batch_and_costs_no_arm_anything(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "down_at_post": 9, "down_seconds": 1.0}, plan=PLAN, scale="0.0005")
    code, lines = run_batch()
    assert code == 0 and lines[-1].startswith(f"E4-BATCH-COMPLETE {UNITS} results, 0 technical failures")
    assert any(ln.startswith("E4-WAIT offline") for ln in lines) and any(ln.startswith("E4-ONLINE") for ln in lines)
    assert_consistent(stub, stub.ledger)


def test_one_writer_at_a_time(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals}, plan=PLAN)
    other = BatchLock(stub.ledger)
    other.acquire()
    code, lines = run_batch()
    assert code == batch.EXIT_PRECONDITION and lines[-1].startswith(f"E4-ALREADY-RUNNING pid {os.getpid()}") and stub.served == []
    assert BatchLock(stub.ledger).holder() == os.getpid()
    other.release()
    assert BatchLock(stub.ledger).holder() is None
    (stub.ledger / ".lock").write_text("999999999")  # a kill's leftover: a file nobody holds, whatever pid it names
    code, lines = run_batch(max_units=1)
    assert code == 0 and not (stub.ledger / ".lock").exists()
    (stub.ledger / ".lock").write_text(str(os.getppid()))  # a leftover that names a live process is still nobody's lock
    code, lines = run_batch(max_units=1)
    assert code == 0 and BatchLock(stub.ledger).holder() is None


def test_no_green_preflight_no_batch(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals}, plan=PLAN)
    code, lines = run_batch(require_preflight=True)
    assert code == batch.EXIT_PRECONDITION and "no green preflight" in lines[-1] and stub.served == []


def test_a_kill_in_the_middle_costs_only_the_call_in_flight(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "delay_s": 0.08}, plan=PLAN)
    env = support.batch_env(stub.url, stub.ledger, PLAN)
    kills = 0
    for threshold in (4, 15, 31):
        proc = support.start_cli(["batch"], env)
        deadline = time.time() + 120
        while len(stub.served) < threshold and proc.poll() is None and time.time() < deadline:
            time.sleep(0.01)
        if proc.poll() is None:
            proc.send_signal(signal.SIGKILL)
            kills += 1
        proc.wait(timeout=30)
        proc.stdout.close()
    assert kills == 3
    done = support.run_cli(["batch"], env)
    assert done.returncode == 0, done.stdout[-2000:]
    assert f"E4-BATCH-COMPLETE {UNITS} results, 0 technical failures, 0 not run" in done.stdout
    assert not (stub.ledger / ".lock").exists()
    intents, outcomes, results, ends = ledger_facts(stub.ledger)
    assert sorted(intents) == sorted(outcomes) and len(intents) == len(set(intents))
    served = [e["call"] for e in stub.served if not e["call"].startswith("anon-")]
    assert len(served) == len(set(served)), "no call id reached the model twice"
    lost = sum(1 for path in iter_unit_files(stub.ledger) for r in Journal(path).rows if r["e"] == "lost")
    assert lost <= kills, "a kill costs at most the one call in flight"
    assert len(served) == len(results) + lost + sum(1 for path in iter_unit_files(stub.ledger) for r in Journal(path).rows if r["e"] == "error")
    assert all(end is not None for end in ends.values())
    scores = json.loads(json.dumps(score.score(stub.ledger)))
    assert scores["part_a"]["arms"]["sonnet-5.5"]["right"] == 4 and scores["part_a"]["arms"]["qwen3.8-27b-fp8"]["right"] == 4
    again = support.run_cli(["batch"], env)
    assert again.returncode == 0 and len([e for e in stub.served if not e["call"].startswith("anon-")]) == len(served)


def test_the_status_verdict_follows_the_lock_and_the_batchs_own_events(stand_in, recorded_proposals):
    v = status.verdict
    assert v(True, []) == "running" and v(False, []) == "not started"
    assert v(False, [{"e": "session_start"}]) == "incomplete"
    assert v(False, [{"e": "session_start"}, {"e": "interrupted"}]) == "incomplete"
    assert v(False, [{"e": "session_start"}, {"e": "halt", "kind": "credit"}]) == "halted (credit)"
    assert v(False, [{"e": "session_start"}, {"e": "halt", "kind": "spend"}]) == "spend-stop"
    assert v(False, [{"e": "session_start"}, {"e": "halt", "kind": "credit"}, {"e": "session_start"}, {"e": "key_check"}, {"e": "session_end"}]) == "complete"
    stub = stand_in({"proposals": recorded_proposals, "script": {"*#3": "402_key"}}, plan=PLAN)
    lines: list[str] = []
    assert status.run(lines.append) == 0 and lines[-1] == "E4-STATUS verdict: not started"
    assert run_batch()[0] == batch.EXIT_HALT
    assert status.run(lines.append) == 0 and lines[-1] == "E4-STATUS verdict: halted (credit)"
    stub.scenario["script"] = {}
    assert run_batch()[0] == 0
    assert status.run(lines.append) == 0 and lines[-1] == "E4-STATUS verdict: complete"
    held = BatchLock(stub.ledger)
    held.acquire()
    try:
        assert status.run(lines.append) == 0 and lines[-1] == "E4-STATUS verdict: running"
    finally:
        held.release()


def test_an_instrument_fault_ends_the_batch_on_one_line_and_frees_the_ledger(stand_in, recorded_proposals, monkeypatch, capsys):
    stub = stand_in({"proposals": recorded_proposals}, plan=PLAN)

    def broken(self):
        raise RuntimeError("an unforeseen fault")

    monkeypatch.setattr(batch.Batch, "prepare", broken)
    code, lines = run_batch()
    assert code == batch.EXIT_FAULT and lines == ["E4-STOP instrument: RuntimeError: an unforeseen fault; the same line continues from the ledger"]
    assert "Traceback" in capsys.readouterr().err and BatchLock(stub.ledger).holder() is None and stub.served == []


def _served_calls(stub) -> list[str]:
    return [e["call"] for e in stub.served if not e["call"].startswith("anon-")]


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_a_stop_asked_for_once_ends_after_the_unit_in_hand_and_cuts_nothing(stand_in, recorded_proposals, signum):
    stub = stand_in({"proposals": recorded_proposals, "delay_s": 0.08}, plan=PLAN)
    env = support.batch_env(stub.url, stub.ledger, PLAN)
    proc = support.start_cli(["batch"], env)
    deadline = time.time() + 120
    while len(stub.served) < 6 and proc.poll() is None and time.time() < deadline:
        time.sleep(0.01)
    proc.send_signal(signum)
    out, _ = proc.communicate(timeout=120)
    assert proc.returncode == batch.EXIT_INTERRUPTED, out[-1500:]
    assert "E4-STOPPING a stop was asked for" in out and out.rstrip().splitlines()[-1].startswith("E4-INTERRUPTED")
    intents, outcomes, _results, ends = ledger_facts(stub.ledger)
    assert sorted(intents) == sorted(outcomes) and all(end is not None for end in ends.values()), "the unit in hand ended; nothing was cut"
    assert 0 < len(ends) < UNITS and BatchLock(stub.ledger).holder() is None
    lines: list[str] = []
    assert status.run(lines.append) == 0 and lines[-1] == "E4-STATUS verdict: incomplete"
    done = support.run_cli(["batch"], env)
    assert done.returncode == 0 and f"E4-BATCH-COMPLETE {UNITS} results, 0 technical failures, 0 not run" in done.stdout
    assert len(_served_calls(stub)) == len(set(_served_calls(stub)))
    assert sum(1 for path in iter_unit_files(stub.ledger) for r in Journal(path).rows if r["e"] == "lost") == 0


def test_a_second_stop_inside_the_server_client_task_ends_clean(stand_in, recorded_proposals, monkeypatch, capfd, caplog):
    """The landing a sitting met on a Mac. The request that ends the batch now arrives while the
    server client's own task is reading a tool's answer. An interrupt raised there comes back
    wrapped in that task group's exception group, and the event loop prints it at shutdown. So
    the handler leaves a mark there, and the conversation ends at its next step, from its own
    frame. The signals are sent from inside that task, so the landing is the same on every
    machine. TERM is the signal: it is the one a detached batch hears, and an earlier test in
    the same process may have left Control-C ignored."""
    from mcp import types

    plan = {"arms": ["sonnet-5.5"], "fixtures": ["a01-jfk-cancelled"], "repeats_a": 1, "repeats_b": 0}
    stub = stand_in({"proposals": recorded_proposals}, plan=plan)
    real = types.JSONRPCMessage.model_validate_json
    fired: list[str] = []

    def reading(line, *args, **kwargs):  # runs inside the client's reader task, once per line the server writes
        message = real(line, *args, **kwargs)
        if not fired and '"isError"' in line:  # the first tool answer of the conversation
            if getattr(signal.getsignal(signal.SIGTERM), "__name__", "") != "_on_stop_signal":
                fired.append("the batch's handler is not installed")
                return message
            fired.append("first")
            signal.raise_signal(signal.SIGTERM)  # to this thread: the handler runs here, before the next line
            fired.append("second")
            signal.raise_signal(signal.SIGTERM)
            fired.append(f"marked: {host.INTERRUPTS.asked}, open: {host.INTERRUPTS.open}")
        return message

    monkeypatch.setattr(types.JSONRPCMessage, "model_validate_json", staticmethod(reading))
    gc.collect()  # anything an earlier test left for the collector says so now, not during this run
    caplog.clear()
    before = signal.signal(signal.SIGTERM, signal.SIG_DFL)
    try:
        with caplog.at_level("DEBUG"):
            code, lines = run_batch()
    finally:
        signal.signal(signal.SIGTERM, before)
    captured = capfd.readouterr()
    assert fired == ["first", "second", "marked: True, open: False"], fired
    assert code == batch.EXIT_INTERRUPTED and lines[-1].startswith("E4-INTERRUPTED"), lines
    assert "E4-STOPPING" in captured.out
    assert "Traceback" not in captured.out + captured.err, (captured.out + captured.err)[-3000:]
    assert not [r for r in caplog.records if r.name == "asyncio" and r.levelname in ("ERROR", "CRITICAL")], [r.getMessage() for r in caplog.records]
    assert BatchLock(stub.ledger).holder() is None
    _intents, _outcomes, _results, ends = ledger_facts(stub.ledger)
    assert list(ends.values()) == [None], "the unit in hand was left open, with no result made of the interrupt"
    tools = [r for path in iter_unit_files(stub.ledger) for r in Journal(path).rows if r["e"] == "tool"]
    assert len(tools) >= 1, "the tool answer that was being read has its row"
    monkeypatch.setattr(types.JSONRPCMessage, "model_validate_json", real)
    code, lines = run_batch()
    assert code == 0 and "E4-BATCH-COMPLETE 1 results, 0 technical failures, 0 not run" in lines[-1], lines
    assert len(_served_calls(stub)) == len(set(_served_calls(stub)))


# Where the two stop requests are sent. The first: a moment after the batch's first line (the
# unit's server is starting), or once the unit has a row (its conversation is under way). The
# second: this many seconds after the first was heard. Which step each one meets depends on the
# machine; the outcome must not.
STOP_LANDINGS = (
    [("starting", w) for w in (0.0, 0.15, 0.6)]
    + [("under way", w) for w in (0.0, 0.05, 0.12, 0.2, 0.3, 0.45, 0.7, 1.1, 1.3, 1.6, 2.5)]
)


@pytest.mark.parametrize("first,wait_s", STOP_LANDINGS)
def test_a_second_stop_ends_clean_wherever_it_lands(stand_in, recorded_proposals, first, wait_s):
    """The second request can arrive while the server starts, during a model call, during a
    tool call, between calls, while the server closes, or after the batch has said its last
    line. Wherever it lands: the same exit, the same last line, no traceback, the lock free,
    no interrupt read as a result, and a ledger the same line can continue."""
    plan = {"arms": ["sonnet-5.5"], "fixtures": ["a01-jfk-cancelled", "a11-abstain-missing-field"], "repeats_a": 1, "repeats_b": 0}
    stub = stand_in({"proposals": recorded_proposals, "delay_s": 0.3}, plan=plan)
    env = support.batch_env(stub.url, stub.ledger, plan)
    proc = support.start_cli(["batch"], env)
    seen: list[str] = []
    for line in proc.stdout:
        seen.append(line)
        if line.startswith("E4-BATCH-START"):
            break
    assert seen and seen[-1].startswith("E4-BATCH-START"), seen
    if first == "starting":
        time.sleep(0.15)
    else:
        deadline = time.time() + 60
        while not list(iter_unit_files(stub.ledger)) and proc.poll() is None and time.time() < deadline:
            time.sleep(0.005)
    proc.send_signal(signal.SIGINT)
    for line in proc.stdout:
        seen.append(line)
        if line.startswith("E4-STOPPING"):
            break
    assert seen[-1].startswith("E4-STOPPING"), seen
    time.sleep(wait_s)
    try:
        proc.send_signal(signal.SIGINT)
    except ProcessLookupError:
        pass  # the batch had already ended on the first request
    out = "".join(seen) + proc.stdout.read()
    proc.wait(timeout=90)
    assert proc.returncode == batch.EXIT_INTERRUPTED, out[-1500:]
    assert out.rstrip().splitlines()[-1].startswith("E4-INTERRUPTED"), out[-1500:]
    assert "Traceback" not in out and "Exception" not in out and "Error" not in out, out[-3000:]
    assert out.count("E4-INTERRUPTED") == 1 and out.count("E4-STOPPING") == 1, out[-1500:]
    assert BatchLock(stub.ledger).holder() is None
    _intents, _outcomes, _results, ends = ledger_facts(stub.ledger)
    assert all(end is None or end["status"] == "answered" for end in ends.values()), ends
    lines: list[str] = []
    assert status.run(lines.append) == 0 and lines[-1] == "E4-STATUS verdict: incomplete"
    done = support.run_cli(["batch"], env)  # the same line continues, and repeats no call that has a row
    assert done.returncode == 0 and "E4-BATCH-COMPLETE 2 results, 0 technical failures, 0 not run" in done.stdout, done.stdout[-1500:]
    assert len(_served_calls(stub)) == len(set(_served_calls(stub)))


def test_a_stop_asked_for_twice_ends_now_and_the_same_line_continues(stand_in, recorded_proposals):
    plan = {"arms": ["sonnet-5.5"], "fixtures": ["a01-jfk-cancelled", "a11-abstain-missing-field"], "repeats_a": 1, "repeats_b": 0}
    stub = stand_in({"proposals": recorded_proposals, "delay_s": 1.0}, plan=plan)
    env = support.batch_env(stub.url, stub.ledger, plan)
    proc = support.start_cli(["batch"], env)
    deadline = time.time() + 120
    while len(stub.served) < 1 and proc.poll() is None and time.time() < deadline:
        time.sleep(0.01)
    proc.send_signal(signal.SIGINT)
    seen: list[str] = []
    for line in proc.stdout:  # the first request is heard: the batch says so, with its unit still in hand
        seen.append(line)
        if line.startswith("E4-STOPPING"):
            break
    assert seen and seen[-1].startswith("E4-STOPPING"), seen
    proc.send_signal(signal.SIGINT)  # the second ends it now, inside that unit
    out = "".join(seen) + proc.stdout.read()
    proc.wait(timeout=60)
    assert proc.returncode == batch.EXIT_INTERRUPTED and out.rstrip().splitlines()[-1].startswith("E4-INTERRUPTED"), out[-1500:]
    assert "Traceback" not in out and BatchLock(stub.ledger).holder() is None
    _intents, _outcomes, _results, ends = ledger_facts(stub.ledger)
    assert any(end is None for end in ends.values()), "the unit in hand was left open"
    done = support.run_cli(["batch"], env)
    assert done.returncode == 0 and "E4-BATCH-COMPLETE 2 results, 0 technical failures, 0 not run" in done.stdout
    intents, outcomes, _results, ends = ledger_facts(stub.ledger)
    assert sorted(intents) == sorted(outcomes) and len(intents) == len(set(intents)) and all(end is not None for end in ends.values())
    assert len(_served_calls(stub)) == len(set(_served_calls(stub)))
    assert sum(1 for path in iter_unit_files(stub.ledger) for r in Journal(path).rows if r["e"] == "lost") <= 1


def test_a_stop_asked_for_while_every_arm_rests_is_heard(stand_in, recorded_proposals, monkeypatch):
    monkeypatch.setattr(config, "BREAKER_FAILURES", 1)
    plan = {"arms": ["sonnet-5.5"], "fixtures": ["a01-jfk-cancelled", "a11-abstain-missing-field"], "repeats_a": 1, "repeats_b": 0}
    stand_in({"proposals": recorded_proposals, "always": {"anthropic/claude-sonnet-5.5": "502"}}, plan=plan, scale="0.0002")
    naps: list[float] = []
    b = batch.Batch(lambda line: None, require_preflight=False)

    def nap(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) > 8:  # the arm is resting and the batch is napping: a person asks it to stop
            b.stopping = True

    b.sleep = nap
    assert b.run() == batch.EXIT_INTERRUPTED and len(naps) < 40


def test_a_line_that_cannot_be_printed_never_stops_an_instrument(monkeypatch):
    from e4 import __main__ as door

    def closed(*_args, **_kwargs):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr("builtins.print", closed)
    door._line("E4 [1/1] a line for a terminal that has gone")


def test_a_detached_batch_does_not_hear_the_terminal_and_stops_on_term(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "delay_s": 0.08}, plan=PLAN)
    env = support.batch_env(stub.url, stub.ledger, PLAN)
    proc = support.start_cli(["batch", "--detached"], env)
    deadline = time.time() + 120
    while len(stub.served) < 4 and proc.poll() is None and time.time() < deadline:
        time.sleep(0.01)
    assert os.getsid(proc.pid) == proc.pid != os.getsid(0), "the batch left this session for one of its own"
    proc.send_signal(signal.SIGINT)
    proc.send_signal(signal.SIGHUP)
    before = len(stub.served)
    while len(stub.served) < before + 6 and proc.poll() is None and time.time() < deadline:
        time.sleep(0.01)
    assert proc.poll() is None and len(stub.served) >= before + 6, "neither signal a terminal sends stopped it"
    proc.send_signal(signal.SIGTERM)
    out, _ = proc.communicate(timeout=120)
    assert proc.returncode == batch.EXIT_INTERRUPTED and "E4-STOPPING" in out and "E4-INTERRUPTED" in out
    done = support.run_cli(["batch"], env)
    assert done.returncode == 0 and f"E4-BATCH-COMPLETE {UNITS} results, 0 technical failures, 0 not run" in done.stdout


def test_the_keep_awake_helper_waits_on_this_process_and_is_never_fatal(monkeypatch, tmp_path):
    seen: list = []
    monkeypatch.setattr(batch.shutil, "which", lambda name: None)
    batch.keep_awake()  # no helper on this machine: nothing happens

    class Recorder:
        def __init__(self, argv, **kwargs):
            seen.append((argv, kwargs))

    monkeypatch.setattr(batch.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(batch.subprocess, "Popen", Recorder)
    batch.keep_awake()
    argv, kwargs = seen[0]
    assert argv == ["/usr/bin/caffeinate", "-ims", "-w", str(os.getpid())] and kwargs["start_new_session"] is True

    def refuse(*_a, **_k):
        raise OSError("cannot start")

    monkeypatch.setattr(batch.subprocess, "Popen", refuse)
    batch.keep_awake()


def test_one_parts_failures_never_rest_the_other(stand_in, recorded_proposals, monkeypatch):
    monkeypatch.setattr(config, "BREAKER_FAILURES", 2)
    monkeypatch.setattr(config, "BREAKER_MAX_OPENS", 1)
    plan = {**PLAN, "fixtures": PLAN["fixtures"] + ["silver-cleanup-nyc-planes", "silver-cleanup-nyc-weather"]}
    stub = stand_in({"proposals": recorded_proposals, "always": {"qwen/qwen3.8-27b#B": "502"}}, plan=plan, scale="0.0002")
    code, lines = run_batch()
    assert code == 0
    assert any(ln.startswith("E4-ARM-RESTING qwen3.8-27b-fp8 part B") for ln in lines)
    assert any(ln.startswith("E4-ARM-UNAVAILABLE qwen3.8-27b-fp8 part B: breaker") for ln in lines)
    assert not any("qwen3.8-27b-fp8 part A" in ln for ln in lines if ln.startswith("E4-ARM"))
    scores = score.score(stub.ledger)
    assert scores["part_a"]["arms"]["qwen3.8-27b-fp8"]["results"] == 4, "Part A of the same arm ran whole"
    assert scores["part_b"]["arms"]["deepseek-v4.1-flash-fp8"]["technical"] == 0
    events = [(r["e"], r.get("arm"), r.get("part")) for r in Journal(stub.ledger / "batch.jsonl").rows]
    assert ("breaker_open", "qwen3.8-27b-fp8", "B") in events and ("arm_unavailable", "qwen3.8-27b-fp8", "B") in events
    # a later run keeps the part out and sends nothing
    served = len(stub.served)
    assert run_batch()[0] == 0 and len(stub.served) == served


def test_the_worktree_check_reads_the_status_whole_and_leaves_the_ledger_alone(tmp_path, monkeypatch):
    import subprocess

    repo = tmp_path / "repo with a space"
    (repo / "e4" / "ledger").mkdir(parents=True)
    (repo / "docs" / "experiments" / "e4").mkdir(parents=True)

    def g(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=repo, check=True, capture_output=True)

    g("init", "-q", "-b", config.BRANCH)
    (repo / "e4" / "config.py").write_text("x = 1\n")
    (repo / "docs" / "experiments" / "e4" / "KEY.md").write_text("key\n")
    g("add", "-A")
    g("commit", "-q", "-m", "instruments")
    monkeypatch.setattr(config, "REPO", repo)
    assert batch.tree_problems() == []
    (repo / "e4" / "ledger" / "preflight.json").write_text("{}\n")  # an untracked ledger is never a problem
    assert batch.tree_problems() == []
    g("add", "-A")
    g("commit", "-q", "-m", "evidence")
    (repo / "e4" / "ledger" / "preflight.json").write_text("{\"again\": 1}\n")  # nor is a committed ledger that moved
    assert batch.tree_problems() == []
    (repo / "e4" / "config.py").write_text("x = 2\n")
    assert batch.tree_problems() == ["e4 differs from the commit: M e4/config.py"]
    g("checkout", "--", "e4/config.py")
    (repo / "e4" / "new.py").write_text("y = 1\n")
    assert batch.tree_problems() == ["e4 differs from the commit: ?? e4/new.py"]
    (repo / "e4" / "new.py").unlink()
    g("checkout", "-q", "-b", "elsewhere")
    assert batch.tree_problems() == [f"the branch is elsewhere, not {config.BRANCH}"]
