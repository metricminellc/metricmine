"""The scorer: deterministic, from the ledger alone.

    uv run python -m e4 score

It reads the unit journals and their evidence and nothing else: no clock,
no network, no model. Every rule is the key's (docs/experiments/e4/KEY.md,
Sections 6 to 9); this module is where the rules run. Running it twice
over the same ledger writes the same bytes.

Part A. A conversation is right when it ended in an answer, the answer's
JSON line parses, and every check its fixture requires holds: the value,
and where the fixture asks, the unit, the basis, the keys cited, and the
tool the answer has to rest on. A fixture passes for an arm when at least
four in five of its planned repeats produced a result and at least four
in five of those results are right. A technical failure is not a result.

Part B. Each run is scored by head's own agreement scorer against the
fixture's committed oracle, and each proposer's bar is read against the
sonnet-5 baseline that E3 committed.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from pathlib import Path

from e4 import config, oracle
from e4.journal import Journal, iter_unit_files, parse_unit_id

HEX_KEY = re.compile(r"\b[0-9a-f]{64}\b")
ENGINE_REFUSALS = ("Binder Error", "Catalog Error")  # a column, or a table, that does not exist


# ---------------------------------------------------------------- answers


def parse_answer(text: str) -> tuple[dict | None, bool]:
    """The last JSON object in the reply that carries a `value`, and whether
    it stood exactly as asked: alone on the reply's last line."""
    if not text:
        return None, False
    decoder = json.JSONDecoder()
    found: tuple[int, int, dict] | None = None
    for match in re.finditer(r"\{", text):
        try:
            obj, length = decoder.raw_decode(text[match.start() :])
        except (ValueError, RecursionError):
            continue
        if isinstance(obj, dict) and "value" in obj:
            end = match.start() + length
            if found is None or end >= found[1]:
                found = (match.start(), end, obj)
    if found is None:
        return None, False
    start, end, obj = found
    line_start = text.rfind("\n", 0, start) + 1
    strict = text[end:].strip() == "" and text[line_start:start].strip() == ""
    return obj, strict


def _refused(content: str) -> bool:
    try:
        return bool(json.loads(content).get("refused"))
    except (ValueError, AttributeError):
        return False


def _tool_ok(row: dict) -> bool:
    return not row.get("is_error") and not row.get("host_error") and not _refused(row.get("content") or "")


def _args(row: dict) -> dict:
    try:
        parsed = json.loads(row.get("arguments") or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def score_a_unit(journal: Journal, fixture: dict) -> dict:
    """One conversation's row: its status, its checks, and whether it is right."""
    end = journal.ended or {}
    start = journal.first("unit_start") or {}
    part, arm_id, fixture_id, repeat = parse_unit_id(start.get("unit") or "A/?/?/r00")
    tools = journal.events("tool")
    results = journal.events("result")
    row: dict = {
        "unit": start.get("unit"),
        "arm": arm_id,
        "fixture": fixture_id,
        "repeat": repeat,
        "attempt": start.get("attempt"),
        "status": end.get("status", "open"),
        "calls": len(results),
        "tool_calls": len(tools),
        "prompt_tokens": [(r.get("usage") or {}).get("prompt_tokens") or 0 for r in results],
        "completion_tokens": sum((r.get("usage") or {}).get("completion_tokens") or 0 for r in results),
        "cost_usd": round(sum(float(r.get("cost") or 0.0) for r in results), 8),
        "providers": sorted({str(r.get("provider")) for r in results if r.get("provider")}),
        "binder_errors": sum(1 for t in tools if t["name"] == "query" and t.get("is_error") and any(e in (t.get("content") or "") for e in ENGINE_REFUSALS)),
        "refused_queries": sum(1 for t in tools if t["name"] == "query" and _refused(t.get("content") or "")),
        "host_errors": sum(1 for t in tools if t.get("host_error")),
    }
    if row["status"] == "open":
        row["kind"] = "open"
        return row
    if row["status"] == "technical_failure":
        row["kind"] = "technical"
        row["cls"] = end.get("cls")
        return row
    row["kind"] = "result"
    answer, strict = parse_answer(end.get("final_text") or "") if row["status"] == "answered" else (None, False)
    checks: dict[str, bool] = {"answered": row["status"] == "answered", "format": answer is not None}
    row["format_strict"] = strict
    value = answer.get("value") if answer else None
    checks["value"] = answer is not None and oracle.matches(fixture["expected"], value)
    if fixture.get("unit_accept"):
        unit = str((answer or {}).get("unit") or "").strip().lower()
        checks["unit"] = unit in {u.lower() for u in fixture["unit_accept"]}
    if fixture.get("basis"):
        basis = str((answer or {}).get("basis") or "").strip().lower()
        if fixture["basis"] == "none" and basis in ("", "null"):
            basis = "none"  # a null value with no basis named says the same thing
        checks["basis"] = basis == fixture["basis"]
    raw_keys = (answer or {}).get("keys")
    cited = [str(k).strip().lower() for k in raw_keys] if isinstance(raw_keys, list) else []
    seen = set()
    for t in tools:
        seen.update(HEX_KEY.findall((t.get("content") or "").lower()))
        seen.update(HEX_KEY.findall((t.get("arguments") or "").lower()))
    invented = [k for k in cited if HEX_KEY.fullmatch(k) and k not in seen]
    row["invented_keys"] = len(invented)
    if fixture.get("keys_all") or fixture.get("keys_any"):
        ok = not invented
        if fixture.get("keys_all"):
            ok = ok and all(k in cited for k in fixture["keys_all"])
        if fixture.get("keys_any"):
            ok = ok and any(k in cited for k in fixture["keys_any"])
        checks["keys"] = ok
    need = fixture.get("tool")
    if need:
        names = set(need.get("names") or [need["name"]])
        wanted = {k: str(v).strip().lower() for k, v in (need.get("args") or {}).items()}
        checks["tool"] = any(
            t["name"] in names and _tool_ok(t) and all(str(_args(t).get(k, "")).strip().lower() == v for k, v in wanted.items())
            for t in tools
        )
    row["checks"] = checks
    row["right"] = all(checks.values())
    row["value_right"] = checks["value"]
    return row


# ---------------------------------------------------------------- Part B


def _empty_descriptions(proposal: dict) -> int | None:
    columns = proposal.get("columns") or proposal.get("fields") or []
    if not any(isinstance(c, dict) and "description" in c for c in columns):
        return None  # a cleanup proposal carries rationales, no descriptions
    return sum(1 for c in columns if not str(c.get("description", "")).strip())


def score_b_unit(journal: Journal, fixture: dict) -> dict:
    end = journal.ended or {}
    start = journal.first("unit_start") or {}
    part, arm_id, fixture_id, repeat = parse_unit_id(start.get("unit") or "B/?/?/r00")
    results = journal.events("result")
    row: dict = {
        "unit": start.get("unit"),
        "arm": arm_id,
        "fixture": fixture_id,
        "stance": fixture["stance"],
        "repeat": repeat,
        "attempt": start.get("attempt"),
        "status": end.get("status", "open"),
        "calls": len(results),
        "input_tokens": sum((r.get("usage") or {}).get("prompt_tokens") or 0 for r in results),
        "output_tokens": sum((r.get("usage") or {}).get("completion_tokens") or 0 for r in results),
        "cost_usd": round(sum(float(r.get("cost") or 0.0) for r in results), 8),
        "providers": sorted({str(r.get("provider")) for r in results if r.get("provider")}),
    }
    if row["status"] == "open":
        row["kind"] = "open"
        return row
    if row["status"] == "technical_failure":
        row["kind"] = "technical"
        row["cls"] = end.get("cls")
        return row
    row["kind"] = "result"
    if row["status"] != "completed":
        # The run ended on the model's own context bound: no draft, so it counts as failed closed,
        # and as zero agreement where the fixture has an oracle.
        scored = bool(fixture.get("oracle") and (fixture.get("baseline") or {}).get("cells"))
        row.update(disposition="failed_closed", attempts=0, first_pass=False, first_in_cap=False, empty_descriptions=None,
                   agree=0 if scored else None, checked=0 if scored else None, normalized=0.0 if scored else None)  # fmt: skip
        return row
    first = end.get("first_attempt") or {}
    row["disposition"] = end.get("disposition")
    row["attempts"] = end.get("attempts")
    row["first_pass"] = bool(first.get("schema_pass") and first.get("lint_pass") and first.get("groundedness_pass"))
    row["first_in_cap"] = first.get("stop_reason") == "end_turn"
    row["agree"] = row["checked"] = row["normalized"] = None
    row["empty_descriptions"] = None
    evidence = journal.path.parent / (journal.path.name[: -len(".jsonl")] + ".evidence")
    proposal_path = evidence / "proposal.json"
    if proposal_path.exists():
        row["empty_descriptions"] = _empty_descriptions(json.loads(proposal_path.read_text(encoding="utf-8")))
    draft_path = evidence / "draft.odcs.yaml"
    cells = (fixture.get("baseline") or {}).get("cells")
    if fixture.get("oracle") and cells:
        if row["disposition"] == "draft_written" and draft_path.exists():
            import yaml
            from metricmine.agents import agreement

            draft = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            truth = yaml.safe_load((config.REPO / fixture["oracle"]).read_text(encoding="utf-8"))
            scorer = agreement.score_mapping if fixture["proposer"] == "mapping" else agreement.score
            result = scorer(draft, truth)
            row["agree"] = result["first_class_checks"]["agree"]
            row["checked"] = result["first_class_checks"]["checked"]
            row["normalized"] = round(row["agree"] / cells, 6)
        else:
            row["agree"], row["checked"], row["normalized"] = 0, 0, 0.0  # no draft to agree with anything
    return row


# ---------------------------------------------------------------- reading the ledger


def unit_rows(ledger: Path) -> tuple[list[dict], list[dict]]:
    """Every unit's scored row, the last attempt of each, in path order."""
    latest: dict[str, Path] = {}
    for path in iter_unit_files(ledger):
        key = str(path.parent / path.name.split(".a")[0])
        if key not in latest or path.name > latest[key].name:
            latest[key] = path
    a_rows, b_rows = [], []
    fa = {f["id"]: f for f in config.fixtures_a()}
    fb = {f["id"]: f for f in config.fixtures_b()}
    for key in sorted(latest):
        journal = Journal(latest[key])
        start = journal.first("unit_start")
        if start is None:
            continue
        if start.get("part") == "A" and start.get("fixture") in fa:
            a_rows.append(score_a_unit(journal, fa[start["fixture"]]))
        elif start.get("part") == "B" and start.get("fixture") in fb:
            b_rows.append(score_b_unit(journal, fb[start["fixture"]]))
    return a_rows, b_rows


def _need(planned: int) -> int:
    return math.ceil(config.PASS_NUM * planned / config.PASS_DEN)


def _four_in_five(count: int, of: int) -> bool:
    return of > 0 and count * config.PASS_DEN >= config.PASS_NUM * of


def _median(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


# ---------------------------------------------------------------- Part A aggregates


def aggregate_a(rows: list[dict]) -> dict:
    arms: dict[str, dict] = {}
    fixtures = [f["id"] for f in config.fixtures_a()]
    for arm_cfg in config.arms_for("A"):
        arm_rows = [r for r in rows if r["arm"] == arm_cfg["id"]]
        cells = {}
        for fid in fixtures:
            fr = [r for r in arm_rows if r["fixture"] == fid]
            results = [r for r in fr if r["kind"] == "result"]
            right = sum(1 for r in results if r["right"])
            measured = len(results) >= _need(config.REPEATS_A)
            cells[fid] = {
                "planned": config.REPEATS_A,
                "results": len(results),
                "technical": sum(1 for r in fr if r["kind"] == "technical"),
                "right": right,
                "value_right": sum(1 for r in results if r["value_right"]),
                "measured": measured,
                "passed": measured and _four_in_five(right, len(results)),
            }
        results = [r for r in arm_rows if r["kind"] == "result"]
        per_call = [t for r in results for t in r["prompt_tokens"]]
        per_conv = [sum(r["prompt_tokens"]) for r in results]
        arms[arm_cfg["id"]] = {
            "label": arm_cfg["label"],
            "role": arm_cfg["role"],
            "open_weights": bool(arm_cfg["open_weights"]),
            "ran": bool(arm_rows),
            "fixtures": cells,
            "fixtures_measured": sum(1 for c in cells.values() if c["measured"]),
            "fixtures_passed": sum(1 for c in cells.values() if c["passed"]),
            "complete": all(c["measured"] for c in cells.values()),
            "results": len(results),
            "right": sum(1 for r in results if r["right"]),
            "value_right": sum(1 for r in results if r["value_right"]),
            "technical": sum(1 for r in arm_rows if r["kind"] == "technical"),
            "format_strict": sum(1 for r in results if r.get("format_strict")),
            "conversations_with_binder_error": sum(1 for r in results if r["binder_errors"]),
            "conversations_with_invented_key": sum(1 for r in results if r.get("invented_keys")),
            "conversations_with_host_error": sum(1 for r in results if r["host_errors"]),
            "calls_median": _median([r["calls"] for r in results]),
            "prompt_tokens_per_call_median": _median(per_call),
            "prompt_tokens_per_call_max": max(per_call, default=None),
            "prompt_tokens_per_conversation_median": _median(per_conv),
            "prompt_tokens_per_conversation_max": max(per_conv, default=None),
            "cost_usd": round(sum(r["cost_usd"] for r in arm_rows), 6),
            "providers": sorted({p for r in arm_rows for p in r["providers"]}),
        }
    base = arms[config.baseline_arm()["id"]]
    for arm_id, arm in arms.items():
        if arm["role"] == "baseline":
            arm["within_one_fixture"] = None
        elif not (arm["complete"] and base["complete"]):
            arm["within_one_fixture"] = None  # not measured: an arm or the baseline lacks a fixture
        else:
            arm["within_one_fixture"] = arm["fixtures_passed"] >= base["fixtures_passed"] - 1
    return {"arms": arms, "baseline": config.baseline_arm()["id"], "reading": reading(arms)}


def reading(arms: dict) -> dict:
    """The key's Section 8: what the result says about local memory tiers."""

    def within(arm_id: str):
        return arms[arm_id]["within_one_fixture"] if arm_id in arms else None

    b27, b27q, flash_open, flash_hosted, deep = (
        within("qwen3.8-27b-fp8"), within("qwen3.8-27b-fp4"), within("qwen3.8-flash-next-open"),
        within("qwen3.8-flash-hosted"), within("deepseek-v4.1-flash-fp8"),
    )  # fmt: skip
    open_arms = [a for a in arms.values() if a.get("open_weights") and a["results"]]  # the hosted Flash never decides a row
    largest = max((a["prompt_tokens_per_call_max"] or 0 for a in open_arms), default=None)
    if b27 is None:
        row, text = None, "Not decided: the 27B arm or the baseline is not fully measured."
    elif b27:
        row, text = 1, "Row 1 holds: the 27B lands within one fixture's worth of the baseline."
    elif flash_open:
        row, text = 2, "Row 2 holds: the 27B does not land within one fixture's worth and Flash-Next does."
    elif flash_open is None:
        row, text = None, "Not decided past row 1: the 27B does not land within, and the Flash-Next open-weight arm is not measured."
    elif deep:
        row, text = 3, "Row 3 holds: neither the 27B nor Flash-Next lands within one fixture's worth, and DeepSeek V4.1 Flash does."
    elif deep is None:
        row, text = None, "Not decided past row 2: neither the 27B nor Flash-Next lands within, and the DeepSeek arm is not measured."
    else:
        row, text = 4, "Row 4 holds: no open-weight arm lands within one fixture's worth of the baseline."
    return {
        "row": row,
        "text": text,
        "within": {"qwen3.8-27b-fp8": b27, "qwen3.8-27b-fp4": b27q, "qwen3.8-flash-next-open": flash_open,
                   "qwen3.8-flash-hosted": flash_hosted, "deepseek-v4.1-flash-fp8": deep},  # fmt: skip
        "largest_prompt_tokens_in_a_call": largest,
        "row5_holds": (largest is not None and largest < config.CONTEXT_ROOM_TOKENS) if open_arms else None,
    }


# ---------------------------------------------------------------- Part B aggregates


def aggregate_b(rows: list[dict]) -> dict:
    out: dict[str, dict] = {}
    fixtures = config.fixtures_b()
    for arm_cfg in config.arms_for("B"):
        arm_rows = [r for r in rows if r["arm"] == arm_cfg["id"]]
        cells: dict[str, dict] = {}
        for fx in fixtures:
            fr = [r for r in arm_rows if r["fixture"] == fx["id"]]
            results = [r for r in fr if r["kind"] == "result"]
            base = fx.get("baseline") or {}
            cell = {
                "stance": fx["stance"],
                "planned": config.REPEATS_B,
                "results": len(results),
                "technical": sum(1 for r in fr if r["kind"] == "technical"),
                "measured": len(results) >= _need(config.REPEATS_B),
                "first_pass": sum(1 for r in results if r["first_pass"]),
                "first_in_cap": sum(1 for r in results if r["first_in_cap"]),
                "failed_closed": sum(1 for r in results if r["disposition"] == "failed_closed"),
                "attempts_median": _median([r["attempts"] for r in results]),
                "output_tokens_median": _median([r["output_tokens"] for r in results]),
                "baseline_output_tokens_median": base.get("output_tokens_median"),
                "empty_descriptions": sum((r["empty_descriptions"] or 0) for r in results),
                "cost_usd": round(sum(r["cost_usd"] for r in fr), 6),
            }
            if fx.get("oracle") and base.get("cells"):
                cell["cells"] = base["cells"]
                cell["agree_median"] = _median([r["agree"] for r in results])
                cell["normalized_median"] = _median([r["normalized"] for r in results])
                cell["baseline_normalized_median"] = base["normalized_median"]
                cell["bar"] = round(base["normalized_median"] - 1 / base["cells"], 6)
                cell["at_or_above_bar"] = cell["normalized_median"] is not None and cell["normalized_median"] >= cell["bar"] - 1e-9
            cells[fx["id"]] = cell
        out[arm_cfg["id"]] = {"label": arm_cfg["label"], "ran": bool(arm_rows), "fixtures": cells, "proposers": _bars(cells),
                              "cost_usd": round(sum(r["cost_usd"] for r in arm_rows), 6),
                              "technical": sum(1 for r in arm_rows if r["kind"] == "technical"),
                              "providers": sorted({p for r in arm_rows for p in r["providers"]})}  # fmt: skip
    return {"arms": out}


ZERO_FIXTURES = ("silver-cleanup-nyc-flights", "silver-cleanup-nyc-weather", "silver-cleanup-nyc-airlines")
CLEANUP_COMPARABLE = ("silver-cleanup-nyc-planes", "silver-cleanup-ourairports-airports", "silver-cleanup-ourairports-runways")


def _bars(cells: dict) -> dict:
    """Each proposer's bar (the key, Section 9). True, False, or None when a
    fixture the bar reads is not measured."""

    def group(stance: str) -> dict:
        return {k: c for k, c in cells.items() if c["stance"] == stance}

    def verdict(conditions: list[tuple[str, bool | None]]) -> dict:
        values = [v for _name, v in conditions]
        clears = None if any(v is None for v in values) else all(values)
        return {"clears": clears, "conditions": [{"condition": name, "holds": v} for name, v in conditions]}

    def gated(cell: dict, value: bool) -> bool | None:
        return value if cell["measured"] else None

    mapping = group("propose")
    oracle_cells = {k: c for k, c in mapping.items() if "bar" in c}
    out = {
        "mapping": verdict(
            [(f"{k}: normalized median at or above the bar", gated(c, c["at_or_above_bar"])) for k, c in sorted(oracle_cells.items())]
            + [(f"{k}: at least four in five first attempts pass schema, lint, and groundedness", gated(c, _four_in_five(c["first_pass"], c["results"]))) for k, c in sorted(mapping.items())]
            + [("no run failed closed", None if not all(c["measured"] for c in mapping.values()) else all(c["failed_closed"] == 0 for c in mapping.values()))]
        )
    }
    amend = group("amend")
    out["amend"] = verdict(
        [(f"{k}: agreement on every cell at the median", gated(c, c.get("agree_median") is not None and c["agree_median"] >= c["cells"])) for k, c in sorted(amend.items())]
        + [(f"{k}: at least four in five first attempts pass schema, lint, and groundedness", gated(c, _four_in_five(c["first_pass"], c["results"]))) for k, c in sorted(amend.items())]
    )
    describe = group("describe")
    out["describe"] = verdict(
        [(f"{k}: normalized median at or above the bar", gated(c, c["at_or_above_bar"])) for k, c in sorted(describe.items())]
        + [(f"{k}: at least four in five first attempts end inside the output cap", gated(c, _four_in_five(c["first_in_cap"], c["results"]))) for k, c in sorted(describe.items())]
        + [("no draft carries an empty description", None if not all(c["measured"] for c in describe.values()) else all(c["empty_descriptions"] == 0 for c in describe.values()))]
    )
    cleanup = group("cleanup")
    out["cleanup"] = verdict(
        [(f"{k}: normalized median at or above the bar", gated(cleanup[k], cleanup[k]["at_or_above_bar"])) for k in CLEANUP_COMPARABLE if k in cleanup]
    )
    return out


def score(ledger: Path | None = None) -> dict:
    ledger = ledger or config.ledger_dir()
    a_rows, b_rows = unit_rows(ledger)
    return {
        "schema": 1,
        "rule": "docs/experiments/e4/KEY.md",
        "part_a": aggregate_a(a_rows),
        "part_b": aggregate_b(b_rows),
        "units": {"part_a": a_rows, "part_b": b_rows},
    }
