"""The batch's order: every unit, once, in a seeded interleaving.

A unit is (part, arm, fixture, repeat). Units run in passes: Part A's
repeat 1, Part B's repeat 1, Part A's repeat 2, and so on, so the batch
holds whole replicates of both parts at any point it stops. Inside a pass
the order is a fixed permutation of the pass's units, keyed by the seed,
so no arm runs only at one time of day and the order is the same on every
machine: a sort by sha256, never a library shuffle.
"""

from __future__ import annotations

import hashlib
import json
import os

from e4 import config
from e4.journal import unit_id


def passes() -> list[tuple[str, int]]:
    out = []
    for repeat in range(1, max(config.REPEATS_A, config.REPEATS_B) + 1):
        if repeat <= config.REPEATS_A:
            out.append(("A", repeat))
        if repeat <= config.REPEATS_B:
            out.append(("B", repeat))
    return out


def _rank(pass_label: str, uid: str) -> str:
    return hashlib.sha256(f"{config.SEED}|{pass_label}|{uid}".encode("utf-8")).hexdigest()


def _test_plan() -> dict:
    """A smaller plan for the stand-in lane's tests. Ignored against production."""
    if config.is_production():
        return {}
    try:
        return json.loads(os.environ.get("E4_TEST_PLAN") or "{}")
    except ValueError:
        return {}


def units(ready: set[tuple[str, str]] | None = None) -> list[dict]:
    """Every unit in batch order. `ready` limits it to the (arm, part)
    pairs the preflight found ready; None is every pair."""
    plan = _test_plan()
    out: list[dict] = []
    for index, (part, repeat) in enumerate(passes()):
        if repeat > plan.get(f"repeats_{part.lower()}", repeat):
            continue
        label = f"{part}{repeat:02d}"
        fixtures = config.fixtures_a() if part == "A" else config.fixtures_b()
        if plan.get("fixtures") is not None:
            fixtures = [f for f in fixtures if f["id"] in plan["fixtures"]]
        block = []
        for arm_cfg in config.arms_for(part):
            if ready is not None and (arm_cfg["id"], part) not in ready:
                continue
            if plan.get("arms") is not None and arm_cfg["id"] not in plan["arms"]:
                continue
            for fx in fixtures:
                uid = unit_id(part, arm_cfg["id"], fx["id"], repeat)
                block.append({"id": uid, "part": part, "arm": arm_cfg["id"], "fixture": fx["id"], "repeat": repeat, "pass": label, "pass_index": index})
        block.sort(key=lambda u: _rank(label, u["id"]))
        out.extend(block)
    return out


def planned(part: str) -> int:
    fixtures = config.fixtures_a() if part == "A" else config.fixtures_b()
    repeats = config.REPEATS_A if part == "A" else config.REPEATS_B
    return len(config.arms_for(part)) * len(fixtures) * repeats
