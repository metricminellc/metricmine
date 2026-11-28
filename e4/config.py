"""The key's values as code: paths, pins, caps, and the loaders.

docs/experiments/e4/KEY.md states every rule in words; this module holds
the same values where the instruments read them, and e4/tests/test_key.py
holds the two equal. Nothing here reads the clock or the network.

Two environment variables exist for the stub lane only. E4_BASE_URL points
the client at a stand-in server, and E4_LEDGER_DIR must then name a ledger
outside the committed one: a run against a stand-in can never write into
the experiment's ledger. E4_TIME_SCALE shortens waits, E4_TEST_DEADLINE_S
shortens call time bounds, and E4_TEST_PLAN shrinks the schedule; all
three are ignored whenever the base URL is the production one.
"""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
E4 = REPO / "e4"
KEY_PATH = REPO / "docs" / "experiments" / "e4" / "KEY.md"
ARMS_PATH = E4 / "arms.json"
FIXTURES_A_PATH = E4 / "fixtures_a.json"
FIXTURES_B_PATH = E4 / "fixtures_b.json"

BRANCH = "experiment/e4-open-weight-hosts"
BASE_COMMIT = "033bfcd85c33edefa289af945ad2dcfbb5a01d4f"

PRODUCTION_BASE_URL = "https://openrouter.ai/api/v1"
KEY_ENV = "OPENROUTER_API_KEY"

# The served file: the v1.3.0 release asset, pinned by its sha256 (the
# committed manifest demo/demo.digest.json names the same digest).
SERVED_RELEASE = "v1.3.0"
SERVED_SHA256 = "21f432dd516260ad43efe0bc232251b3c2e637c870fdd0f73d27dd1bad005d6b"
SERVED_BYTES = 107753472
SERVED_PATH = REPO / "demo" / "demo.duckdb"

# The server surface on main at the base commit, measured in the prep.
SERVER_NAME = "metricmine-gold"
SERVER_VERSION = "1.3.0"
INSTRUCTIONS_SHA256 = "c00eba40181878be17127866f296117618c9dc15063072bc52c5d9a2efad22ab"
INSTRUCTIONS_CHARS = 1837
TOOL_NAMES = ("list_fact_categories", "get_schema", "get_context", "query", "lookup_record")
# The five tools as function definitions (e4/toolschema.py), canonical JSON, sha256.
TOOLS_SHA256 = "0ff3cc5eb7ea2a40527825717e25b15e7959ec3f4b91751cc7b2fecf80a64806"
MCP_VERSION = "1.29.1"
LINTER_VERSION = "1.0.12"

# Spend: the cap in code, and the largest credit limit the key may carry.
SPEND_CAP_USD = 95.0
KEY_LIMIT_MAX_USD = 100.0
KEY_CHECK_EVERY_CALLS = 25

# Part A, the consumer's host loop.
REPEATS_A = 10
A_MAX_TOKENS = 16384
A_REASONING_EFFORT = "medium"
A_STEP_CAP = 16
A_TOKEN_CAP = 600_000
A_CALL_DEADLINE_S = 600.0
TOOL_TIMEOUT_S = 120.0
SERVER_START_TIMEOUT_S = 60.0

# Part B, the proposers. Effort and the output cap are head's own
# (config/default.yaml: effort high, max_tokens 16384, max_retries 2).
REPEATS_B = 5
B_CALL_DEADLINE_S = 1500.0
B_IDLE_S = 300.0

# Transport: tries per call, the waits between them, the longest
# Retry-After honored, and the wait ladder while the network is down. A call
# that runs out its time bound twice ends the unit: a host that accepts and
# never answers must not hold the batch for four bounds.
MAX_TRIES = 4
MAX_TIMEOUTS = 2
LINT_TIMEOUT_S = 120.0
BACKOFF_S = (5.0, 20.0, 60.0)
RETRY_AFTER_MAX_S = 300.0
OFFLINE_WAITS_S = (30.0, 60.0, 120.0, 300.0)
OFFLINE_MAX_S = 6 * 3600.0
CONNECT_TIMEOUT_S = 30.0

# The pins: how many endpoints a part routes to, how many candidates the
# preflight probes for them, the smallest context an endpoint may list, and
# the probe's own bounds (a probe is a small exchange, so its time bound
# and its tries are smaller than a unit's).
PINS_PER_PART = 2
PROBE_MAX = 5
MIN_CONTEXT_TOKENS = 100_000
PROBE_DEADLINE_S = 180.0
PROBE_TRIES = 2

# The per-arm circuit breaker and the second chance.
BREAKER_FAILURES = 5
BREAKER_COOL_S = (1800.0, 3600.0, 7200.0)
BREAKER_MAX_OPENS = 3
MAX_ATTEMPTS = 2

SEED = "e4-2026-11-28"

# The verdict's fractions (the key, Section 7): four in five.
PASS_NUM = 4
PASS_DEN = 5
CONTEXT_ROOM_TOKENS = 32_000

USER_SUFFIX = (
    "\n\nAnswer from the MetricMine gold tools only. When you have the answer, end your reply "
    "with one line of JSON and nothing after it:\n"
    '{"value": <the answer, or null if the tools cannot answer it>, '
    '"unit": "<the unit named in the question, or an empty string>", '
    '"basis": "<measured | declared | none>", '
    '"keys": ["<every schema key this answer rests on, exactly as a tool gave it, '
    'and every record content key you cite>"]}\n'
    'basis is "measured" when the value was computed from warehouse rows with the query tool or '
    'read from a block the server labels measured; "declared" when it is something a person wrote '
    "or declared (expert context, a declared block, a contract's own declaration); "
    '"none" when the value is null.'
)


class ConfigError(RuntimeError):
    """A precondition of the instruments does not hold."""


def base_url() -> str:
    return os.environ.get("E4_BASE_URL", PRODUCTION_BASE_URL).rstrip("/")


def is_production() -> bool:
    return base_url() == PRODUCTION_BASE_URL


def ledger_dir() -> Path:
    """The ledger this process writes. A stand-in base URL must name its own."""
    override = os.environ.get("E4_LEDGER_DIR")
    if not is_production() and not override:
        raise ConfigError(
            "E4_BASE_URL names a stand-in server, so E4_LEDGER_DIR must name a ledger "
            "outside e4/ledger; a stand-in never writes the experiment's ledger"
        )
    return Path(override) if override else E4 / "ledger"


def time_scale() -> float:
    """1.0 against production, always. A stand-in run may shorten every wait."""
    if is_production():
        return 1.0
    try:
        return max(0.0, float(os.environ.get("E4_TIME_SCALE", "1.0")))
    except ValueError:
        return 1.0


def scaled(seconds: float) -> float:
    """A wait (a backoff, a rest, an offline pause) as this run sleeps it."""
    return seconds * time_scale()


def deadline(seconds: float) -> float:
    """A call's time bound. Against production it is the key's value, always;
    a stand-in run may set one short bound for every call."""
    if not is_production():
        try:
            override = float(os.environ.get("E4_TEST_DEADLINE_S", ""))
        except ValueError:
            override = 0.0
        if override > 0:
            return override
    return seconds


def sha256_text(text: str) -> str:
    # backslashreplace: a lone surrogate a provider sent never stops a digest
    return hashlib.sha256(text.encode("utf-8", "backslashreplace")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@lru_cache(maxsize=None)
def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def arms() -> list[dict]:
    """The arms. `order` here is the arm's preferred endpoints, which is what
    a stand-in run routes by; a sitting's batch replaces it with the pins
    its preflight recorded (pinned)."""
    return [{**a, "order": list(a["prefer"])} for a in _load(ARMS_PATH)["arms"]]


def pinned(arm_cfg: dict, order: list[str]) -> dict:
    """The arm routed to these endpoints, in this order."""
    return {**arm_cfg, "order": list(order)}


def arm(arm_id: str) -> dict:
    for a in arms():
        if a["id"] == arm_id:
            return a
    raise ConfigError(f"no arm {arm_id!r} in {ARMS_PATH.name}")


def arms_for(part: str) -> list[dict]:
    return [a for a in arms() if part in a["parts"]]


def fixtures_a() -> list[dict]:
    return list(_load(FIXTURES_A_PATH)["fixtures"])


def fixtures_b() -> list[dict]:
    return list(_load(FIXTURES_B_PATH)["fixtures"])


def fixture(part: str, fixture_id: str) -> dict:
    for f in fixtures_a() if part == "A" else fixtures_b():
        if f["id"] == fixture_id:
            return f
    raise ConfigError(f"no Part {part} fixture {fixture_id!r}")


def baseline_arm() -> dict:
    (found,) = [a for a in arms() if a["role"] == "baseline"]
    return found


def max_call_cost(arm_cfg: dict, prompt_tokens: int, max_tokens: int) -> float:
    """The ceiling a single call can cost at the arm's price caps."""
    return (prompt_tokens * arm_cfg["price_in"] + max_tokens * arm_cfg["price_out"]) / 1_000_000


def rel(path: Path) -> str:
    """A path as the worktree prints it, the same on every machine."""
    try:
        return Path(path).resolve().relative_to(REPO.resolve()).as_posix()
    except ValueError:
        return Path(path).name
