"""The preflight against the stand-in: the pin rule, green, degraded, and each stop."""

from __future__ import annotations

import json

import pytest

from e4 import batch, config, host, preflight, schedule
from e4.journal import BatchLock, Journal
from e4.stub.server import endpoint
from e4.tests.conftest import needs_served_file

QWEN = "qwen/qwen3.8-27b"
FLASH = "qwen/qwen3.8-flash"


def run_preflight() -> tuple[int, list[str]]:
    lines: list[str] = []
    return preflight.run(lines.append), lines


def record_of(stub) -> dict:
    return json.loads((stub.ledger / "preflight.json").read_text())


def tags(arm_id: str, part: str, listing: list[dict]) -> list[str]:
    return [e["tag"] for e in preflight.candidates(config.arm(arm_id), part, listing)]


# ------------------------------------------------------------ the rule, with no server


def test_a_precision_arm_takes_only_host_slash_precision_endpoints():
    arm = config.arm("qwen3.8-27b-fp8")
    why = lambda e, part="A": preflight.ineligible(arm, part, e)  # noqa: E731
    assert why(endpoint("anyhost/fp8")) is None
    assert why(endpoint("anyhost/fp8/flex")) == "not a fp8 endpoint"  # a tier of an endpoint is not the endpoint
    assert why(endpoint("anyhost/bf16")) == "not a fp8 endpoint"
    assert why(endpoint("anyhost/fp8", quantization="fp4")) == "not a fp8 endpoint"  # the listing's own field decides
    assert why(endpoint("anyhost", quantization="fp8")) == "not a fp8 endpoint"
    assert why(endpoint("anyhost/fp8", supported_parameters=["tools", "max_tokens"])) == "does not list reasoning"
    assert why(endpoint("anyhost/fp8", price_out=3.01)) == "priced above the arm's cap"
    assert why(endpoint("anyhost/fp8", price_in=0.5, price_out=3.0)) is None  # at the cap is inside it
    assert why(endpoint("anyhost/fp8", pricing={})) == "no listed price"
    assert why(endpoint("anyhost/fp8", context_length=32768)) == "context below the minimum"
    assert why(endpoint("anyhost/fp8", max_completion_tokens=8192)) == "output cap below a call's"
    assert why(endpoint("anyhost/fp8", context_length=None, max_completion_tokens=None)) is None
    no_schema = endpoint("anyhost/fp8", supported_parameters=["tools", "max_tokens", "reasoning", "response_format"])
    assert why(no_schema, "A") is None and why(no_schema, "B") == "does not list structured_outputs"


def test_the_probe_order_is_healthy_then_preferred_then_uptime_then_tag():
    listing = [
        endpoint("zeta/fp8", uptime_last_30m=99.5),
        endpoint("alpha/fp8", uptime_last_30m=97.0),
        endpoint("beta/fp8", uptime_last_30m=99.5),
        endpoint("coreweave/fp8", uptime_last_30m=90.0),
        endpoint("parasail/fp8", status=-2),  # preferred, and listed as degraded: after every healthy endpoint
        endpoint("gamma/fp8", uptime_last_30m=None),
        endpoint("darkbloom/fp4"),
    ]
    assert tags("qwen3.8-27b-fp8", "A", listing) == ["coreweave/fp8", "beta/fp8", "zeta/fp8", "alpha/fp8", "gamma/fp8", "parasail/fp8"]
    assert tags("qwen3.8-27b-fp4", "A", listing) == ["darkbloom/fp4"]
    assert tags("qwen3.8-27b-fp8", "A", list(reversed(listing))) == tags("qwen3.8-27b-fp8", "A", listing)  # the listing's order never matters


def test_a_named_arm_takes_only_its_names_and_a_third_party_arm_never_the_models_own_host():
    listing = [endpoint("alibaba"), endpoint("alibaba/us-east-1"), endpoint("featherless/fp8"), endpoint("other/fp4"), endpoint("quiet")]
    assert tags("qwen3.8-flash-hosted", "A", listing) == ["alibaba", "alibaba/us-east-1"]
    assert tags("qwen3.8-flash-next-open", "A", listing) == ["featherless/fp8", "other/fp4"]  # a published precision, and not Alibaba
    assert tags("qwen3.8-flash-next-open", "A", listing[:2]) == []
    assert tags("sonnet-5.5", "A", [endpoint("anthropic"), endpoint("google-vertex/global"), endpoint("amazon-bedrock")]) == ["anthropic"]


def test_select_keeps_the_first_two_that_pass_and_stops_at_the_probe_bound():
    arm = config.arm("qwen3.8-27b-fp8")
    listing = [endpoint(f"h{i}/fp8", uptime_last_30m=100 - i) for i in range(8)]
    seen: list[str] = []

    def probe_factory(passing: set[str]):
        def probe(pinned: dict, n: int):
            (tag,) = pinned["order"]
            seen.append(tag)
            return (None, None) if tag in passing else ("the exchange failed", None)

        return probe

    state = preflight.select(arm, "A", listing, [], probe_factory({"h1/fp8", "h3/fp8", "h4/fp8"}), lambda line: None)
    assert state["pins"] == ["h1/fp8", "h3/fp8"] and seen == ["h0/fp8", "h1/fp8", "h2/fp8", "h3/fp8"] and state["ready"]
    seen.clear()
    state = preflight.select(arm, "A", listing, [], probe_factory({"h7/fp8"}), lambda line: None)
    assert not state["ready"] and state["pins"] == [] and len(seen) == config.PROBE_MAX
    assert state["reason"] == "no endpoint passed its probe; last: h4/fp8: the exchange failed"
    seen.clear()
    state = preflight.select(arm, "B", listing, ["h3/fp8", "h9/fp8"], probe_factory({"h3/fp8", "h0/fp8"}), lambda line: None)
    assert seen == ["h3/fp8", "h0/fp8"] and state["pins"] == ["h3/fp8", "h0/fp8"]  # Part A's pins are tried first for Part B
    state = preflight.select(arm, "A", [endpoint("x/bf16")], [], probe_factory(set()), lambda line: None)
    assert state["reason"] == "none of the 1 listed endpoints fits the arm's rule" and state["tried"] == []


def test_a_unit_picked_up_again_keeps_the_routing_its_first_row_recorded(tmp_path):
    journal = Journal(tmp_path / "r01.a1.jsonl")
    arm = config.pinned(config.arm("qwen3.8-27b-fp8"), ["new/fp8"])
    assert host.recorded_routing(journal, arm)["order"] == ["new/fp8"]
    journal.append("unit_start", provider={"order": ["old/fp8", "older/fp8"]})
    assert host.recorded_routing(journal, arm)["order"] == ["old/fp8", "older/fp8"]


# ------------------------------------------------------------ against the stand-in


@needs_served_file
def test_green_when_every_arm_answers(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals})
    code, lines = run_preflight()
    assert code == 0 and lines[-1].startswith("PREFLIGHT-GREEN 7 of 7 arms ready, 1260 units to run; preflight spend $"), lines[-3:]
    assert any(ln.startswith("PREFLIGHT ok oracles 14 of 14") for ln in lines)
    record = record_of(stub)
    part = record["arms"]["qwen3.8-27b-fp8"]["parts"]
    assert record["verdict"] == "GREEN" and part["A"]["pins"] == ["parasail/fp8", "coreweave/fp8"] == part["B"]["pins"]
    assert [t["ok"] for t in part["A"]["tried"]] == [True, True] and part["A"]["reason"] is None
    assert part["B"]["tried"][0]["note"] == "the probe's answer was JSON but not valid under the schema"
    assert record["arms"]["sonnet-5.5"]["parts"]["A"]["pins"] == ["anthropic"]
    assert record["arms"]["qwen3.8-flash-hosted"]["parts"]["B"]["pins"] == ["alibaba"]
    assert record["arms"]["qwen3.8-flash-next-open"]["parts"]["A"]["pins"] == ["featherless/fp8"]
    assert record["spend_usd"] > 0 and len(schedule.units({(a, p) for a, i in record["arms"].items() for p, s in i["parts"].items() if s["ready"]})) == 1260
    assert "stand-in-key-for-tests" not in "\n".join(lines) and "stand-in-key-for-tests" not in json.dumps(record)
    assert all(e["order"] and len(e["order"]) == 1 for e in stub.served), "every probe names exactly one endpoint"
    # the preflight's own spend counts toward the batch's bound, and the batch routes by the record
    b = batch.Batch(lambda line: None, require_preflight=True)
    assert b.prepare() is None and b.spend.spent == pytest.approx(record["spend_usd"], abs=1e-6)
    assert b.pins[("qwen3.8-27b-fp8", "B")] == ["parasail/fp8", "coreweave/fp8"] and len(b.pins) == 11
    assert not (stub.ledger / ".lock").exists()


@needs_served_file
def test_the_batch_routes_to_the_pins_and_to_nothing_else(stand_in, recorded_proposals):
    listing = [endpoint("parasail/fp8"), endpoint("coreweave/fp8", status=-2), endpoint("zeta/fp8", uptime_last_30m=99), endpoint("alpha/fp8", uptime_last_30m=98), endpoint("darkbloom/fp4")]
    plan = {"arms": ["sonnet-5.5", "qwen3.8-27b-fp8"], "fixtures": ["a01-jfk-cancelled", "silver-cleanup-nyc-airlines"], "repeats_a": 1, "repeats_b": 1}
    stub = stand_in({"proposals": recorded_proposals, "endpoints": {QWEN: listing}, "personas": {f"{QWEN}@parasail/fp8": "gone"}}, plan=plan)
    code, lines = run_preflight()
    assert code == 0, lines[-1]
    part = record_of(stub)["arms"]["qwen3.8-27b-fp8"]["parts"]
    assert part["A"]["pins"] == ["zeta/fp8", "alpha/fp8"] and part["B"]["pins"] == ["zeta/fp8", "alpha/fp8"]
    assert part["A"]["tried"][0]["tag"] == "parasail/fp8" and "did not answer as listed" in part["A"]["tried"][0]["reason"]
    assert [t["tag"] for t in part["B"]["tried"]] == ["zeta/fp8", "alpha/fp8"]  # Part B starts from Part A's pins
    before = len(stub.served)
    out: list[str] = []
    assert batch.main(out.append, require_preflight=True) == 0 and out[-1].startswith("E4-BATCH-COMPLETE 3 results, 0 technical failures, 0 not run")
    routed = {tuple(e["order"]) for e in stub.served[before:] if e["model"] == QWEN}
    assert routed == {("zeta/fp8", "alpha/fp8")}
    start = Journal(stub.ledger / "units" / "A" / "qwen3.8-27b-fp8" / "a01-jfk-cancelled" / "r01.a1.jsonl").first("unit_start")
    assert start["provider"] == {"order": ["zeta/fp8", "alpha/fp8"], "allow_fallbacks": False, "require_parameters": True, "quantizations": ["fp8"]}


@needs_served_file
def test_a_providers_own_payment_refusal_fails_that_probe_and_never_stops_the_preflight(stand_in, recorded_proposals):
    """The first live preflight met this in the open Flash-Next arm's probe: a refusal whose limit
    source is not OpenRouter's. The stand-in serves it as a 402 on that arm's one endpoint. That
    is the endpoint's failure. The arm is optional, so the preflight goes on and ends green
    without it."""
    stub = stand_in({"proposals": recorded_proposals, "always": {f"{FLASH}@featherless/fp8": "402_upstream"}})
    code, lines = run_preflight()
    assert code == 0 and lines[-1].startswith("PREFLIGHT-GREEN-DEGRADED 6 of 7 arms fully ready, 1120 units to run; not running: qwen3.8-flash-next-open part A"), lines[-3:]
    assert not [ln for ln in lines if ln.startswith("PREFLIGHT-STOP")]
    failed = [ln for ln in lines if ln.startswith("PREFLIGHT probe qwen3.8-flash-next-open part A featherless/fp8: ")]
    assert len(failed) == 1 and "the exchange failed" in failed[0] and "402" in failed[0] and "upstream_provider_shared_pool" in failed[0], failed
    assert any(ln.startswith("PREFLIGHT NOT READY arm qwen3.8-flash-next-open part A: no endpoint passed its probe; last: featherless/fp8: ") for ln in lines)
    assert any(ln.startswith("PREFLIGHT ok arm deepseek-v4.1-flash-fp8 part B pins: ") for ln in lines), "the arms after it are still probed"
    record = record_of(stub)
    assert record["verdict"] == "GREEN-DEGRADED" and record["arms"]["qwen3.8-flash-next-open"]["parts"]["A"]["ready"] is False


@needs_served_file
def test_a_providers_payment_refusal_on_a_required_arm_moves_to_the_next_endpoint(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "always": {f"{QWEN}@parasail/fp8": "402_provider_bare"}})
    code, lines = run_preflight()
    assert code == 0 and lines[-1].startswith("PREFLIGHT-GREEN 7 of 7 arms ready"), lines[-3:]
    pins = record_of(stub)["arms"]["qwen3.8-27b-fp8"]["parts"]["A"]["pins"]
    assert pins and pins[0] == "coreweave/fp8" and "parasail/fp8" not in pins, pins


@needs_served_file
def test_a_models_own_stop_in_the_part_b_probe_fails_that_probe_and_nothing_else(stand_in, recorded_proposals):
    """A provider can report a refusal as an error. In the Part B probe that is a failed probe
    for that endpoint, with its reason, and the preflight goes on."""
    stub = stand_in({"proposals": recorded_proposals, "always": {"deepseek/deepseek-v4.1-flash-1017#B": "403_refusal"}})
    code, lines = run_preflight()
    assert code == 0 and lines[-1].startswith("PREFLIGHT-GREEN-DEGRADED 6 of 7 arms fully ready"), lines[-3:]
    assert record_of(stub)["arms"]["deepseek-v4.1-flash-fp8"]["parts"]["B"]["ready"] is False
    assert "deepseek-v4.1-flash-fp8 part B" in lines[-1] and not [ln for ln in lines if ln.startswith("PREFLIGHT-STOP")]
    assert any(ln.startswith("PREFLIGHT probe deepseek-v4.1-flash-fp8 part B ") and ln.endswith("the model stopped itself (refused)") for ln in lines), [ln for ln in lines if "deepseek" in ln]


@needs_served_file
def test_degraded_when_an_optional_arm_has_no_endpoint_or_no_answer(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals, "hide_arms": ["qwen3.8-flash-next-open"], "personas": {"deepseek/deepseek-v4.1-flash-1017": "gone", f"{FLASH}@alibaba": "data_policy"}})
    code, lines = run_preflight()
    assert code == 0 and lines[-1].startswith("PREFLIGHT-GREEN-DEGRADED 4 of 7 arms fully ready, 700 units to run; not running: "), lines[-1]
    for gone in ("qwen3.8-flash-hosted part A", "qwen3.8-flash-hosted part B", "qwen3.8-flash-next-open part A", "deepseek-v4.1-flash-fp8 part A", "deepseek-v4.1-flash-fp8 part B"):
        assert gone in lines[-1]
    assert "PREFLIGHT NOT READY arm qwen3.8-flash-next-open part A: none of the 1 listed endpoints fits the arm's rule" in lines
    assert any(ln.startswith("PREFLIGHT NOT READY arm qwen3.8-flash-hosted part A: no endpoint passed its probe; last: alibaba: blocked by the account's privacy settings (https://openrouter.ai/settings/privacy)") for ln in lines)
    record = record_of(stub)
    ready = {(a, p) for a, i in record["arms"].items() for p, s in i["parts"].items() if s["ready"]}
    assert record["verdict"] == "GREEN-DEGRADED" and ("qwen3.8-27b-fp4", "B") in ready and ("qwen3.8-flash-hosted", "A") not in ready
    assert all(u["arm"] in ("sonnet-5.5", "haiku-5.5", "qwen3.8-27b-fp8", "qwen3.8-27b-fp4") for u in schedule.units(ready))


@needs_served_file
def test_without_the_pinned_linter_part_b_stays_out_and_part_a_runs(stand_in, recorded_proposals, monkeypatch):
    stub = stand_in({"proposals": recorded_proposals})
    monkeypatch.setattr(preflight, "_version", lambda cmd: None)
    code, lines = run_preflight()
    assert code == 0 and lines[-1].startswith("PREFLIGHT-GREEN-DEGRADED 3 of 7 arms fully ready, 980 units to run"), lines[-1]
    assert any("datacontract is not on PATH, not the pinned 1.0.12; Part B needs it" in ln for ln in lines)
    assert all(not e["stream"] for e in stub.served), "no Part B probe was sent"


@needs_served_file
@pytest.mark.parametrize(
    "scenario,needle",
    [
        ({"personas": {"anthropic/claude-sonnet-5.5": "gone"}}, "PREFLIGHT-STOP required-arm: sonnet-5.5 is not ready: no endpoint passed its probe; last: anthropic: the endpoint did not answer as listed"),
        ({"personas": {QWEN: "loop"}}, "PREFLIGHT-STOP required-arm: qwen3.8-27b-fp8 is not ready: no endpoint passed its probe; last: coreweave/fp8: no final answer came back"),
        ({"always": {"anthropic/claude-sonnet-5.5": "drop_tools"}}, "PREFLIGHT-STOP required-arm: sonnet-5.5 is not ready: no endpoint passed its probe; last: anthropic: the model did not call the tool"),
        ({"personas": {QWEN: "data_policy"}}, "PREFLIGHT-STOP required-arm: qwen3.8-27b-fp8 is not ready: no endpoint passed its probe; last: coreweave/fp8: blocked by the account's privacy settings (https://openrouter.ai/settings/privacy)"),
        ({"endpoints": {QWEN: [endpoint("deepinfra/bf16"), endpoint("darkbloom/fp4")]}}, "PREFLIGHT-STOP required-arm: qwen3.8-27b-fp8 is not ready: none of the 2 listed endpoints fits the arm's rule"),
        ({"always": {"anthropic/claude-sonnet-5.5": "402_upstream"}}, "PREFLIGHT-STOP required-arm: sonnet-5.5 is not ready: no endpoint passed its probe; last: anthropic: the exchange failed (retries_exhausted: 2 tries failed; last: retryable (402, provider_limit, upstream_provider_shared_pool) Provider returned error)"),
        ({"key_limit": None}, "PREFLIGHT-STOP key-limit: the key has no credit limit"),
        ({"key_limit": 250.0}, "PREFLIGHT-STOP key-limit: the key's credit limit is 250.00"),
        ({"auth": "refuse"}, "PREFLIGHT-STOP key: OpenRouter refused the key"),
    ],
)
def test_each_stop_is_one_precise_line(stand_in, recorded_proposals, scenario, needle):
    stub = stand_in({"proposals": recorded_proposals, **scenario})
    code, lines = run_preflight()
    assert code == 2 and lines[-1].startswith(needle), lines[-1]
    assert sum(1 for ln in lines if ln.startswith("PREFLIGHT-STOP")) == 1
    assert record_of(stub)["verdict"] == "STOP" and not (stub.ledger / ".lock").exists()


@needs_served_file
def test_a_stop_after_a_green_run_takes_the_green_record_away(stand_in, recorded_proposals):
    stub = stand_in({"proposals": recorded_proposals})
    assert run_preflight()[0] == 0
    first = record_of(stub)
    stub.scenario["key_limit"] = None
    code, lines = run_preflight()
    assert code == 2 and record_of(stub)["verdict"] == "STOP"
    assert record_of(stub)["key_usage_before"] == first["key_usage_before"] == 0.0  # the spend baseline outlives a stop
    out: list[str] = []
    assert batch.main(out.append, require_preflight=True) == batch.EXIT_PRECONDITION and "no green preflight" in out[-1]
    stub.scenario["key_limit"] = 100.0
    assert run_preflight()[0] == 0 and record_of(stub)["key_usage_before"] == 0.0


def test_a_running_batch_keeps_the_preflight_out_and_its_record_untouched(stand_in):
    stub = stand_in()
    stub.ledger.mkdir(parents=True)
    (stub.ledger / "preflight.json").write_text('{"verdict": "GREEN"}')
    held = BatchLock(stub.ledger)
    held.acquire()
    try:
        code, lines = run_preflight()
    finally:
        held.release()
    assert code == 2 and lines == ["PREFLIGHT-STOP batch-running: a batch is running on this ledger; run the preflight after it has ended"]
    assert record_of(stub) == {"verdict": "GREEN"} and stub.requests == 0


def test_no_key_no_network_call(stand_in, monkeypatch):
    stub = stand_in()
    monkeypatch.delenv(config.KEY_ENV)
    code, lines = run_preflight()
    assert code == 2 and lines == [f"PREFLIGHT-STOP key: {config.KEY_ENV} is not set in this shell"] and stub.requests == 0
    assert record_of(stub)["verdict"] == "STOP"


def test_a_missing_or_wrong_asset_stops_before_any_spend(stand_in, monkeypatch, tmp_path):
    stub = stand_in()
    monkeypatch.setattr(config, "SERVED_PATH", tmp_path / "missing.duckdb")
    code, lines = run_preflight()
    assert code == 2 and lines[-1].startswith("PREFLIGHT-STOP asset:") and "uv run mm demo-fetch" in lines[-1]
    wrong = tmp_path / "wrong.duckdb"
    wrong.write_bytes(b"not the pinned file")
    monkeypatch.setattr(config, "SERVED_PATH", wrong)
    code, lines = run_preflight()
    assert code == 2 and "not the pinned" in lines[-1] and stub.served == []


def test_an_instrument_fault_is_one_stop_line_too(stand_in, monkeypatch, capsys):
    stub = stand_in()

    def broken(*_args, **_kwargs):
        raise RuntimeError("an unforeseen fault")

    monkeypatch.setattr(preflight, "_run", broken)
    code, lines = run_preflight()
    assert code == 2 and lines == ["PREFLIGHT-STOP instrument: RuntimeError: an unforeseen fault"]
    assert "Traceback" in capsys.readouterr().err and record_of(stub)["verdict"] == "STOP"


def test_a_named_arm_is_pinned_by_its_name_once(tmp_path):
    arm = config.arm("qwen3.8-flash-hosted")
    listing = [endpoint("alibaba/us-east-1"), endpoint("alibaba"), endpoint("featherless/fp8")]
    seen: list[list[str]] = []

    def probe(pinned: dict, n: int):
        seen.append(pinned["order"])
        return None, None

    state = preflight.select(arm, "A", listing, [], probe, lambda line: None)
    assert state["pins"] == ["alibaba"] and seen == [["alibaba"]], "the name reaches the host's regional variants; it is probed once"
    assert [c["tag"] for c in state["candidates"]] == ["alibaba", "alibaba/us-east-1"]
    assert preflight.select(arm, "A", [endpoint("alibaba/us-east-1")], [], probe, lambda line: None)["pins"] == ["alibaba"]


def test_every_endpoint_the_rule_leaves_out_is_recorded_with_its_reason():
    arm = config.arm("qwen3.8-27b-fp8")
    listing = [endpoint("good/fp8"), endpoint("big/bf16"), endpoint("dear/fp8", price_out=9.0), endpoint("mute/fp8", supported_parameters=None)]
    state = preflight.select(arm, "A", listing, [], lambda pinned, n: (None, None), lambda line: None)
    assert state["pins"] == ["good/fp8"]
    assert state["left_out"] == [
        {"tag": "big/bf16", "why": "not a fp8 endpoint"},
        {"tag": "dear/fp8", "why": "priced above the arm's cap"},
        {"tag": "mute/fp8", "why": "does not list tools, max_tokens, reasoning"},
    ]


def test_an_interrupted_preflight_leaves_the_record_on_file_alone(stand_in, monkeypatch):
    stub = stand_in()
    stub.ledger.mkdir(parents=True)
    (stub.ledger / "preflight.json").write_text('{"verdict": "GREEN"}')

    def interrupted(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(preflight, "_run", interrupted)
    code, lines = run_preflight()
    assert code == 130 and lines == ["PREFLIGHT-STOP interrupted: the preflight was interrupted; the record on file is unchanged"]
    assert record_of(stub) == {"verdict": "GREEN"} and BatchLock(stub.ledger).holder() is None
