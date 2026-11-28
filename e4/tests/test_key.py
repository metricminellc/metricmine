"""The key and the code say the same thing.

docs/experiments/e4/KEY.md states every rule in words and e4/config.py,
e4/arms.json, and the fixture files hold the values the instruments read.
Each assertion here builds the key's own sentence from the code's value,
so a change to either one alone fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from e4 import config, preflight, schedule, score, selftest

KEY = config.KEY_PATH.read_text(encoding="utf-8")
FLAT = " ".join(KEY.split())


def says(sentence: str) -> bool:
    return " ".join(sentence.split()) in FLAT


def test_the_pins_of_the_run():
    for value in (config.BRANCH, config.BASE_COMMIT, config.SERVED_SHA256, str(config.SERVED_BYTES), config.INSTRUCTIONS_SHA256, config.TOOLS_SHA256):
        assert value in KEY, value
    assert says(f"the {config.SERVED_RELEASE} release asset `demo.duckdb`")
    assert says(f"`{config.SERVER_NAME}` {config.SERVER_VERSION}, five tools, instructions of {config.INSTRUCTIONS_CHARS} characters")
    assert says(f"`{config.PRODUCTION_BASE_URL}/chat/completions`")
    assert len(config.TOOL_NAMES) == 5


def test_the_answer_format_is_the_keys_own_block():
    block = KEY.split("```text\n", 1)[1].split("\n```", 1)[0]
    assert config.USER_SUFFIX == "\n\n" + block


def test_the_plan_and_the_caps():
    assert says(f"Part A: {config.REPEATS_A} a fixture and arm. Part B: {config.REPEATS_B}.")
    arms_a, arms_b = len(config.arms_for("A")), len(config.arms_for("B"))
    fixtures_a, fixtures_b = len(config.fixtures_a()), len(config.fixtures_b())
    assert says(f"{arms_a} x {fixtures_a} x {config.REPEATS_A} = {schedule.planned('A')} conversations and {arms_b} x {fixtures_b} x {config.REPEATS_B} = {schedule.planned('B')} proposer runs")
    assert len(schedule.units()) == schedule.planned("A") + schedule.planned("B") == 1260
    assert says(f"seed `{config.SEED}`")
    assert says(f"{config.A_MAX_TOKENS} output tokens a call. At most {config.A_STEP_CAP} model calls a conversation. At most {config.A_TOKEN_CAP} tokens a conversation")
    assert says(f"{int(config.A_CALL_DEADLINE_S)} seconds a call. {int(config.TOOL_TIMEOUT_S)} seconds a tool call.")
    assert says(f"{int(config.B_CALL_DEADLINE_S)} seconds a call, {int(config.B_IDLE_S)} seconds between stream events")
    assert says(f'Part A sends `reasoning: {{"effort": "{config.A_REASONING_EFFORT}"}}` to every arm')


def test_part_b_runs_at_heads_own_settings():
    from metricmine.agents import harness

    cfg = harness.load_agents_config(config.REPO)
    assert (cfg["effort"], cfg["max_tokens"], cfg["max_retries"]) == ("high", 16384, 2)
    assert says("effort high, 16384 tokens, two retries") and config.A_MAX_TOKENS == cfg["max_tokens"]


def test_the_failure_rules():
    waits = [int(w) for w in config.BACKOFF_S]
    assert says(f"{config.MAX_TRIES} tries a call, waits of {waits[0]}, {waits[1]}, and {waits[2]} seconds, a Retry-After honored up to {int(config.RETRY_AFTER_MAX_S)} seconds")
    assert config.MAX_ATTEMPTS == 2 and says("A unit that ended in a technical failure runs once more")
    assert config.OFFLINE_MAX_S == 6 * 3600 and says("After six hours with no network the batch stops with one line.")
    rests = [int(r // 60) for r in config.BREAKER_COOL_S]
    assert config.BREAKER_FAILURES == 5 and config.BREAKER_MAX_OPENS == 3
    assert says(f"Five technical failures in a row rest that arm and part for {rests[0]} minutes, then {rests[1]}, then {rests[2]}: at most three rests in a batch")


def test_the_spend_rules():
    assert says(f"The cap in code is {int(config.SPEND_CAP_USD)} US dollars.")
    assert says(f"Every {config.KEY_CHECK_EVERY_CALLS} calls it reads the key's own usage")
    assert says(f"at most {int(config.KEY_LIMIT_MAX_USD)} dollars, and the preflight refuses a key with no limit or a larger one")


def test_the_verdict_fractions():
    assert (config.PASS_NUM, config.PASS_DEN) == (4, 5)
    need = score._need(config.REPEATS_A)
    assert says(f"at least four in five of its planned repeats produced a result ({need} of {config.REPEATS_A})")
    assert says(f"stays under {config.CONTEXT_ROOM_TOKENS} tokens")
    assert says("at least four of a fixture's five planned runs produced a result") and score._need(config.REPEATS_B) == 4


def test_the_arms_table_is_the_arms_file():
    rows = [line for line in KEY.splitlines() if line.startswith("| `") and line.count("|") == 7 and "/" in line]
    assert len(rows) == len(config.arms()) == 7
    for row, arm in zip(rows, config.arms()):
        cells = [c.strip() for c in row.strip("|").split("|")]
        assert cells[0] == f"`{arm['id']}`" and cells[1] == f"`{arm['model']}`"
        assert arm["snapshot"] == f"{arm['model'].removesuffix('-1017')}-{cells[2]}"
        first = ", ".join(f"`{tag}`" for tag in arm["prefer"])
        if arm["select"] == "named":
            assert cells[3] == f"named: {first}"
        elif arm["select"] == "precision":
            (precision,) = arm["quantizations"]
            assert cells[3] == f"any `<host>/{precision}`; first {first}"
        else:
            assert arm["select"] == "third_party" and arm["exclude_hosts"] == ["alibaba"]
            assert cells[3] == f"any host but Alibaba that publishes a precision; first {first}"
        assert cells[4] == ", ".join(arm["parts"]) and cells[5] == ("yes" if arm["required"] else "no")
    assert config.baseline_arm()["id"] == "sonnet-5.5"
    assert [a["id"] for a in config.arms() if a["required"]] == ["sonnet-5.5", "qwen3.8-27b-fp8"]


def test_the_pin_rule_numbers():
    assert says(f"It probes at most {config.PROBE_MAX} for an arm and part. The first {config.PINS_PER_PART} that pass are the part's pins")
    assert says(f"list a context of at least {config.MIN_CONTEXT_TOKENS} tokens and an output cap of at least {config.A_MAX_TOKENS} tokens")
    assert says("Part A: `" + "`, `".join(preflight.PARAMS["A"]) + "`.") and says("Part B: `" + "`, `".join(preflight.PARAMS["B"]) + "`;")


def test_every_part_a_fixture_is_in_the_key_with_its_value():
    rows = {line.split("|")[1].strip().strip("`"): line for line in KEY.splitlines() if line.startswith("| `a")}
    assert list(rows) == [f["id"] for f in config.fixtures_a()] and len(rows) == 14
    for fx in config.fixtures_a():
        expected = fx["expected"]
        shown = rows[fx["id"]].split("|")[3].strip()
        if expected["type"] == "null":
            assert shown == "null"
        elif fx["id"] == "a12-lookup-record":
            assert shown == "the record's key"
        elif expected["type"] in ("int", "float"):
            assert shown.split()[0] == str(expected["value"]), (fx["id"], shown)
        else:
            assert shown == f"`{expected['value']}`", (fx["id"], shown)
    tolerances = sorted({f["expected"]["tolerance"] for f in config.fixtures_a() if f["expected"]["type"] == "float"})
    assert tolerances == [0.01, 0.05] and says("within the fixture's tolerance (0.01, or 0.05 for the share)")


def test_part_b_baselines_are_the_keys_numbers():
    data = {f["id"]: f for f in config.fixtures_b()}
    assert len(data) == 14
    source = __import__("json").loads(config.FIXTURES_B_PATH.read_text(encoding="utf-8"))["baseline_source"]
    assert source["commit"] in KEY and source["sha256"] in KEY and f"`{source['branch']}`" in KEY

    def of(fixture_id: str) -> str:
        base = data[fixture_id]["baseline"]
        return f"{int(base['agree_median'])} of {base['cells']}"

    assert says(f"`mapping-propose-flights` (baseline {of('mapping-propose-flights')})")
    assert says(f"`mapping-propose-airport-weather` ({of('mapping-propose-airport-weather')})")
    assert says(f"`describe-silver-flights` (baseline {of('describe-silver-flights')})")
    assert says(f"`describe-silver-airport-weather` ({of('describe-silver-airport-weather')})")
    assert says(f"agreement on every cell at the median ({of('amend-silver-invoice-lines-f28')})")
    for fixture_id in score.CLEANUP_COMPARABLE:
        value = data[fixture_id]["baseline"]["normalized_median"]
        assert f"`{fixture_id}`" in KEY and f"{value:g}" in KEY
    for fixture_id in score.ZERO_FIXTURES:
        assert data[fixture_id]["baseline"]["normalized_median"] == 0.0
    lint = data["describe-silver-flights"]["baseline"]
    assert says(f"passed lint {lint['first_attempt_lint_pass']} times in {lint['runs']}")
    committed = config.REPO / data["amend-silver-invoice-lines-f28"]["committed"]
    assert config.sha256_file(committed) in KEY


def test_the_self_test_counts_every_test(request):
    names = {Path(str(item.fspath)).name for item in request.session.items}
    if names != {p.name for p in (config.E4 / "tests").glob("test_*.py")}:
        pytest.skip("a partial run; the count is held when the whole of e4/tests runs")
    assert request.session.testscollected == selftest.EXPECTED_PASSED
