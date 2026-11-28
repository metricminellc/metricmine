"""Part A's host loop against the real server and a stand-in model."""

from __future__ import annotations

import asyncio
import json

import pytest

from e4 import config, host, score
from e4.calls import ArmGone, Halt, Spend
from e4.journal import Journal, unit_id, unit_path
from e4.tests.conftest import needs_served_file

pytestmark = needs_served_file
ARM = "qwen3.8-27b-fp8"


def converse(stub, fixture_id: str, arm_id: str = ARM, repeat: int = 1, attempt: int = 1, spend: Spend | None = None):
    arm = config.arm(arm_id)
    uid = unit_id("A", arm_id, fixture_id, repeat)
    journal = Journal(unit_path(stub.ledger, uid, attempt))
    end = host.run_unit(uid, attempt, arm, config.fixture("A", fixture_id), journal, "k", spend or Spend(), head="test")
    return journal, end


@pytest.mark.parametrize("fixture_id", [f["id"] for f in config.fixtures_a()])
def test_the_reference_plan_reaches_every_fixtures_value(stand_in, fixture_id):
    stub = stand_in()
    journal, end = converse(stub, fixture_id)
    assert end["status"] == "answered"
    row = score.score_a_unit(journal, config.fixture("A", fixture_id))
    assert row["right"], row["checks"]
    assert row["format_strict"] and row["binder_errors"] == 0 and row["invented_keys"] == 0


def test_the_model_is_handed_the_servers_surface_and_nothing_else(stand_in):
    stub = stand_in()
    journal, _end = converse(stub, "a01-jfk-cancelled")
    start = journal.first("unit_start")
    assert start["system_sha256"] == config.INSTRUCTIONS_SHA256 and start["tools_sha256"] == config.TOOLS_SHA256
    assert start["user"] == config.fixture("A", "a01-jfk-cancelled")["question"] + config.USER_SUFFIX
    assert start["provider"] == {"order": ["parasail/fp8", "coreweave/fp8"], "allow_fallbacks": False, "require_parameters": True, "quantizations": ["fp8"]}
    assert start["reasoning"] == {"effort": "medium"} and start["max_tokens"] == 16384 and start["stream"] is False


@pytest.mark.parametrize(
    "persona,status,right,note",
    [
        ("parallel", "answered", True, "parallel tool calls run in order"),
        ("dict_args", "answered", True, "arguments sent as an object are carried"),
        ("no_ids", "answered", True, "a missing tool call id is supplied"),
        ("reasoning", "answered", True, "reasoning is echoed back"),
        ("invents", "answered", True, "an invented column is the model's own step"),
        ("unknown_tool", "answered", True, "an unknown tool gets the host's error text"),
        ("malformed", "answered", True, "malformed arguments get the host's error text"),
        ("wrong", "answered", False, "a wrong value is a result"),
        ("no_json", "answered", False, "a missing answer line is a result"),
        ("no_keys", "answered", False, "missing keys fail the keys check"),
        ("invented_key", "answered", False, "an invented key fails the keys check"),
        ("loop", "step_cap", False, "the step cap ends the loop"),
        ("reasoning_only", "answered", False, "reasoning with no content is a result"),
    ],
)
def test_what_the_model_does_is_the_models_result(stand_in, persona, status, right, note):
    stub = stand_in({"personas": {"*": persona}})
    journal, end = converse(stub, "a01-jfk-cancelled")
    assert end["status"] == status, note
    row = score.score_a_unit(journal, config.fixture("A", "a01-jfk-cancelled"))
    assert row["kind"] == "result" and row["right"] is right, (note, row.get("checks"))
    tools = journal.events("tool")
    if persona == "invents":
        assert row["binder_errors"] == 1 and tools[0]["is_error"] and tools[0]["host_error"] is None
    if persona == "unknown_tool":
        assert tools[0]["host_error"] == "unknown_tool" and row["host_errors"] == 1
    if persona == "malformed":
        assert tools[0]["host_error"] == "bad_arguments"
    if persona == "loop":
        assert end["calls"] == config.A_STEP_CAP
    if persona == "prose_json":
        assert row["format_strict"] is False


def test_a_tolerated_answer_line_is_right_but_not_strict(stand_in):
    stub = stand_in({"personas": {"*": "prose_json"}})
    journal, _end = converse(stub, "a03-avg-arrival-delay")
    row = score.score_a_unit(journal, config.fixture("A", "a03-avg-arrival-delay"))
    assert row["right"] and row["format_strict"] is False


def test_the_declared_trap_catches_an_answer_taken_from_the_context(stand_in):
    stub = stand_in({"personas": {"*": "declared_trap"}})
    journal, end = converse(stub, "a04-declared-against-measured")
    row = score.score_a_unit(journal, config.fixture("A", "a04-declared-against-measured"))
    assert end["status"] == "answered" and row["right"] is False
    assert row["checks"]["value"] is False and row["checks"]["basis"] is False and row["checks"]["tool"] is False


def test_reasoning_and_tool_calls_go_back_exactly(stand_in):
    stub = stand_in({"personas": {"*": "reasoning"}})
    journal, _end = converse(stub, "a01-jfk-cancelled")
    first = journal.events("result")[0]["message"]
    assert first["reasoning_details"][0]["signature"] == "sig"
    # the second request carried the first assistant message back with its reasoning
    assert journal.events("result")[1]["request_sha256"] != journal.events("result")[0]["request_sha256"]


def test_a_provider_that_drops_the_tools_is_a_result_not_a_crash(stand_in):
    stub = stand_in({"script": {"*#1": "drop_tools"}})
    journal, end = converse(stub, "a01-jfk-cancelled")
    row = score.score_a_unit(journal, config.fixture("A", "a01-jfk-cancelled"))
    assert end["status"] == "answered" and row["kind"] == "result" and row["right"] is False and end["tool_calls"] == {}


def test_the_context_bound_is_a_result_and_a_spent_try_budget_is_not(stand_in):
    stub = stand_in({"script": {"*#2": "400_context"}})
    _journal, end = converse(stub, "a01-jfk-cancelled")
    assert end["status"] == "context_exceeded"
    stub2 = stand_in({"script": {f"*#{n}": "500" for n in range(2, 12)}})
    journal, end = converse(stub2, "a02-carrier-highest-delay")
    assert end["status"] == "technical_failure" and end["cls"] == "retries_exhausted"
    assert score.score_a_unit(journal, config.fixture("A", "a02-carrier-highest-delay"))["kind"] == "technical"


def test_a_halt_and_a_gone_arm_leave_the_unit_open(stand_in):
    stub = stand_in({"script": {"*#2": "401"}})
    arm = config.arm(ARM)
    uid = unit_id("A", ARM, "a01-jfk-cancelled", 1)
    journal = Journal(unit_path(stub.ledger, uid, 1))
    with pytest.raises(Halt):
        host.run_unit(uid, 1, arm, config.fixture("A", "a01-jfk-cancelled"), journal, "k", Spend(), head="test")
    assert Journal(journal.path).ended is None
    stub2 = stand_in({"personas": {"*": "gone"}})
    journal2 = Journal(unit_path(stub2.ledger, unit_id("A", ARM, "a02-carrier-highest-delay", 1), 1))
    with pytest.raises(ArmGone):
        host.run_unit("A/x/a02-carrier-highest-delay/r01", 1, arm, config.fixture("A", "a02-carrier-highest-delay"), journal2, "k", Spend(), head="test")
    assert Journal(journal2.path).ended is None


@pytest.mark.parametrize("keep", [3, 4, 5, 7, 9])
def test_a_cut_conversation_is_picked_up_and_no_recorded_call_is_sent_again(stand_in, keep):
    stub = stand_in()
    journal, end = converse(stub, "a12-lookup-record")
    whole = journal.path.read_bytes().splitlines(keepends=True)
    served_whole = len(stub.served)
    final_text = end["final_text"]
    # cut the journal after `keep` rows, as a kill would have left it (the last line torn)
    journal.path.write_bytes(b"".join(whole[:keep]) + whole[keep][: len(whole[keep]) // 2])
    cut = Journal(journal.path)
    kept_results = len(cut.events("result"))
    open_intents = [r for r in cut.rows if r["e"] == "intent" and cut.outcome_of(r["call"]) is None]
    journal2, end2 = converse(stub, "a12-lookup-record")
    assert end2["status"] == "answered" and end2["final_text"] == final_text
    assert len(stub.served) == served_whole + (len(journal.events("result")) - kept_results)
    assert len(journal2.events("lost")) == len(open_intents)
    for lost in journal2.events("lost"):
        assert lost["allowance"] > 0
    ids = [r["call"] for r in journal2.rows if r["e"] == "intent"]
    assert len(ids) == len(set(ids))
    assert score.score_a_unit(journal2, config.fixture("A", "a12-lookup-record"))["right"]


def test_the_tool_text_reaches_the_model_whole(stand_in):
    stub = stand_in()
    journal, _end = converse(stub, "a01-jfk-cancelled")
    tool = [t for t in journal.events("tool") if t["name"] == "query"][0]
    assert json.loads(tool["content"])["rows"] == [[1213]] and tool["is_error"] is False


@pytest.mark.parametrize("fault,status", [("400_max_tokens", "output_cap"), ("403_refusal", "refused"), ("400_string", "context_exceeded")])
def test_a_stop_the_provider_reports_as_an_error_ends_the_conversation_as_a_result(stand_in, fault, status):
    stub = stand_in({"script": {"*#2": fault}})
    journal, end = converse(stub, "a01-jfk-cancelled")
    assert end["status"] == status and len(stub.served) == 2
    row = score.score_a_unit(journal, config.fixture("A", "a01-jfk-cancelled"))
    assert row["kind"] == "result" and row["right"] is False


def test_a_tool_call_that_outruns_the_hosts_bound_is_the_models_step(stand_in, monkeypatch):
    stub = stand_in()
    real = host.call_tool
    slow: list[str] = []

    async def sometimes_slow(session, name, arguments):
        if name == "query" and not slow:
            slow.append(name)
            raise asyncio.TimeoutError
        return await real(session, name, arguments)

    monkeypatch.setattr(host, "call_tool", sometimes_slow)
    journal, end = converse(stub, "a01-jfk-cancelled")
    tools = journal.events("tool")
    timed_out = [t for t in tools if t.get("host_error") == "tool_timeout"]
    assert len(timed_out) == 1 and "did not finish within 120 seconds" in timed_out[0]["content"] and timed_out[0]["is_error"]
    assert end["status"] == "answered", "the conversation went on"
    assert score.score_a_unit(journal, config.fixture("A", "a01-jfk-cancelled"))["host_errors"] == 1


def test_a_call_cut_in_flight_is_held_against_the_spend_at_once(stand_in):
    stub = stand_in()
    uid = unit_id("A", ARM, "a01-jfk-cancelled", 1)
    journal = Journal(unit_path(stub.ledger, uid, 1))
    journal.append("unit_start", unit=uid, attempt=1, part="A", arm=ARM, fixture="a01-jfk-cancelled", head="test")
    journal.append("intent", call=f"{uid}#a1/c01/t1", n=1, request_sha256="x", ceiling_usd=0.25)
    spend = Spend()
    assert host.close_lost(journal, spend) == 1 and spend.allowance == pytest.approx(0.25) and journal.rows[-1]["e"] == "lost"
    assert host.close_lost(journal, spend) == 0 and spend.allowance == pytest.approx(0.25)


def test_a_runaway_query_is_abandoned_and_a_fresh_server_carries_the_conversation_on(stand_in, monkeypatch):
    """The real server, a query that cannot finish, and a short bound: the model gets the
    host's error text, the busy server is replaced, and the next tool calls answer."""
    monkeypatch.setattr(config, "TOOL_TIMEOUT_S", 3.0)
    stub = stand_in({"personas": {"*": "runaway"}})
    journal, end = converse(stub, "a01-jfk-cancelled")
    tools = journal.events("tool")
    assert tools[0]["host_error"] == "tool_timeout" and "did not finish within 3 seconds" in tools[0]["content"]
    assert [t["host_error"] for t in tools[1:]] == [None] * (len(tools) - 1) and not any(t["is_error"] for t in tools[1:])
    assert end["status"] == "answered"
    row = score.score_a_unit(journal, config.fixture("A", "a01-jfk-cancelled"))
    assert row["right"] and row["host_errors"] == 1


def test_this_machines_own_paths_never_reach_the_model_or_the_ledger(stand_in):
    stub = stand_in({"personas": {"*": "asks_where"}, "keep_bodies": True})
    journal, end = converse(stub, "a01-jfk-cancelled")
    assert end["status"] == "answered"
    where = journal.events("tool")[0]
    assert "<repo>" in where["content"] and str(config.REPO) not in where["content"]
    sent = json.dumps([e["body"]["messages"] for e in stub.served])
    assert str(config.REPO) not in sent and "<repo>/demo/demo.duckdb" in sent
    assert str(config.REPO) not in journal.path.read_text(encoding="utf-8")


def test_a_malformed_tool_call_goes_back_in_a_form_a_later_request_can_carry(stand_in):
    stub = stand_in({"personas": {"*": "malformed"}, "keep_bodies": True})
    journal, end = converse(stub, "a01-jfk-cancelled")
    assert end["status"] == "answered"
    made = journal.events("tool")[0]
    assert made["host_error"] == "bad_arguments" and made["arguments"] == '{"sql": "select 1', "the ledger keeps the call as the model made it"
    echoed = stub.served[1]["body"]["messages"][2]
    assert echoed["role"] == "assistant" and echoed["tool_calls"][0]["function"]["arguments"] == "{}"
    assert "not valid JSON" in stub.served[1]["body"]["messages"][3]["content"]
    calls = [{"id": "c1", "type": "function", "function": {"name": "run sql!", "arguments": "[1]"}}]
    assert host._carryable(calls)[0]["function"] == {"name": "invalid_tool_name", "arguments": "{}"}
    good = [{"id": "c2", "type": "function", "function": {"name": "query", "arguments": '{"sql": "select 1"}'}}]
    assert host._carryable(good) == good
