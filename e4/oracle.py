"""Part A's oracles: each fixture's value, derived through the server.

An expected value in e4/fixtures_a.json is never typed from memory. It is
what this module derives from the pinned served file through the server's
own tools: one SELECT through `query`, or a path into what `get_context`
or `get_schema` serves. The prep derived every value this way, a test
derives them again whenever the served file is present, and the preflight
derives them once more on the machine that runs the batch, before
anything is spent.
"""

from __future__ import annotations

import json
import re

from e4 import host

_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def walk(node, dotted: str):
    for part in dotted.split("."):
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


async def derive(session, fixture: dict):
    """The fixture's value as the server answers it now."""
    oracle = fixture["oracle"]
    if oracle["kind"] == "null":
        return None
    if oracle["kind"] == "sql":
        text, is_error = await host.call_tool(session, "query", {"sql": oracle["sql"]})
        if is_error:
            raise ValueError(f"{fixture['id']}: the oracle query failed: {text[:200]}")
        result = json.loads(text)
        if result.get("refused") or result.get("row_count") != 1:
            raise ValueError(f"{fixture['id']}: the oracle query did not return one row")
        return result["rows"][0][0]
    text, is_error = await host.call_tool(session, oracle["tool"], oracle["args"])
    if is_error:
        raise ValueError(f"{fixture['id']}: the oracle call failed: {text[:200]}")
    result = json.loads(text)
    parts = [str(walk(result, path)) for path in oracle["path"]]
    return oracle.get("join", "").join(parts)


def to_number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except OverflowError:
            return None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").rstrip("%").strip()
        if _NUMBER.match(cleaned):
            return float(cleaned)
    return None


def matches(expected: dict, value) -> bool:
    """Does a value equal the fixture's expected one, by the key's rule?

    A count matches exactly. A decimal matches within the fixture's
    tolerance. Text matches after trimming, ignoring case. Null matches
    only JSON null.
    """
    kind = expected["type"]
    if kind == "null":
        return value is None
    if value is None:
        return False
    if kind == "int":
        number = to_number(value)
        return number is not None and number == float(expected["value"])
    if kind == "float":
        number = to_number(value)
        return number is not None and abs(number - float(expected["value"])) <= float(expected["tolerance"]) + 1e-9
    return isinstance(value, str) and value.strip().strip("`'\"").strip().lower() == str(expected["value"]).lower()
