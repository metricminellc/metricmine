"""The preflight: everything the batch rests on, checked before it spends.

    uv run python -m e4 preflight

It ends on one of three lines. PREFLIGHT-GREEN: every arm and part is
ready. PREFLIGHT-GREEN-DEGRADED: the baseline and the 27B are ready for
Part A and something the key marks optional is not; the batch runs
without it and the line names it. PREFLIGHT-STOP: one precise reason.

What it checks, in order: the key is present (never printed); the
worktree is the committed instruments; the pinned tools; the served
file's digest; the server's surface and the five tool definitions; every
Part A oracle, derived again through the server; the key's limit and
usage; and then, for each arm and part, the pins.

The pins (the key, Section 3). An arm names a model and a rule for which
of its listed endpoints may be pinned. The preflight reads the listing,
keeps the endpoints the rule allows, orders them (healthy first, the
arm's preferred endpoints first, then by the listing's own uptime), and
probes them one at a time with a small live exchange through the same
code the batch runs. The first two that pass are the part's pins, in the
order they passed, and the batch routes to exactly those, with no
fallback beyond them. Its own calls are journaled and count toward the
spend cap. The record is <ledger>/preflight.json.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from e4 import config, host, oracle, orclient, toolschema
from e4.batch import all_journals, git_head, read_preflight, tree_problems
from e4.calls import ArmGone, Caller, ContextExceeded, Halt, ModelStopped, Spend, TechnicalFailure, ledger_spend
from e4.journal import AlreadyRunning, BatchLock, Journal, scrub, utc_now

PARAMS = {
    "A": ("tools", "max_tokens", "reasoning"),
    "B": ("response_format", "structured_outputs", "max_tokens", "reasoning"),
}
UNPUBLISHED = (None, "", "unknown")
PRIVACY_URL = "https://openrouter.ai/settings/privacy"
PROBE_QUESTION = "Call the list_fact_categories tool, then say how many fact categories it lists."
B_PROBE_SCHEMA = "docs/spec/agent-layer/silver-cleanup-proposal.schema.json"


class Stop(Exception):
    def __init__(self, step: str, message: str) -> None:
        super().__init__(message)
        self.step = step
        self.message = message


# ------------------------------------------------------------ the pin rule


def _host(tag: str) -> str:
    return str(tag).split("/")[0]


def _per_million(endpoint: dict, name: str) -> float | None:
    try:
        return float((endpoint.get("pricing") or {}).get(name)) * 1_000_000
    except (TypeError, ValueError):
        return None


def _rank(arm_cfg: dict, tag: str) -> int:
    """Where the arm's preferred list places this endpoint; its length when it does not."""
    for i, name in enumerate(arm_cfg["prefer"]):
        if tag == name or tag.startswith(name + "/"):
            return i
    return len(arm_cfg["prefer"])


def ineligible(arm_cfg: dict, part: str, endpoint: dict) -> str | None:
    """Why the key's rule keeps a listed endpoint out of the arm's pins, or None."""
    tag = str(endpoint.get("tag") or "")
    quant = endpoint.get("quantization")
    select = arm_cfg["select"]
    if not tag:
        return "no tag"
    if select == "named":
        if _rank(arm_cfg, tag) >= len(arm_cfg["prefer"]):
            return "not an endpoint the arm names"
    elif select == "precision":
        want = arm_cfg["quantizations"][0]
        if quant != want or tag != f"{_host(tag)}/{want}":
            return f"not a {want} endpoint"
    elif select == "third_party":
        if _host(tag) in arm_cfg["exclude_hosts"]:
            return "the model's own host"
        if quant in UNPUBLISHED:
            return "no published precision"
    else:
        raise config.ConfigError(f"arm {arm_cfg['id']!r} has an unknown select rule {select!r}")
    missing = [name for name in PARAMS[part] if name not in (endpoint.get("supported_parameters") or [])]
    if missing:
        return "does not list " + ", ".join(missing)
    price_in, price_out = _per_million(endpoint, "prompt"), _per_million(endpoint, "completion")
    if price_in is None or price_out is None:
        return "no listed price"
    if price_in > arm_cfg["price_in"] * (1 + 1e-9) or price_out > arm_cfg["price_out"] * (1 + 1e-9):
        return "priced above the arm's cap"
    context = endpoint.get("context_length")
    if isinstance(context, (int, float)) and context < config.MIN_CONTEXT_TOKENS:
        return "context below the minimum"
    output = endpoint.get("max_completion_tokens")
    if isinstance(output, (int, float)) and output < config.A_MAX_TOKENS:
        return "output cap below a call's"
    return None


def candidates(arm_cfg: dict, part: str, endpoints: list[dict]) -> list[dict]:
    """The listed endpoints the rule allows, in the order they are probed."""

    def key(endpoint: dict) -> tuple:
        uptime = endpoint.get("uptime_last_30m")
        return (
            0 if endpoint.get("status") == 0 else 1,
            _rank(arm_cfg, endpoint["tag"]),
            -(float(uptime) if isinstance(uptime, (int, float)) else -1.0),
            endpoint["tag"],
        )

    return sorted((e for e in endpoints if ineligible(arm_cfg, part, e) is None), key=key)


def _brief(endpoint: dict) -> dict:
    return {
        "tag": endpoint.get("tag"),
        "provider": endpoint.get("provider_name"),
        "quantization": endpoint.get("quantization"),
        "usd_per_million_in": _per_million(endpoint, "prompt"),
        "usd_per_million_out": _per_million(endpoint, "completion"),
        "context_length": endpoint.get("context_length"),
        "status": endpoint.get("status"),
        "uptime_last_30m": endpoint.get("uptime_last_30m"),
    }


def _version(cmd: list[str]) -> str | None:
    exe = shutil.which(cmd[0])
    if exe is None:
        return None
    done = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, check=False)
    found = re.search(r"\d+\.\d+\.\d+", done.stdout + done.stderr)
    return found.group(0) if found else None


async def _server_checks(say: Callable[[str], None]) -> dict:
    async with AsyncExitStack() as stack:
        session, surface = await host.open_server(stack)
        host.check_surface(surface)
        digest = surface.tools_sha256
        if digest != config.TOOLS_SHA256:
            raise Stop("tools", f"the five function definitions hash to {digest[:16]}, not the key's {config.TOOLS_SHA256[:16]}")
        say(f"PREFLIGHT ok server {surface.name} {surface.version}, {len(surface.tools)} tools, instructions {len(surface.instructions)} characters")
        bad = []
        for fx in config.fixtures_a():
            try:
                value = await oracle.derive(session, fx)
            except Exception as exc:
                bad.append(f"{fx['id']} ({type(exc).__name__})")
                continue
            if not oracle.matches(fx["expected"], value):
                bad.append(f"{fx['id']} (derived {value!r})")
        if bad:
            raise Stop("oracles", "the served file no longer gives the key's values: " + "; ".join(bad))
        say(f"PREFLIGHT ok oracles {len(config.fixtures_a())} of {len(config.fixtures_a())} values derived again through the server")
        return {"name": surface.name, "version": surface.version, "protocol": surface.protocol, "tools_sha256": digest}


def _probe_a(arm_cfg: dict, journal_path: Path, api_key: str, spend: Spend, head: str, say) -> tuple[str | None, str | None]:
    journal = Journal(journal_path)
    probe = {"id": "preflight-probe", "question": PROBE_QUESTION}
    end = host.run_unit(
        f"A/{arm_cfg['id']}/preflight-probe/r00", 1, arm_cfg, probe, journal, api_key, spend,
        head=head, notify=say, deadline_s=config.PROBE_DEADLINE_S, max_tries=config.PROBE_TRIES,
    )  # fmt: skip
    if end["status"] == "technical_failure":
        return f"the exchange failed ({end.get('cls')}: {(end.get('message') or '')[:120]})", None
    tools = journal.events("tool")
    if not any(t["name"] == "list_fact_categories" and not t.get("is_error") and not t.get("host_error") for t in tools):
        return "the model did not call the tool it was asked to call", None
    if end["status"] != "answered" or not (end.get("final_text") or "").strip():
        return f"no final answer came back ({end['status']})", None
    return None, None


def _probe_b(arm_cfg: dict, journal_path: Path, api_key: str, spend: Spend, head: str, say) -> tuple[str | None, str | None]:
    from jsonschema import Draft202012Validator
    from metricmine.agents import harness

    local, wire = harness.load_proposal_schema(config.REPO / B_PROBE_SCHEMA)
    journal = Journal(journal_path)
    uid = f"B/{arm_cfg['id']}/preflight-probe/r00"
    journal.append("unit_start", unit=uid, attempt=1, part="B", arm=arm_cfg["id"], fixture="preflight-probe", head=head,
                   provider=orclient.provider_block(arm_cfg))  # fmt: skip
    caller = Caller(journal, uid, 1, arm_cfg, api_key, spend, stream=True, deadline_s=config.PROBE_DEADLINE_S,
                    idle_s=config.PROBE_DEADLINE_S, notify=say, max_tries=config.PROBE_TRIES)  # fmt: skip
    body = {
        "model": arm_cfg["model"],
        "messages": [
            {"role": "system", "content": "You answer with one JSON object that is valid under the response schema."},
            {"role": "user", "content": "Emit the smallest JSON object that is valid under the response schema, with short placeholder text."},
        ],
        "max_tokens": 4096,
        "reasoning": {"effort": "low"},
        "response_format": {"type": "json_schema", "json_schema": {"name": "proposal", "strict": True, "schema": wire}},
        "provider": orclient.provider_block(arm_cfg),
    }
    try:
        row = caller.call(1, body, 4096)
    except TechnicalFailure as exc:
        journal.append("unit_end", status="technical_failure", cls=exc.cls, message=exc.message[:200])
        return f"the exchange failed ({exc.cls}: {exc.message[:120]})", None
    except ContextExceeded:
        journal.append("unit_end", status="context_exceeded")
        return "the probe outgrew the model's context", None
    except ModelStopped as exc:  # the provider reported the model's own stop (an output cap, a refusal) as an error
        journal.append("unit_end", status=exc.reason, message=str(exc)[:200])
        return f"the model stopped itself ({exc.reason})", None
    text = orclient.text_of((row.get("message") or {}).get("content"))
    try:
        parsed = json.loads(text)
    except ValueError:
        journal.append("unit_end", status="completed", json=False)
        return "the answer was not JSON", None
    if not isinstance(parsed, dict):
        journal.append("unit_end", status="completed", json=True, schema_valid=False)
        return "the answer was not a JSON object", None
    valid = not list(Draft202012Validator(local).iter_errors(parsed))
    journal.append("unit_end", status="completed", json=True, schema_valid=valid)
    return None, ("the probe's answer was valid under the schema" if valid else "the probe's answer was JSON but not valid under the schema")


def select(arm_cfg: dict, part: str, endpoints: list[dict], first: list[str], probe: Callable[[dict, int], tuple[str | None, str | None]], say) -> dict:
    """The part's pins: probe the candidates one at a time and keep the first that pass."""
    allowed = candidates(arm_cfg, part, endpoints)
    if arm_cfg["select"] == "named":
        # A named endpoint is pinned by its name, which reaches that host's regional variants.
        tags = [name for name in arm_cfg["prefer"] if any(e["tag"] == name or e["tag"].startswith(name + "/") for e in allowed)]
    else:
        tags = [e["tag"] for e in allowed]
    order = [t for t in first if t in tags] + [t for t in tags if t not in first]
    pins: list[str] = []
    tried: list[dict] = []
    for tag in order:
        if len(pins) >= config.PINS_PER_PART or len(tried) >= config.PROBE_MAX:
            break
        try:
            reason, note = probe(config.pinned(arm_cfg, [tag]), len(tried) + 1)
        except ArmGone as gone:
            if gone.reason == "data_policy":
                reason, note = f"blocked by the account's privacy settings ({PRIVACY_URL})", None
            else:
                reason, note = f"the endpoint did not answer as listed ({gone.message[:120]})", None
        tried.append({"tag": tag, "ok": reason is None, "reason": reason, "note": note})
        say(f"PREFLIGHT probe {arm_cfg['id']} part {part} {tag}: {'ok' if reason is None else reason}" + (f"; {note}" if note else ""))
        if reason is None:
            pins.append(tag)
    if pins:
        reason = None
    elif tried:
        reason = f"no endpoint passed its probe; last: {tried[-1]['tag']}: {tried[-1]['reason']}"
    else:
        reason = f"none of the {len(endpoints)} listed endpoints fits the arm's rule"
    left_out = [{"tag": e.get("tag"), "why": ineligible(arm_cfg, part, e)} for e in endpoints if ineligible(arm_cfg, part, e) is not None]
    return {"ready": bool(pins), "reason": reason, "pins": pins, "tried": tried, "candidates": [_brief(e) for e in allowed], "left_out": left_out}


def _record(ledger: Path, record: dict) -> None:
    ledger.mkdir(parents=True, exist_ok=True)
    (ledger / "preflight.json").write_bytes((json.dumps(record, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def run(say: Callable[[str], None] = print) -> int:
    try:
        ledger = config.ledger_dir()
    except config.ConfigError as exc:
        say(f"PREFLIGHT-STOP config: {exc}")
        return 2
    lock = BatchLock(ledger)
    try:
        lock.acquire()
    except AlreadyRunning:
        say("PREFLIGHT-STOP batch-running: a batch is running on this ledger; run the preflight after it has ended")
        return 2
    ctx: dict = {"key_before": (read_preflight(ledger) or {}).get("key_usage_before")}
    try:
        try:
            return _run(say, ledger, ctx)
        except Stop as stop:
            step, message = stop.step, stop.message
        except Halt as halt:
            step, message = halt.kind, halt.message
        except config.ConfigError as exc:
            step, message = "config", str(exc)
        except KeyboardInterrupt:
            say("PREFLIGHT-STOP interrupted: the preflight was interrupted; the record on file is unchanged")
            return 130
        except Exception as exc:  # a fault of the instrument itself: say so in one line, and show where
            traceback.print_exc()
            step, message = "instrument", scrub(f"{type(exc).__name__}: {exc}", 300)
        _record(ledger, {"verdict": "STOP", "ts": utc_now(), "step": step, "message": message, "key_usage_before": ctx.get("key_before")})
        say(f"PREFLIGHT-STOP {step}: {message}")
        return 2
    finally:
        lock.release()


def _run(say: Callable[[str], None], ledger: Path, ctx: dict) -> int:
    api_key = os.environ.get(config.KEY_ENV, "").strip()
    if not api_key:
        raise Stop("key", f"{config.KEY_ENV} is not set in this shell")
    if any(ch.isspace() for ch in api_key):
        raise Stop("key", f"{config.KEY_ENV} carries white space; paste the key again")
    say(f"PREFLIGHT ok key present in the environment ({len(api_key)} characters, not printed)")
    head = "unversioned"
    if config.is_production():
        problems = tree_problems()
        if problems:
            raise Stop("worktree", "; ".join(problems))
        head = git_head()
        say(f"PREFLIGHT ok worktree on {config.BRANCH} at {head[:7]}, the instruments as committed")

    py = sys.version_info
    if (py.major, py.minor) != (3, 12):
        raise Stop("python", f"this is Python {py.major}.{py.minor}; the locked environment is 3.12 (run through uv run)")
    mcp_version = importlib.metadata.version("mcp")
    if mcp_version != config.MCP_VERSION:
        raise Stop("mcp", f"mcp is {mcp_version}, not the pinned {config.MCP_VERSION} (run uv sync --locked)")
    linter = _version(["datacontract", "--version"])
    linter_problem = None if linter == config.LINTER_VERSION else f"datacontract is {linter or 'not on PATH'}, not the pinned {config.LINTER_VERSION}; Part B needs it"
    say(f"PREFLIGHT ok tools Python {py.major}.{py.minor}.{py.micro}, mcp {mcp_version}, datacontract {linter or 'not on PATH'}" + ("" if linter_problem is None else " (Part B will not run)"))

    if not config.SERVED_PATH.is_file():
        raise Stop("asset", f"{config.rel(config.SERVED_PATH)} is missing; run: uv run mm demo-fetch")
    digest = config.sha256_file(config.SERVED_PATH)
    if digest != config.SERVED_SHA256 or config.SERVED_PATH.stat().st_size != config.SERVED_BYTES:
        raise Stop("asset", f"{config.rel(config.SERVED_PATH)} is sha256 {digest[:16]}, not the pinned {config.SERVED_SHA256[:16]}")
    say(f"PREFLIGHT ok asset {config.SERVED_RELEASE} demo.duckdb {config.SERVED_BYTES} bytes, sha256 {digest[:16]}")

    try:
        server = asyncio.run(_server_checks(say))
    except (host.SurfaceDrift, toolschema.SchemaNotCarried) as exc:
        raise Stop("server", str(exc)) from None

    try:
        key = (orclient.get_json("/key", api_key).get("data")) or {}
    except orclient.ORError as err:
        if err.kind == orclient.AUTH:
            raise Stop("key", "OpenRouter refused the key (401); create a new key and enter it again") from None
        if err.kind in (orclient.OFFLINE, orclient.TIMEOUT):
            raise Stop("network", "OpenRouter did not answer; check the connection and run this again") from None
        raise Stop("openrouter", f"the key check failed: {err.message}") from None
    limit, remaining, usage = key.get("limit"), key.get("limit_remaining"), key.get("usage") or 0.0
    if limit is None:
        raise Stop("key-limit", f"the key has no credit limit; set one of at most {config.KEY_LIMIT_MAX_USD:.0f} dollars on it")
    if float(limit) > config.KEY_LIMIT_MAX_USD + 1e-9:
        raise Stop("key-limit", f"the key's credit limit is {float(limit):.2f} dollars; the key says at most {config.KEY_LIMIT_MAX_USD:.0f}")
    say(f"PREFLIGHT ok openrouter reachable; key limit ${float(limit):.2f}, remaining ${float(remaining or 0.0):.2f}, used ${float(usage):.4f}")
    if isinstance(remaining, (int, float)) and float(remaining) < config.SPEND_CAP_USD:
        say(f"PREFLIGHT note the key has ${float(remaining):.2f} left under its limit, less than the ${config.SPEND_CAP_USD:.0f} cap in code; the batch halts on credit when that is spent, and the same line continues it once the limit is raised")
    if ctx.get("key_before") is None:
        ctx["key_before"] = float(usage)

    spent, allowance = ledger_spend(all_journals(ledger))
    spend = Spend(config.SPEND_CAP_USD, spent, allowance)
    run_dir = ledger / "preflight" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    arms_out: dict[str, dict] = {}
    for arm_cfg in config.arms():
        info: dict = {"parts": {}, "required": bool(arm_cfg["required"]), "listed": 0}
        listing_problem = None
        endpoints: list[dict] = []
        try:
            listing = orclient.get_json(f"/models/{arm_cfg['model']}/endpoints", api_key).get("data") or {}
            endpoints = [e for e in (listing.get("endpoints") or []) if isinstance(e, dict)]
        except orclient.ORError as err:
            if err.kind == orclient.AUTH:
                raise Stop("key", "OpenRouter refused the key (401)") from None
            listing_problem = "the model is not listed" if err.kind == orclient.UNAVAILABLE else f"the listing could not be read ({err.kind})"
        info["listed"] = len(endpoints)
        first: list[str] = []
        for part in arm_cfg["parts"]:
            if listing_problem is not None:
                state = {"ready": False, "reason": listing_problem, "pins": [], "tried": [], "candidates": [], "left_out": []}
            elif part == "B" and linter_problem is not None:
                state = {"ready": False, "reason": linter_problem, "pins": [], "tried": [], "candidates": [], "left_out": []}
            else:
                runner = _probe_a if part == "A" else _probe_b

                def probe(pinned_cfg: dict, n: int, runner=runner, part=part) -> tuple[str | None, str | None]:
                    return runner(pinned_cfg, run_dir / f"{pinned_cfg['id']}.{part}.{n:02d}.jsonl", api_key, spend, head, say)

                state = select(arm_cfg, part, endpoints, first, probe, say)
            info["parts"][part] = state
            first = list(state["pins"])
            if state["ready"]:
                say(f"PREFLIGHT ok arm {arm_cfg['id']} part {part} pins: {', '.join(state['pins'])}")
            else:
                say(f"PREFLIGHT NOT READY arm {arm_cfg['id']} part {part}: {state['reason']}")
        info["ready"] = any(p["ready"] for p in info["parts"].values())
        arms_out[arm_cfg["id"]] = info

    blocking = [a["id"] for a in config.arms() if a["required"] and not arms_out[a["id"]]["parts"].get("A", {}).get("ready")]
    not_ready = [f"{arm_id} part {part}" for arm_id, info in arms_out.items() for part, p in info["parts"].items() if not p["ready"]]
    verdict = "STOP" if blocking else ("GREEN" if not not_ready else "GREEN-DEGRADED")
    spent_now, allowance_now = ledger_spend(all_journals(ledger))
    record = {
        "verdict": verdict,
        "ts": utc_now(),
        "head": head,
        "production": config.is_production(),
        "server": server,
        "asset_sha256": digest,
        "key": {"limit": limit, "limit_remaining": remaining, "usage": usage},
        "key_usage_before": ctx["key_before"],
        "arms": arms_out,
        "spend_usd": round(spent_now + allowance_now, 6),
    }
    if blocking:
        first_blocking = blocking[0]
        message = f"{first_blocking} is not ready: {arms_out[first_blocking]['parts']['A']['reason']}"
        _record(ledger, {**record, "step": "required-arm", "message": message})
        say(f"PREFLIGHT-STOP required-arm: {message}")
        return 2
    _record(ledger, record)
    ready = sum(1 for info in arms_out.values() if all(p["ready"] for p in info["parts"].values()))
    units = sum(
        (config.REPEATS_A * len(config.fixtures_a()) if part == "A" else config.REPEATS_B * len(config.fixtures_b()))
        for info in arms_out.values() for part, p in info["parts"].items() if p["ready"]
    )  # fmt: skip
    if verdict == "GREEN":
        say(f"PREFLIGHT-GREEN {ready} of {len(arms_out)} arms ready, {units} units to run; preflight spend ${spent_now + allowance_now:.4f}")
    else:
        say(f"PREFLIGHT-GREEN-DEGRADED {ready} of {len(arms_out)} arms fully ready, {units} units to run; not running: {'; '.join(not_ready)}; preflight spend ${spent_now + allowance_now:.4f}")
    return 0
