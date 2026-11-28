"""The summary: scores.json and scores.md, rendered from the ledger.

    uv run python -m e4 summary

Both files are a pure function of the ledger: the scorer's output,
serialized with sorted keys, and a markdown rendering of it. No clock is
read, so rendering twice writes the same bytes. No timing figure is
rendered: the ledger keeps every stamp, and this experiment makes no
throughput claim.
"""

from __future__ import annotations

import json
from pathlib import Path

from e4 import config, score
from e4.batch import all_journals
from e4.calls import ledger_spend

MARK = {True: "yes", False: "no", None: "not measured"}


def _num(value, digits: int = 0) -> str:
    if value is None:
        return "-"
    if digits:
        return f"{value:.{digits}f}"
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,.1f}"


def render(scores: dict, spend: tuple[float, float]) -> str:
    a = scores["part_a"]
    b = scores["part_b"]
    arms_a = [x for x in config.arms_for("A")]
    arms_b = [x for x in config.arms_for("B")]
    out: list[str] = [
        "# E4 scores",
        "",
        "Rendered from the ledger by `python -m e4 summary`, by the rule in",
        "`docs/experiments/e4/KEY.md`. Every number is a count over the ledger's own rows.",
        "Nothing here binds.",
        "",
        "## Part A: an open-weight model as the consumer's host model",
        "",
        f"Planned: {len(config.fixtures_a())} fixtures, {config.REPEATS_A} repeats an arm. A fixture passes when at least four in five of its",
        "planned repeats produced a result and at least four in five of those results are right.",
        "",
        "| Arm | Fixtures passed | Fixtures measured | Right of results | Value right | Technical failures | Within one fixture's worth of the baseline |",
        "|---|---|---|---|---|---|---|",
    ]
    total_fixtures = len(config.fixtures_a())
    for arm_cfg in arms_a:
        arm = a["arms"][arm_cfg["id"]]
        if not arm["ran"]:
            out.append(f"| {arm['label']} | not run | - | - | - | - | - |")
            continue
        within = "the baseline" if arm["role"] == "baseline" else MARK[arm["within_one_fixture"]]
        out.append(
            f"| {arm['label']} | {arm['fixtures_passed']} of {total_fixtures} | {arm['fixtures_measured']} of {total_fixtures}"
            f" | {arm['right']} of {arm['results']} | {arm['value_right']} of {arm['results']} | {arm['technical']} | {within} |"
        )
    out += ["", "### Right of results, by fixture", "", "| Fixture | " + " | ".join(x["id"] for x in arms_a) + " |", "|---|" + "---|" * len(arms_a)]
    for fx in config.fixtures_a():
        cells = []
        for arm_cfg in arms_a:
            cell = a["arms"][arm_cfg["id"]]["fixtures"][fx["id"]]
            mark = "" if cell["results"] == 0 else (" pass" if cell["passed"] else (" fail" if cell["measured"] else " unmeasured"))
            cells.append(f"{cell['right']}/{cell['results']}{mark}")
        out.append(f"| {fx['id']} | " + " | ".join(cells) + " |")
    out += [
        "",
        "### Context use (prompt tokens, as each provider counted them)",
        "",
        "| Arm | Per call, median | Per call, largest | Per conversation, median | Per conversation, largest | Calls per conversation, median |",
        "|---|---|---|---|---|---|",
    ]
    for arm_cfg in arms_a:
        arm = a["arms"][arm_cfg["id"]]
        if not arm["results"]:
            continue
        out.append(
            f"| {arm['label']} | {_num(arm['prompt_tokens_per_call_median'])} | {_num(arm['prompt_tokens_per_call_max'])}"
            f" | {_num(arm['prompt_tokens_per_conversation_median'])} | {_num(arm['prompt_tokens_per_conversation_max'])} | {_num(arm['calls_median'])} |"
        )
    out += [
        "",
        "### Also reported",
        "",
        "| Arm | Answer line exactly as asked | Conversations with a query refused for a column or table that does not exist | With an invented key | With a call the host had to refuse | Providers that answered |",
        "|---|---|---|---|---|---|",
    ]
    for arm_cfg in arms_a:
        arm = a["arms"][arm_cfg["id"]]
        if not arm["results"]:
            continue
        out.append(
            f"| {arm['label']} | {arm['format_strict']} of {arm['results']} | {arm['conversations_with_binder_error']}"
            f" | {arm['conversations_with_invented_key']} | {arm['conversations_with_host_error']} | {', '.join(arm['providers']) or '-'} |"
        )
    r = a["reading"]
    out += ["", "### Read against the memory tiers (the key, Section 8)", "", r["text"], ""]
    for arm_cfg in arms_a:
        if arm_cfg["role"] != "open":
            continue
        out.append(f"- {arm_cfg['label']}: within one fixture's worth: {MARK[r['within'].get(arm_cfg['id'])]}. {arm_cfg['identity']}")
    if r["largest_prompt_tokens_in_a_call"] is not None:
        holds = "under" if r["row5_holds"] else "not under"
        out += ["", f"The largest prompt in any call of an open-weight arm was {_num(r['largest_prompt_tokens_in_a_call'])} tokens, {holds} {config.CONTEXT_ROOM_TOKENS:,}."]
    out += [
        "",
        "## Part B: the same open models as proposers",
        "",
        f"Planned: {len(config.fixtures_b())} fixtures, {config.REPEATS_B} repeats an arm, at head's prompts, schemas, validators, and scorer.",
        "The baseline is the sonnet-5 ledger E3 committed. A proposer that clears its bar is viable as an alternate; nothing more is claimed.",
        "",
        "| Arm | Mapping | Amend | Describe | Cleanup | Technical failures |",
        "|---|---|---|---|---|---|",
    ]
    clears = {True: "clears", False: "does not clear", None: "not measured"}
    for arm_cfg in arms_b:
        arm = b["arms"][arm_cfg["id"]]
        if not arm["ran"]:
            out.append(f"| {arm['label']} | not run | - | - | - | - |")
            continue
        p = arm["proposers"]
        out.append(f"| {arm['label']} | {clears[p['mapping']['clears']]} | {clears[p['amend']['clears']]} | {clears[p['describe']['clears']]} | {clears[p['cleanup']['clears']]} | {arm['technical']} |")
    out += ["", "### By fixture: normalized agreement at the median (the bar), first attempts that pass, runs that failed closed", ""]
    out += ["| Fixture | Baseline | " + " | ".join(x["id"] for x in arms_b) + " |", "|---|---|" + "---|" * len(arms_b)]
    for fx in config.fixtures_b():
        base = fx.get("baseline") or {}
        base_cell = f"{base['normalized_median']:.4f}" if base.get("cells") else "no oracle"
        cells = []
        for arm_cfg in arms_b:
            cell = b["arms"][arm_cfg["id"]]["fixtures"][fx["id"]]
            if cell["results"] == 0:
                cells.append("-")
                continue
            agreement = f"{cell['normalized_median']:.4f} ({cell['bar']:.4f})" if "bar" in cell and cell["normalized_median"] is not None else "n/a"
            cells.append(f"{agreement}; {cell['first_pass']}/{cell['results']}; {cell['failed_closed']}")
        out.append(f"| {fx['id']} | {base_cell} | " + " | ".join(cells) + " |")
    out += ["", "### Each bar's conditions", ""]
    for arm_cfg in arms_b:
        arm = b["arms"][arm_cfg["id"]]
        if not arm["ran"]:
            continue
        out.append(f"**{arm['label']}**")
        out.append("")
        for name in ("mapping", "amend", "describe", "cleanup"):
            for cond in arm["proposers"][name]["conditions"]:
                out.append(f"- {name}: {cond['condition']}: {MARK[cond['holds']]}")
        out.append("")
    spent, allowance = spend
    out += [
        "## Spend",
        "",
        f"The ledger's rows sum to {spent:.4f} US dollars, with {allowance:.4f} held for calls whose bill is unknown",
        f"(a call cut in flight is held at its ceiling). The cap in code was {config.SPEND_CAP_USD:.2f}.",
        "",
    ]
    return "\n".join(out)


def write(ledger: Path | None = None) -> tuple[Path, Path]:
    ledger = ledger or config.ledger_dir()
    scores = score.score(ledger)
    spend = ledger_spend(all_journals(ledger))
    scores["spend"] = {"recorded_usd": round(spend[0], 6), "held_usd": round(spend[1], 6), "cap_usd": config.SPEND_CAP_USD}
    json_path = ledger / "scores.json"
    md_path = ledger / "scores.md"
    json_path.write_bytes((json.dumps(scores, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
    md_path.write_bytes(render(scores, spend).encode("utf-8"))
    return json_path, md_path
