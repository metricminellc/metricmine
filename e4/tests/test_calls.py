"""One call: the journal, the replay, the bounded tries, and the stops."""

from __future__ import annotations

import pytest

from e4 import config
from e4.calls import ArmGone, Caller, ContextExceeded, Halt, ModelStopped, Spend, TechnicalFailure, ledger_spend
from e4.journal import Journal

BODY = {
    "model": "qwen/qwen3.8-27b",
    "messages": [{"role": "user", "content": "hello"}],
    "tools": [{"type": "function", "function": {"name": "list_fact_categories", "description": "d", "parameters": {"type": "object", "properties": {}}}}],
    "provider": {"order": ["parasail/fp8"]},
}


def make(stub, spend: Spend | None = None, notes: list | None = None):
    journal = Journal(stub.ledger / "units" / "A" / "arm" / "fx" / "r01.a1.jsonl")
    notes = notes if notes is not None else []
    caller = Caller(journal, "A/arm/fx/r01", 1, config.arm("qwen3.8-27b-fp8"), "k", spend or Spend(), stream=False, deadline_s=600, notify=notes.append)
    return journal, caller


def events(journal):
    return [r["e"] for r in journal.rows]


def test_a_call_writes_intent_then_result(stand_in):
    stub = stand_in()
    spend = Spend()
    journal, caller = make(stub, spend)
    row = caller.call(1, BODY, 1000)
    assert events(journal) == ["intent", "result"]
    assert row["call"] == "A/arm/fx/r01#a1/c01/t1" and row["cost"] > 0 and row["cost_estimated"] is False
    assert spend.spent == pytest.approx(row["cost"])
    assert journal.rows[0]["request_sha256"] == row["request_sha256"]


def test_a_recorded_call_is_replayed_and_never_sent_again(stand_in):
    stub = stand_in()
    journal, caller = make(stub)
    first = caller.call(1, BODY, 1000)
    again_journal = Journal(journal.path)
    again = Caller(again_journal, "A/arm/fx/r01", 1, config.arm("qwen3.8-27b-fp8"), "k", Spend(), stream=False, deadline_s=600)
    second = again.call(1, BODY, 1000)
    assert second == first and len(stub.served) == 1 and events(again_journal) == ["intent", "result"]
    with pytest.raises(TechnicalFailure) as caught:
        again.call(1, {**BODY, "messages": [{"role": "user", "content": "other"}]}, 1000)
    assert caught.value.cls == "replay_mismatch" and len(stub.served) == 1


def test_retryable_failures_are_retried_within_the_bound(stand_in):
    stub = stand_in({"script": {"*#1": "429", "*#2": "503", "*#3": "error_200"}})
    journal, caller = make(stub)
    row = caller.call(1, BODY, 1000)
    assert events(journal) == ["intent", "error", "intent", "error", "intent", "error", "intent", "result"]
    assert row["call"].endswith("/t4") and len(stub.served) == 4


def test_the_tries_run_out_as_a_technical_failure(stand_in):
    stub = stand_in({"script": {f"*#{n}": "500" for n in range(1, 9)}})
    journal, caller = make(stub)
    with pytest.raises(TechnicalFailure) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.cls == "retries_exhausted" and len(stub.served) == config.MAX_TRIES
    assert events(journal).count("error") == config.MAX_TRIES and "result" not in events(journal)
    # a second look at the same call spends nothing more
    with pytest.raises(TechnicalFailure):
        Caller(Journal(journal.path), "A/arm/fx/r01", 1, config.arm("qwen3.8-27b-fp8"), "k", Spend(), stream=False, deadline_s=600).call(1, BODY, 1000)
    assert len(stub.served) == config.MAX_TRIES


@pytest.mark.parametrize("fault,kind", [("401", "auth"), ("402_key", "credit"), ("402_credits", "credit")])
def test_a_refused_key_or_spent_credit_halts(stand_in, fault, kind):
    stub = stand_in({"script": {"*#1": fault}})
    journal, caller = make(stub)
    with pytest.raises(Halt) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.kind == kind and events(journal) == ["intent", "error"]


@pytest.mark.parametrize("fault", ["402_upstream", "402_provider_bare", "401_provider"])
def test_a_providers_own_payment_refusal_is_that_endpoints_failure_and_never_a_halt(stand_in, fault):
    """The first live preflight met a refusal whose limit source is not OpenRouter's. The stand-in
    serves it as a 402. The account's credit is not what was refused, so it is retried like any
    provider failure, and when it persists the call fails as a technical failure. Only the
    account's own limits halt. A provider's own 401 is read the same way: it says nothing about
    this key."""
    stub = stand_in({"script": {"*#1": fault}})
    journal, caller = make(stub)
    caller.call(1, BODY, 1000)
    assert events(journal) == ["intent", "error", "intent", "result"]


@pytest.mark.parametrize("fault", ["402_upstream", "402_provider_bare", "401_provider"])
def test_a_providers_payment_refusal_that_persists_fails_the_call_and_still_never_halts(stand_in, fault):
    stub = stand_in({"always": {config.arm("qwen3.8-27b-fp8")["model"]: fault}})
    journal, caller = make(stub)
    with pytest.raises(TechnicalFailure):
        caller.call(1, BODY, 1000)
    assert events(journal).count("error") == config.MAX_TRIES == len(stub.served)


def test_an_in_flight_budget_refusal_is_retried(stand_in):
    stub = stand_in({"script": {"*#1": "402_inflight"}})
    journal, caller = make(stub)
    caller.call(1, BODY, 1000)
    assert events(journal) == ["intent", "error", "intent", "result"]


def test_pins_that_are_gone_on_every_try_take_the_arm_out(stand_in):
    stub = stand_in({"personas": {"*": "gone"}})
    journal, caller = make(stub)
    with pytest.raises(ArmGone) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.reason == "unavailable" and events(journal).count("error") == config.MAX_TRIES == len(stub.served)


def test_one_gone_answer_among_other_failures_is_a_technical_failure_and_the_arm_stays(stand_in):
    stub = stand_in({"script": {"*#1": "404_gone", "*#2": "500", "*#3": "500", "*#4": "500"}})
    journal, caller = make(stub)
    with pytest.raises(TechnicalFailure) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.cls == "retries_exhausted" and len(stub.served) == config.MAX_TRIES


def test_a_call_that_runs_out_its_time_twice_ends_the_unit(stand_in, monkeypatch):
    stub = stand_in({"always": {"qwen/qwen3.8-27b": "timeout"}, "timeout_sleep": 3.0})
    monkeypatch.setenv("E4_TEST_DEADLINE_S", "0.5")
    journal, caller = make(stub)
    with pytest.raises(TechnicalFailure) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.cls == "timeouts" and len(stub.served) == config.MAX_TIMEOUTS == 2
    assert all(r["allowance"] > 0 for r in journal.events("error"))


def test_the_models_own_stop_is_read_from_its_row_and_never_asked_again(stand_in):
    stub = stand_in({"script": {"*#1": "400_max_tokens"}})
    journal, caller = make(stub)
    with pytest.raises(ModelStopped):
        caller.call(1, BODY, 1000)
    again = Caller(Journal(journal.path), "A/arm/fx/r01", 1, config.arm("qwen3.8-27b-fp8"), "k", Spend(), stream=False, deadline_s=600)
    with pytest.raises(ModelStopped) as caught:
        again.call(1, BODY, 1000)
    assert caught.value.reason == "output_cap" and len(stub.served) == 1, "the second run sent nothing"
    stub2 = stand_in({"script": {"*#1": "400_context"}})
    journal2 = Journal(stub2.ledger / "units" / "A" / "arm" / "fx" / "r02.a1.jsonl")
    for _ in range(2):
        with pytest.raises(ContextExceeded):
            Caller(Journal(journal2.path), "A/arm/fx/r02", 1, config.arm("qwen3.8-27b-fp8"), "k", Spend(), stream=False, deadline_s=600).call(1, BODY, 1000)
    assert len(stub2.served) == 1


def test_a_shape_the_client_trips_on_is_a_failed_try_with_a_row(stand_in, monkeypatch):
    stub = stand_in()
    journal, caller = make(stub)
    from e4 import orclient

    real = orclient.chat
    tripped: list[int] = []

    def trips_once(*args, **kwargs):
        if not tripped:
            tripped.append(1)
            raise AttributeError("a shape no rule names")
        return real(*args, **kwargs)

    monkeypatch.setattr(orclient, "chat", trips_once)
    row = caller.call(1, BODY, 1000)
    error = journal.events("error")[0]
    assert row["e"] == "result" and error["detail"] == "client_fault" and error["allowance"] > 0
    assert events(journal) == ["intent", "error", "intent", "result"]


def test_a_data_policy_block_takes_the_arm_out_at_once(stand_in):
    stub = stand_in({"personas": {"*": "data_policy"}})
    journal, caller = make(stub)
    with pytest.raises(ArmGone) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.reason == "data_policy" and events(journal).count("error") == 1


def test_context_and_invalid_requests_are_not_retried(stand_in):
    stub = stand_in({"script": {"*#1": "400_context", "*#2": "400_invalid"}})
    journal, caller = make(stub)
    with pytest.raises(ContextExceeded):
        caller.call(1, BODY, 1000)
    with pytest.raises(TechnicalFailure) as caught:
        caller.call(2, BODY, 1000)
    assert caught.value.cls == "invalid_request" and len(stub.served) == 2


def test_a_dead_network_waits_and_is_not_counted(stand_in):
    stub = stand_in(scale="0.0005")
    notes: list[str] = []
    journal, caller = make(stub, notes=notes)
    stub.go_down(0.6)
    row = caller.call(1, BODY, 1000)
    errors = journal.events("error")
    assert errors and all(e["counted"] is False for e in errors) and row["e"] == "result"
    assert any(n.startswith("E4-WAIT offline") for n in notes) and any(n.startswith("E4-ONLINE") for n in notes)


def test_a_timeout_holds_the_ceiling_against_the_spend(stand_in, monkeypatch):
    stub = stand_in({"script": {"*#1": "timeout"}, "timeout_sleep": 3.0})
    monkeypatch.setenv("E4_TEST_DEADLINE_S", "1.0")
    spend = Spend()
    journal, caller = make(stub, spend)
    caller.call(1, BODY, 1000)
    error = journal.events("error")[0]
    assert error["class"] == "timeout" and error["allowance"] > 0 and error["counted"] is True
    assert spend.allowance == pytest.approx(error["allowance"])
    spent, held = ledger_spend([journal])
    assert spent == pytest.approx(spend.spent) and held == pytest.approx(spend.allowance)


def test_the_spend_bound_stops_before_the_request_leaves(stand_in):
    stub = stand_in()
    spend = Spend(cap=0.000001)
    journal, caller = make(stub, spend)
    with pytest.raises(Halt) as caught:
        caller.call(1, BODY, 16384)
    assert caught.value.kind == "spend" and events(journal) == [] and stub.served == []
    spend2 = Spend(cap=10.0)
    spend2.key_delta = 9.9999
    with pytest.raises(Halt):
        Caller(journal, "A/arm/fx/r01", 1, config.arm("qwen3.8-27b-fp8"), "k", spend2, stream=False, deadline_s=600).call(1, BODY, 16384)


def test_a_missing_cost_is_estimated_at_the_arms_prices(stand_in):
    stub = stand_in({"script": {"*#1": "no_cost", "*#2": "no_usage"}})
    journal, caller = make(stub)
    first = caller.call(1, BODY, 1000)
    second = caller.call(2, BODY, 1000)
    arm = config.arm("qwen3.8-27b-fp8")
    usage = first["usage"]
    assert first["cost_estimated"] and first["cost"] == pytest.approx(config.max_call_cost(arm, usage["prompt_tokens"], usage["completion_tokens"]))
    assert second["cost_estimated"] and second["cost"] > 0 and second["usage"] is None


@pytest.mark.parametrize("fault,reason", [("400_max_tokens", "output_cap"), ("403_refusal", "refused"), ("403_content", "refused")])
def test_the_models_own_stop_reported_as_an_error_is_a_result_and_is_not_retried(stand_in, fault, reason):
    stub = stand_in({"script": {"*#1": fault}})
    journal, caller = make(stub)
    with pytest.raises(ModelStopped) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.reason == reason and len(stub.served) == 1 and events(journal) == ["intent", "error"]


def test_a_token_budget_refusal_halts_as_spent_credit_does(stand_in):
    stub = stand_in({"script": {"*#1": "400_token_limit"}})
    _journal, caller = make(stub)
    with pytest.raises(Halt) as caught:
        caller.call(1, BODY, 1000)
    assert caught.value.kind == "credit" and len(stub.served) == 1


def test_no_wait_follows_the_last_try(stand_in):
    stub = stand_in({"always": {"qwen/qwen3.8-27b": "500"}})
    waits: list[float] = []
    journal = Journal(stub.ledger / "units" / "A" / "arm" / "fx" / "r01.a1.jsonl")
    caller = Caller(journal, "A/arm/fx/r01", 1, config.arm("qwen3.8-27b-fp8"), "k", Spend(), stream=False, deadline_s=600, sleep=waits.append)
    with pytest.raises(TechnicalFailure):
        caller.call(1, BODY, 1000)
    assert len(stub.served) == config.MAX_TRIES and len(waits) == config.MAX_TRIES - 1
    assert waits == [config.scaled(w) for w in config.BACKOFF_S]
