"""The scorer on synthetic ledgers: every rule of the key, by itself."""

from __future__ import annotations

import json

import pytest

from e4 import config, oracle, score, summary
from e4.journal import Journal, unit_id, unit_path

FM = config._load(config.FIXTURES_A_PATH)["context_keys"]["flights"]["measures"]
FD = config._load(config.FIXTURES_A_PATH)["context_keys"]["flights"]["dimensions"]


def conversation(ledger, arm, fixture_id, repeat, *, status="answered", answer=None, text=None, tools=None, attempt=1, prompt=1000, cls=None):
    """Write one synthetic Part A journal."""
    uid = unit_id("A", arm, fixture_id, repeat)
    j = Journal(unit_path(ledger, uid, attempt))
    j.append("unit_start", unit=uid, attempt=attempt, part="A", arm=arm, fixture=fixture_id)
    for i, (name, args, content, is_error) in enumerate(tools or []):
        j.append("intent", call=f"{uid}/c{i}", n=i + 1)
        j.append("result", call=f"{uid}/c{i}", n=i + 1, usage={"prompt_tokens": prompt, "completion_tokens": 50}, cost=0.001, provider="P", message={})
        j.append("tool", n=i + 1, j=0, name=name, arguments=json.dumps(args), content=content, is_error=is_error, host_error=None)
    if status == "technical_failure":
        j.append("unit_end", status=status, cls=cls or "retries_exhausted")
        return j
    final = text if text is not None else ("Done.\n" + json.dumps(answer) if answer is not None else "")
    j.append("unit_end", status=status, final_text=final)
    return j


def good_tools(fx):
    out = []
    for step in fx["plan"]:
        content = json.dumps({"columns": ["n"], "rows": [[1]], "row_count": 1}) if step["tool"] == "query" else json.dumps({"found": True, "key": list(step["args"].values())})
        out.append((step["tool"], step["args"], content, False))
    return out


def good_answer(fx):
    keys = sorted({v for s in fx["plan"] for k, v in s["args"].items() if k in ("schema_key", "content_key")})
    return {"value": fx["expected"]["value"], "unit": (fx.get("unit_accept") or [""])[0], "basis": fx.get("basis") or "measured", "keys": keys}


@pytest.mark.parametrize("fx", config.fixtures_a(), ids=lambda f: f["id"])
def test_a_right_conversation_is_right_for_every_fixture(tmp_path, fx):
    j = conversation(tmp_path, "sonnet-5.5", fx["id"], 1, answer=good_answer(fx), tools=good_tools(fx))
    row = score.score_a_unit(j, fx)
    assert row["right"] and row["kind"] == "result", row["checks"]


def test_each_check_fails_alone(tmp_path):
    fx = config.fixture("A", "a03-avg-arrival-delay")
    base = good_answer(fx)

    def checks(repeat, **changes):
        answer = {**base, **changes.pop("answer", {})}
        j = conversation(tmp_path, "sonnet-5.5", fx["id"], repeat, answer=answer, tools=changes.pop("tools", good_tools(fx)), **changes)
        return score.score_a_unit(j, fx)

    assert checks(1)["right"]
    assert checks(2, answer={"value": 8.17})["checks"] == {"answered": True, "format": True, "value": False, "unit": True, "basis": True, "keys": True, "tool": True}
    assert checks(3, answer={"value": 8.155})["right"]  # inside the tolerance
    assert checks(4, answer={"value": "8.15"})["right"]  # a number written as text still counts
    assert checks(5, answer={"unit": "hours"})["checks"]["unit"] is False
    assert checks(6, answer={"basis": "declared"})["checks"]["basis"] is False
    assert checks(7, answer={"keys": []})["checks"]["keys"] is False
    assert checks(8, answer={"keys": [FM, "e" * 64]})["checks"]["keys"] is False  # an invented key
    assert checks(9, answer={"keys": [FM, "flights"]})["right"]  # a label that is not a key is ignored
    no_query = [t for t in good_tools(fx) if t[0] != "query"]
    assert checks(10, tools=no_query)["checks"]["tool"] is False
    refused = [t if t[0] != "query" else ("query", t[1], json.dumps({"refused": True, "reason": "x"}), False) for t in good_tools(fx)]
    assert checks(11, tools=refused)["checks"]["tool"] is False
    binder = [t if t[0] != "query" else ("query", t[1], 'Error executing tool query: Binder Error: Referenced column "fare" not found', True) for t in good_tools(fx)]
    row = checks(12, tools=binder)
    assert row["checks"]["tool"] is False and row["binder_errors"] == 1


def test_statuses_that_are_results_and_the_one_that_is_not(tmp_path):
    fx = config.fixture("A", "a01-jfk-cancelled")
    for n, status in enumerate(("step_cap", "token_cap", "context_exceeded"), 1):
        row = score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], n, status=status), fx)
        assert row["kind"] == "result" and row["right"] is False
    row = score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 9, status="technical_failure"), fx)
    assert row["kind"] == "technical" and "right" not in row


@pytest.mark.parametrize(
    "text,value,strict",
    [
        ('Answer.\n{"value": 5, "unit": "", "basis": "measured", "keys": []}', 5, True),
        ('{"value": null, "unit": "", "basis": "none", "keys": []}\n', None, True),
        ('```json\n{"value": 5, "keys": []}\n```', 5, False),
        ('The answer is {"value": 5} as computed.', 5, False),
        ('First {"value": 1}\nthen\n{"value": 2, "keys": []}', 2, True),
        ('{"value": {"nested": 1}, "keys": []}', {"nested": 1}, True),
        ("no json here", "MISSING", False),
        ('{"result": 5}', "MISSING", False),
        ("", "MISSING", False),
    ],
)
def test_the_answer_line_is_read_the_same_way_every_time(text, value, strict):
    answer, is_strict = score.parse_answer(text)
    if value == "MISSING":
        assert answer is None and is_strict is False
    else:
        assert answer["value"] == value and is_strict is strict


def test_values_match_by_the_keys_rule():
    m = oracle.matches
    assert m({"type": "int", "value": 1213}, 1213) and m({"type": "int", "value": 1213}, "1,213") and m({"type": "int", "value": 1213}, 1213.0)
    assert not m({"type": "int", "value": 1213}, 1214) and not m({"type": "int", "value": 1213}, None) and not m({"type": "int", "value": 1213}, True)
    assert m({"type": "float", "value": 4.6, "tolerance": 0.05}, 4.58) and m({"type": "float", "value": 4.6, "tolerance": 0.05}, "4.6%")
    assert not m({"type": "float", "value": 4.6, "tolerance": 0.05}, 4.7)
    assert m({"type": "string", "value": "ev"}, " EV ") and m({"type": "string", "value": "ev"}, "`ev`") and not m({"type": "string", "value": "ev"}, "9e")
    assert not m({"type": "string", "value": "ev"}, 5)
    assert m({"type": "null", "value": None}, None) and not m({"type": "null", "value": None}, "null") and not m({"type": "null", "value": None}, 0)


def fill(ledger, arm, right_by_fixture, *, technical=0):
    """Ten repeats a fixture: `right` right answers, `technical` technical failures, the rest wrong."""
    for fx in config.fixtures_a():
        right = right_by_fixture(fx["id"]) if callable(right_by_fixture) else right_by_fixture
        for repeat in range(1, config.REPEATS_A + 1):
            if repeat <= technical:
                conversation(ledger, arm, fx["id"], repeat, status="technical_failure")
            elif repeat <= technical + right:
                conversation(ledger, arm, fx["id"], repeat, answer=good_answer(fx), tools=good_tools(fx))
            else:
                conversation(ledger, arm, fx["id"], repeat, answer={**good_answer(fx), "value": "wrong"}, tools=good_tools(fx))


def test_four_in_five_and_what_measured_means(tmp_path):
    fill(tmp_path, "sonnet-5.5", 8)  # 8 of 10 right: passes
    fill(tmp_path, "qwen3.8-27b-fp8", 7)  # 7 of 10: does not
    fill(tmp_path, "haiku-5.5", 7, technical=2)  # 8 results, 7 right: 7/8 is four in five, and 8 results is enough
    fill(tmp_path, "deepseek-v4.1-flash-fp8", 7, technical=3)  # 7 results: under four in five of the plan, not measured
    arms = score.score(tmp_path)["part_a"]["arms"]
    assert arms["sonnet-5.5"]["fixtures_passed"] == 14 and arms["sonnet-5.5"]["complete"]
    assert arms["qwen3.8-27b-fp8"]["fixtures_passed"] == 0 and arms["qwen3.8-27b-fp8"]["within_one_fixture"] is False
    assert arms["haiku-5.5"]["fixtures_passed"] == 14 and arms["haiku-5.5"]["within_one_fixture"] is True
    assert arms["deepseek-v4.1-flash-fp8"]["fixtures_measured"] == 0 and arms["deepseek-v4.1-flash-fp8"]["within_one_fixture"] is None
    assert arms["qwen3.8-27b-fp4"]["ran"] is False


def test_within_one_fixtures_worth_is_the_baselines_count_minus_one(tmp_path):
    fill(tmp_path, "sonnet-5.5", lambda fid: 10 if fid != "a13-cancelled-share" else 0)  # the baseline passes 13
    fill(tmp_path, "qwen3.8-27b-fp8", lambda fid: 10 if fid not in ("a13-cancelled-share", "a05-weather-join") else 0)  # 12: within
    fill(tmp_path, "qwen3.8-27b-fp4", lambda fid: 10 if fid not in ("a13-cancelled-share", "a05-weather-join", "a01-jfk-cancelled") else 0)  # 11: not
    part = score.score(tmp_path)["part_a"]
    assert part["arms"]["sonnet-5.5"]["fixtures_passed"] == 13
    assert part["arms"]["qwen3.8-27b-fp8"]["within_one_fixture"] is True
    assert part["arms"]["qwen3.8-27b-fp4"]["within_one_fixture"] is False
    assert part["reading"]["row"] == 1


@pytest.mark.parametrize(
    "right,row",
    [
        ({"qwen3.8-27b-fp8": 10, "qwen3.8-flash-next-open": 10, "deepseek-v4.1-flash-fp8": 10}, 1),
        ({"qwen3.8-27b-fp8": 0, "qwen3.8-flash-next-open": 10, "deepseek-v4.1-flash-fp8": 10}, 2),
        ({"qwen3.8-27b-fp8": 0, "qwen3.8-flash-next-open": 0, "deepseek-v4.1-flash-fp8": 10}, 3),
        ({"qwen3.8-27b-fp8": 0, "qwen3.8-flash-next-open": 0, "deepseek-v4.1-flash-fp8": 0}, 4),
        ({"qwen3.8-27b-fp8": 0, "deepseek-v4.1-flash-fp8": 10}, None),  # Flash-Next's open weights not measured
        ({"qwen3.8-27b-fp8": 0, "deepseek-v4.1-flash-fp8": 0}, None),
        ({"qwen3.8-27b-fp8": 0, "qwen3.8-flash-next-open": 0}, None),  # DeepSeek not measured
        ({"qwen3.8-flash-next-open": 10}, None),  # the 27B not measured
        ({"qwen3.8-27b-fp8": 0, "qwen3.8-flash-hosted": 10, "qwen3.8-flash-next-open": 0, "deepseek-v4.1-flash-fp8": 0}, 4),  # the hosted Flash never decides
    ],
)
def test_the_reading_against_the_tiers(tmp_path, right, row):
    fill(tmp_path, "sonnet-5.5", 10)
    for arm, count in right.items():
        fill(tmp_path, arm, count)
    reading = score.score(tmp_path)["part_a"]["reading"]
    assert reading["row"] == row, reading["text"]


def test_the_largest_prompt_is_read_from_the_open_arms(tmp_path):
    fill(tmp_path, "sonnet-5.5", 10)
    fx = config.fixtures_a()[0]
    conversation(tmp_path, "qwen3.8-27b-fp8", fx["id"], 1, answer=good_answer(fx), tools=good_tools(fx), prompt=31000)
    reading = score.score(tmp_path)["part_a"]["reading"]
    assert reading["largest_prompt_tokens_in_a_call"] == 31000 and reading["row5_holds"] is True
    conversation(tmp_path, "qwen3.8-27b-fp8", fx["id"], 2, answer=good_answer(fx), tools=good_tools(fx), prompt=40000)
    assert score.score(tmp_path)["part_a"]["reading"]["row5_holds"] is False


def test_a_second_attempt_replaces_a_technical_first(tmp_path):
    fx = config.fixtures_a()[0]
    conversation(tmp_path, "sonnet-5.5", fx["id"], 1, status="technical_failure", attempt=1)
    conversation(tmp_path, "sonnet-5.5", fx["id"], 1, answer=good_answer(fx), tools=good_tools(fx), attempt=2)
    rows, _ = score.unit_rows(tmp_path)
    assert len(rows) == 1 and rows[0]["attempt"] == 2 and rows[0]["right"]


# ---------------------------------------------------------------- Part B


def proposer_run(ledger, arm, fixture_id, repeat, *, first_pass=True, in_cap=True, disposition="draft_written", status="completed"):
    uid = unit_id("B", arm, fixture_id, repeat)
    j = Journal(unit_path(ledger, uid, 1))
    j.append("unit_start", unit=uid, attempt=1, part="B", arm=arm, fixture=fixture_id)
    if status != "completed":
        j.append("unit_end", status=status, cls="retries_exhausted")
        return j
    j.append("unit_end", status="completed", disposition=disposition, attempts=1,
             first_attempt={"stop_reason": "end_turn" if in_cap else "max_tokens", "schema_pass": first_pass, "lint_pass": first_pass, "groundedness_pass": first_pass})  # fmt: skip
    return j


def write_draft(journal, fixture, *, exact: bool):
    """A draft equal to the fixture's oracle (full agreement) or an empty one (none)."""
    import yaml

    evidence = journal.path.parent / (journal.path.name[: -len(".jsonl")] + ".evidence")
    evidence.mkdir(parents=True, exist_ok=True)
    truth = yaml.safe_load((config.REPO / fixture["oracle"]).read_text(encoding="utf-8"))
    draft = truth if exact else {**truth, "schema": [{**truth["schema"][0], "properties": []}]}
    (evidence / "draft.odcs.yaml").write_text(yaml.safe_dump(draft), encoding="utf-8")


def fill_b(ledger, arm, *, exact=True, first_pass=5, in_cap=5, failed_closed=0, technical=0):
    for fx in config.fixtures_b():
        for repeat in range(1, config.REPEATS_B + 1):
            if repeat <= technical:
                proposer_run(ledger, arm, fx["id"], repeat, status="technical_failure")
                continue
            closed = repeat <= technical + failed_closed
            j = proposer_run(ledger, arm, fx["id"], repeat, first_pass=repeat <= first_pass, in_cap=repeat <= in_cap,
                             disposition="failed_closed" if closed else "draft_written")  # fmt: skip
            if fx.get("oracle") and not closed:
                write_draft(j, fx, exact=exact)


def test_a_draft_equal_to_the_oracle_clears_every_bar(tmp_path):
    fill_b(tmp_path, "qwen3.8-27b-fp8")
    arm = score.score(tmp_path)["part_b"]["arms"]["qwen3.8-27b-fp8"]
    assert {k: v["clears"] for k, v in arm["proposers"].items()} == {"mapping": True, "amend": True, "describe": True, "cleanup": True}
    cell = arm["fixtures"]["mapping-propose-flights"]
    assert cell["normalized_median"] == 1.0 and cell["bar"] == pytest.approx(0.992424 - 1 / 132, abs=1e-6) and cell["at_or_above_bar"]


def test_each_bars_conditions_fail_alone(tmp_path):
    fill_b(tmp_path / "a", "qwen3.8-27b-fp8", exact=False)  # no agreement at all
    p = score.score(tmp_path / "a")["part_b"]["arms"]["qwen3.8-27b-fp8"]["proposers"]
    assert p["mapping"]["clears"] is False and p["amend"]["clears"] is False and p["describe"]["clears"] is False
    # the comparable cleanup fixtures have bars above zero, so no agreement fails them
    assert p["cleanup"]["clears"] is False
    fill_b(tmp_path / "b", "qwen3.8-27b-fp8", first_pass=3)  # 3 of 5 first attempts pass
    p = score.score(tmp_path / "b")["part_b"]["arms"]["qwen3.8-27b-fp8"]["proposers"]
    assert p["mapping"]["clears"] is False and p["amend"]["clears"] is False and p["describe"]["clears"] is True and p["cleanup"]["clears"] is True
    fill_b(tmp_path / "c", "qwen3.8-27b-fp8", in_cap=3)  # 3 of 5 first attempts end inside the cap
    p = score.score(tmp_path / "c")["part_b"]["arms"]["qwen3.8-27b-fp8"]["proposers"]
    assert p["describe"]["clears"] is False and p["mapping"]["clears"] is True
    fill_b(tmp_path / "d", "qwen3.8-27b-fp8", failed_closed=1)  # one run failed closed
    p = score.score(tmp_path / "d")["part_b"]["arms"]["qwen3.8-27b-fp8"]["proposers"]
    assert p["mapping"]["clears"] is False
    fill_b(tmp_path / "e", "qwen3.8-27b-fp8", technical=2)  # 3 results of 5: not measured
    p = score.score(tmp_path / "e")["part_b"]["arms"]["qwen3.8-27b-fp8"]["proposers"]
    assert all(v["clears"] is None for v in p.values())


def test_the_baseline_block_is_what_e3s_ledger_says():
    by = {f["id"]: f["baseline"] for f in config.fixtures_b()}
    assert by["mapping-propose-flights"]["normalized_median"] == pytest.approx(131 / 132, abs=1e-6)
    assert by["describe-silver-flights"]["first_attempt_lint_pass"] == 2 and by["describe-silver-flights"]["runs"] == 10
    assert by["amend-silver-invoice-lines-f28"]["agree_median"] == 50 and by["amend-silver-invoice-lines-f28"]["cells"] == 50
    assert [by[k]["normalized_median"] for k in score.ZERO_FIXTURES] == [0.0, 0.0, 0.0]
    assert "cells" not in by["silver-cleanup-online-retail"]


def test_the_summary_is_a_pure_function_of_the_ledger(tmp_path):
    fill(tmp_path, "sonnet-5.5", 9)
    fill(tmp_path, "qwen3.8-27b-fp8", 8, technical=1)
    fill_b(tmp_path, "qwen3.8-27b-fp8", first_pass=4)
    first = [p.read_bytes() for p in summary.write(tmp_path)]
    second = [p.read_bytes() for p in summary.write(tmp_path)]
    assert first == second
    text = first[1].decode("utf-8")
    assert "Row 1 holds" in text and "| Claude Sonnet 5.5 | 14 of 14 |" in text and "\u2014" not in text
    assert "not run" in text  # an arm with no journal says so


def test_the_hosted_flash_never_decides_the_context_row(tmp_path):
    fill(tmp_path, "sonnet-5.5", 10)
    fx = config.fixtures_a()[0]
    conversation(tmp_path, "qwen3.8-27b-fp8", fx["id"], 1, answer=good_answer(fx), tools=good_tools(fx), prompt=20000)
    conversation(tmp_path, "qwen3.8-flash-hosted", fx["id"], 1, answer=good_answer(fx), tools=good_tools(fx), prompt=90000)
    reading = score.score(tmp_path)["part_a"]["reading"]
    assert reading["largest_prompt_tokens_in_a_call"] == 20000 and reading["row5_holds"] is True


def test_a_table_that_does_not_exist_is_counted_with_a_column_that_does_not(tmp_path):
    fx = config.fixture("A", "a01-jfk-cancelled")
    tools = good_tools(fx) + [("query", {"sql": "select 1 from gold.fares"}, "Error executing tool query: Catalog Error: Table with name fares does not exist!", True)]
    row = score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 1, answer=good_answer(fx), tools=tools), fx)
    assert row["binder_errors"] == 1 and row["right"], "reported, never a condition"


def test_an_abstention_has_to_rest_on_having_looked(tmp_path):
    fx = config.fixture("A", "a11-abstain-missing-field")
    answer = {"value": None, "unit": "", "basis": "none", "keys": []}
    looked = [("get_schema", {"schema_key": FM}, json.dumps({"found": True}), False)]
    listed_only = [("list_fact_categories", {}, json.dumps({"categories": []}), False)]
    assert score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 1, answer=answer, tools=looked), fx)["right"]
    assert score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 2, answer=answer, tools=listed_only), fx)["right"]
    row = score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 3, answer=answer, tools=[]), fx)
    assert row["checks"]["tool"] is False and row["checks"]["value"] is True and not row["right"], "no tool was read at all"
    unnamed = {"value": None, "unit": "", "basis": None, "keys": []}
    assert score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 4, answer=unnamed, tools=looked), fx)["right"], "a null value with no basis named"
    refused = [("query", {"sql": "select 1 from x"}, json.dumps({"refused": True}), False)]
    assert not score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 5, answer=answer, tools=refused), fx)["right"]


@pytest.mark.parametrize("status", ["output_cap", "refused", "step_cap", "token_cap", "context_exceeded"])
def test_every_way_a_conversation_ends_without_an_answer_is_a_result_and_not_right(tmp_path, status):
    fx = config.fixture("A", "a01-jfk-cancelled")
    row = score.score_a_unit(conversation(tmp_path, "sonnet-5.5", fx["id"], 1, status=status, tools=good_tools(fx)), fx)
    assert row["kind"] == "result" and row["right"] is False and row["checks"]["answered"] is False


def test_a_proposer_run_that_ends_on_the_context_bound_counts_as_failed_closed_and_zero(tmp_path):
    fx = config.fixture("B", "mapping-propose-flights")
    j = proposer_run(tmp_path, "qwen3.8-27b-fp8", fx["id"], 1, status="context_exceeded")
    row = score.score_b_unit(j, fx)
    assert row["kind"] == "result" and row["disposition"] == "failed_closed" and row["normalized"] == 0.0 and row["agree"] == 0
    plain = config.fixture("B", "silver-cleanup-online-retail")
    row = score.score_b_unit(proposer_run(tmp_path, "qwen3.8-27b-fp8", plain["id"], 1, status="context_exceeded"), plain)
    assert row["disposition"] == "failed_closed" and row["normalized"] is None  # no oracle, nothing to agree with
