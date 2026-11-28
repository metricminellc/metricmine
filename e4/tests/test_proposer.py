"""Part B: head's proposers through the adapter, against a stand-in model."""

from __future__ import annotations

import json

import pytest

from e4 import config, proposer, score
from e4.calls import Spend
from e4.journal import Journal, unit_id, unit_path

ARM = "qwen3.8-27b-fp8"


def fake_lint(_path):
    return True, "lint skipped in this test"


def run(stub, fixture_id: str, lint=fake_lint, attempt: int = 1):
    uid = unit_id("B", ARM, fixture_id, 1)
    journal = Journal(unit_path(stub.ledger, uid, attempt))
    end = proposer.run_unit(uid, attempt, config.arm(ARM), config.fixture("B", fixture_id), journal, "k", Spend(), head="test", lint_runner=lint)
    return journal, end


@pytest.mark.parametrize("fixture_id", [f["id"] for f in config.fixtures_b()])
def test_every_fixture_runs_through_heads_harness(stand_in, recorded_proposals, fixture_id):
    stub = stand_in({"proposals": recorded_proposals})
    journal, end = run(stub, fixture_id)
    assert end["status"] == "completed" and end["disposition"] == "draft_written" and end["attempts"] == 1
    assert end["first_attempt"] == {"stop_reason": "end_turn", "schema_pass": True, "groundedness_pass": True, "completeness_pass": True, "lint_pass": True, "errors": 0}
    assert set(end["evidence_files"]) == {"record.json", "proposal.json", "draft.odcs.yaml"}
    row = score.score_b_unit(journal, config.fixture("B", fixture_id))
    assert row["kind"] == "result" and row["first_pass"] and row["first_in_cap"]
    if config.fixture("B", fixture_id).get("oracle"):
        assert row["agree"] is not None and 0.0 <= row["normalized"] <= 1.0


def test_the_request_is_heads_call_translated(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals})
    journal, _end = run(stub, "silver-cleanup-nyc-airlines")
    start = journal.first("unit_start")
    assert start["reasoning"] == {"effort": "high"} and start["max_tokens"] == 16384 and start["max_retries"] == 2 and start["stream"] is True
    assert stub.served[0]["stream"] is True and stub.served[0]["order"] == ["parasail/fp8", "coreweave/fp8"]


def test_the_real_linter_gates_a_draft(stand_in, recorded_proposals):
    import shutil

    if shutil.which("datacontract") is None:
        pytest.skip("datacontract is not on PATH")
    stub = stand_in({"proposals": recorded_proposals})
    _journal, end = run(stub, "mapping-propose-airport-weather", lint=None)
    assert end["disposition"] == "draft_written" and end["first_attempt"]["lint_pass"] is True


def test_the_evidence_carries_no_local_path(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals})
    journal, end = run(stub, "amend-silver-invoice-lines-f28")
    evidence = journal.path.parent / "r01.a1.evidence"
    record = json.loads((evidence / "record.json").read_text(encoding="utf-8"))
    text = json.dumps(record)
    assert str(config.REPO) not in text and record["model_id"] == "qwen/qwen3.8-27b"
    assert record["profile_path"] == "profiles/silver.silver_invoice_lines/v0002.json"
    assert record["inputs"][1]["path"] == "e4/fixtures/silver_invoice_lines@1.2.0.odcs.yaml"
    assert record["draft_path"].startswith("proposals/") and end["stance"] == "amend"


@pytest.mark.parametrize(
    "persona,disposition,attempts,first_pass,calls",
    [
        ("repair", "draft_written", 2, False, 2),
        ("invalid_json", "failed_closed", 3, False, 3),
        ("schema_violation", "failed_closed", 3, False, 3),
        ("truncated", "failed_closed", 3, False, 3),
    ],
)
def test_the_repair_turns_and_the_fail_closed_exit(stand_in, recorded_proposals, persona, disposition, attempts, first_pass, calls):
    stub = stand_in({"proposals": recorded_proposals, "personas": {"*": persona}})
    journal, end = run(stub, "mapping-propose-airport-weather")
    assert end["status"] == "completed" and end["disposition"] == disposition and end["attempts"] == attempts and end["calls"] == calls
    row = score.score_b_unit(journal, config.fixture("B", "mapping-propose-airport-weather"))
    assert row["first_pass"] is first_pass
    if persona == "truncated":
        assert row["first_in_cap"] is False and end["first_attempt"]["stop_reason"] == "max_tokens"
    if disposition == "failed_closed":
        assert row["normalized"] == 0.0 and "raw_response.txt" in end["evidence_files"]


def test_a_cut_run_is_replayed_and_only_the_missing_call_is_sent(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "personas": {"*": "repair"}})
    journal, end = run(stub, "mapping-propose-airport-weather")
    assert end["calls"] == 2 and len(stub.served) == 2
    lines = journal.path.read_bytes().splitlines(keepends=True)
    # keep unit_start and the first call's intent and result; the kill came during the repair call
    journal.path.write_bytes(b"".join(lines[:4]))
    again, end2 = run(stub, "mapping-propose-airport-weather")
    assert end2["status"] == "completed" and end2["disposition"] == "draft_written" and end2["attempts"] == 2
    assert len(stub.served) == 3 and len(again.events("lost")) == 1
    assert [r["n"] for r in again.events("result")] == [1, 2]


def test_a_transport_failure_is_technical_and_never_a_failed_closed_result(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "script": {f"*#{n}": "502" for n in range(1, 9)}})
    journal, end = run(stub, "silver-cleanup-nyc-airlines")
    assert end["status"] == "technical_failure" and end["cls"] == "retries_exhausted"
    assert not (journal.path.parent / "r01.a1.evidence").exists()
    assert score.score_b_unit(journal, config.fixture("B", "silver-cleanup-nyc-airlines"))["kind"] == "technical"


def test_the_allow_list_is_widened_in_process_only():
    from metricmine.agents import models

    before = set(models.MODELS)
    proposer.allow_model(config.arm(ARM))
    assert set(models.MODELS) == before | {"qwen/qwen3.8-27b"} or "qwen/qwen3.8-27b" in before
    assert models.DEFAULT_MODEL == "claude-sonnet-5"
    source = (config.REPO / "src" / "metricmine" / "agents" / "models.py").read_text(encoding="utf-8")
    assert "qwen" not in source


def test_the_models_own_stop_and_an_empty_turn_reach_the_harness_as_an_incomplete_answer(stand_in, recorded_proposals):
    """The provider ends the first call at the output cap and says so as an error. The harness
    reads an incomplete proposal, and its repair turn goes out with a placeholder in place of
    the empty assistant message the harness itself builds."""
    stub = stand_in({"proposals": recorded_proposals, "script": {"*#1": "400_max_tokens"}, "keep_bodies": True})
    uid = unit_id("B", "qwen3.8-27b-fp8", "silver-cleanup-nyc-airlines", 1)
    journal = Journal(unit_path(stub.ledger, uid, 1))
    end = proposer.run_unit(uid, 1, config.arm("qwen3.8-27b-fp8"), config.fixture("B", "silver-cleanup-nyc-airlines"), journal, "k", Spend(), head="test")
    assert end["status"] == "completed" and end["disposition"] == "draft_written" and end["attempts"] == 2
    assert end["first_attempt"]["stop_reason"] == "max_tokens" and end["first_attempt"]["schema_pass"] is False
    assert len(stub.served) == 2 and [r["e"] for r in journal.rows].count("error") == 1
    repair = stub.served[1]["body"]["messages"]
    assert [m["role"] for m in repair] == ["system", "user", "assistant", "user"] and repair[2]["content"] == proposer.EMPTY_TURN
    assert "not end_turn" in repair[3]["content"]


def test_the_lint_step_is_bounded_and_its_failure_to_run_is_the_instruments(monkeypatch, tmp_path):
    from e4.calls import TechnicalFailure

    seen: dict = {}

    class Done:
        returncode, stdout, stderr = 0, "ok", ""

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return Done()

    monkeypatch.setattr(proposer.subprocess, "run", fake_run)
    assert proposer.bounded_lint(tmp_path / "draft.odcs.yaml") == (True, "ok")
    assert seen["argv"][:2] == ["datacontract", "lint"] and seen["timeout"] == config.LINT_TIMEOUT_S and seen["start_new_session"] is True

    def never_ends(argv, **kwargs):
        raise proposer.subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(proposer.subprocess, "run", never_ends)
    with pytest.raises(TechnicalFailure) as caught:
        proposer.bounded_lint(tmp_path / "draft.odcs.yaml")
    assert caught.value.cls == "linter"

    def missing(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(proposer.subprocess, "run", missing)
    with pytest.raises(TechnicalFailure):
        proposer.bounded_lint(tmp_path / "draft.odcs.yaml")
