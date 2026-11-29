"""Part A: a small host loop between a model and the server on main.

The harness is the host. For each conversation it starts the server over
stdio against the pinned served file (the interpreter that runs this
module, `python -m metricmine.server`; the child is held by its handle and
never looked up by name), reads the server's instructions and its five
tools, and hands the model exactly that: the instructions as the system
message, the tools as function definitions, and one question as the user
message with the fixed answer format (config.USER_SUFFIX).

It then does what a host does and nothing more. A tool call is run through
the MCP session and its text is returned as the tool message. An unknown
tool or arguments that are not a JSON object get the error text a host
would return, and the conversation goes on: those are the model's own
steps, not failures of the instrument, and so is a tool call that outruns
the host's time bound. The loop ends at an assistant message with no tool
call, at the step cap, or at the token cap.

Part A calls are not streamed, so each assistant message arrives whole and
is sent back as the documentation asks (content, tool calls, and any
reasoning the provider returned). Two things differ, on purpose: a tool
call whose arguments do not parse goes back with empty arguments, and a
tool name that is not a legal function name goes back as
invalid_tool_name, so a host that re-reads earlier turns cannot refuse
the request and hide the model's misstep (see _carryable).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from e4 import config, orclient, toolschema
from e4.calls import ArmGone, Caller, ContextExceeded, Halt, ModelStopped, Spend, TechnicalFailure
from e4.journal import Journal, scrub


@dataclass
class Surface:
    name: str
    version: str
    protocol: str
    instructions: str
    tools: list[dict]
    definitions: list[dict]

    @property
    def instructions_sha256(self) -> str:
        return config.sha256_text(self.instructions)

    @property
    def tools_sha256(self) -> str:
        return toolschema.digest(self.definitions)


class SurfaceDrift(RuntimeError):
    """The server did not present the surface the key pins."""


class _Interrupts:
    """Where the stop request that ends the batch now may land.

    A signal's handler runs wherever the main thread happens to be. Inside a conversation
    that is often the event loop's own machinery or one of the server client's tasks, and
    an interrupt raised there is wrapped, swallowed, or printed by code that is not this
    harness's: which one depends on the machine's timing. So the handler raises only while
    this harness's own synchronous code runs (`open`). Anywhere else it leaves a mark
    (`asked`), and the conversation honors the mark at its next step, from its own frame.
    """

    open = True
    asked = False


INTERRUPTS = _Interrupts()


def interrupt_now() -> None:
    """For the batch's signal handler, on the request that ends the batch now."""
    if INTERRUPTS.open:
        raise KeyboardInterrupt
    INTERRUPTS.asked = True


def _honor_interrupt() -> None:
    if INTERRUPTS.asked:
        INTERRUPTS.asked = False
        raise KeyboardInterrupt


async def open_server(stack: AsyncExitStack) -> tuple[ClientSession, Surface]:
    """Start the server on main over stdio against the pinned file."""
    env = {k: v for k, v in os.environ.items() if k not in (config.KEY_ENV, "MM_SERVE_SCOPE", "ANTHROPIC_API_KEY")}
    env["MM_SERVE_DB"] = str(config.SERVED_PATH)
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "metricmine.server"], env=env, cwd=str(config.REPO)
    )
    errlog = stack.enter_context(open(os.devnull, "w"))
    read, write = await stack.enter_async_context(stdio_client(params, errlog=errlog))
    session = await stack.enter_async_context(ClientSession(read, write))
    init = await asyncio.wait_for(session.initialize(), config.SERVER_START_TIMEOUT_S)
    listed = await asyncio.wait_for(session.list_tools(), config.SERVER_START_TIMEOUT_S)
    tools = [
        {"name": t.name, "title": t.title, "description": t.description or "", "inputSchema": t.inputSchema}
        for t in listed.tools
    ]
    surface = Surface(
        name=init.serverInfo.name,
        version=init.serverInfo.version,
        protocol=str(init.protocolVersion),
        instructions=init.instructions or "",
        tools=tools,
        definitions=toolschema.function_definitions(tools),
    )
    return session, surface


def check_surface(surface: Surface) -> None:
    problems = []
    if surface.name != config.SERVER_NAME or surface.version != config.SERVER_VERSION:
        problems.append(f"server {surface.name} {surface.version}")
    if surface.instructions_sha256 != config.INSTRUCTIONS_SHA256:
        problems.append(f"instructions {len(surface.instructions)} characters, sha256 {surface.instructions_sha256[:16]}")
    if tuple(t["name"] for t in surface.tools) != config.TOOL_NAMES:
        problems.append(f"tools {[t['name'] for t in surface.tools]}")
    if problems:
        raise SurfaceDrift("the server is not the surface the key pins: " + "; ".join(problems))


def result_text(result) -> str:
    texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
    if texts:
        return "".join(texts)
    if getattr(result, "structuredContent", None) is not None:
        return json.dumps(result.structuredContent, ensure_ascii=False)
    return ""


async def call_tool(session: ClientSession, name: str, arguments: dict) -> tuple[str, bool]:
    result = await asyncio.wait_for(session.call_tool(name, arguments), config.TOOL_TIMEOUT_S)
    return result_text(result), bool(result.isError)


def request_body(arm_cfg: dict, messages: list[dict], definitions: list[dict]) -> dict:
    return {
        "model": arm_cfg["model"],
        "messages": messages,
        "tools": definitions,
        "max_tokens": config.A_MAX_TOKENS,
        "reasoning": {"effort": config.A_REASONING_EFFORT},
        "provider": orclient.provider_block(arm_cfg),
    }


def _normalize_tool_calls(message: dict, n: int) -> list[dict]:
    """Tool calls with an id and string arguments, as the model made them."""
    calls = []
    for j, tc in enumerate(message.get("tool_calls") or []):
        if not isinstance(tc, dict):
            tc = {}
        fn = dict(tc.get("function") or {}) if isinstance(tc.get("function"), dict) else {}
        args = fn.get("arguments")
        if not isinstance(args, str):
            fn["arguments"] = json.dumps(args if args is not None else {}, ensure_ascii=False)
        fn["name"] = str(fn.get("name") or "")
        calls.append({"id": str(tc.get("id") or f"call_{n}_{j}"), "type": "function", "function": fn})
    return calls


def _carryable(calls: list[dict]) -> list[dict]:
    """The same tool calls as a later request can carry them. A host that serves open weights
    often parses the arguments of earlier turns and refuses the whole request when they are not
    a JSON object, which would hide the model's own misstep behind a refused request. So a call
    whose arguments do not parse goes back with empty arguments, and a name no function can have
    goes back as a placeholder. The call as the model made it stays in the ledger, and the tool
    message still tells the model what was wrong."""
    out = []
    for tc in calls:
        fn = dict(tc["function"])
        try:
            parsed = json.loads(fn["arguments"]) if fn["arguments"].strip() else {}
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            fn["arguments"] = "{}"
        if not toolschema._NAME.match(fn["name"]):
            fn["name"] = "invalid_tool_name"
        out.append({**tc, "function": fn})
    return out


def _public(text: str) -> str:
    """Tool text as the model and the ledger get it: this machine's own prefixes replaced. A
    query can ask the engine where its file is, and that answer names the account."""
    for prefix, label in ((str(config.REPO), "<repo>"), (str(Path.home()), "<home>")):
        if prefix and prefix != "/":
            text = text.replace(prefix, label)
    return text


async def _run_tool(session: ClientSession, name: str, raw_arguments: str) -> dict:
    started = time.monotonic()
    if name not in config.TOOL_NAMES:
        content = f"Error: unknown tool {name!r}. The tools are: {', '.join(config.TOOL_NAMES)}."
        return {"content": content, "is_error": True, "host_error": "unknown_tool", "elapsed_s": 0.0}
    try:
        arguments = json.loads(raw_arguments) if raw_arguments.strip() else {}
    except ValueError as exc:
        content = f"Error: the arguments for {name} are not valid JSON ({exc.msg} at position {exc.pos})."
        return {"content": content, "is_error": True, "host_error": "bad_arguments", "elapsed_s": 0.0}
    if not isinstance(arguments, dict):
        content = f"Error: the arguments for {name} must be a JSON object."
        return {"content": content, "is_error": True, "host_error": "bad_arguments", "elapsed_s": 0.0}
    try:
        text, is_error = await call_tool(session, name, arguments)
    except asyncio.TimeoutError:
        # The server puts no time bound on a query, so a call that outruns the host's bound is
        # the model's own step (a runaway query), answered the way a host answers it. The
        # caller starts a fresh server, because the old one is still busy with that query.
        content = f"Error: {name} did not finish within {int(config.TOOL_TIMEOUT_S)} seconds and was abandoned."
        return {"content": content, "is_error": True, "host_error": "tool_timeout", "elapsed_s": round(time.monotonic() - started, 3)}
    except Exception as exc:  # the session or the server process failed: the instrument, not the model
        raise TechnicalFailure("tool_transport", f"{name}: {type(exc).__name__}") from None
    return {"content": _public(text), "is_error": is_error, "host_error": None, "elapsed_s": round(time.monotonic() - started, 3)}


def _tool_row(journal: Journal, n: int, j: int) -> dict | None:
    for row in journal.rows:
        if row["e"] == "tool" and row.get("n") == n and row.get("j") == j:
            return row
    return None


def summarize(journal: Journal) -> dict:
    """The unit's counters, read from its own rows."""
    results = journal.events("result")
    tools = journal.events("tool")
    usage = [r.get("usage") or {} for r in results]
    prompt = [u.get("prompt_tokens") or 0 for u in usage]
    completion = [u.get("completion_tokens") or 0 for u in usage]
    reasoning = [((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0) for u in usage]
    by_tool: dict[str, int] = {}
    for t in tools:
        by_tool[t["name"]] = by_tool.get(t["name"], 0) + 1
    return {
        "calls": len(results),
        "errors": len(journal.events("error")),
        "lost": len(journal.events("lost")),
        "tool_calls": by_tool,
        "prompt_tokens": sum(prompt),
        "completion_tokens": sum(completion),
        "reasoning_tokens": sum(reasoning),
        "max_prompt_tokens": max(prompt, default=0),
        "cost_usd": round(sum(float(r.get("cost") or 0.0) for r in results), 8),
        "providers": sorted({str(r.get("provider")) for r in results if r.get("provider")}),
        "models": sorted({str(r.get("model")) for r in results if r.get("model")}),
        "call_seconds": round(sum(float(r.get("elapsed_s") or 0.0) for r in results), 3),
    }


async def converse(
    uid: str,
    attempt: int,
    arm_cfg: dict,
    fixture: dict,
    journal: Journal,
    api_key: str,
    spend: Spend,
    *,
    head: str,
    notify: Callable[[str], None] = lambda line: None,
    sleep: Callable[[float], None] = time.sleep,
    deadline_s: float | None = None,
    max_tries: int | None = None,
) -> dict:
    """Run, or pick up again, one conversation. Returns its unit_end row.

    Halt, ArmGone, and an interrupt pass through with no unit_end written,
    so the unit stays open and the next run picks it up from its journal.
    They are carried out of the server's context by hand, so the context's
    own task group never wraps them. A unit picked up again keeps the routing
    its first row recorded, so every replayed request is the one that was
    sent.
    """
    if journal.ended:
        return journal.ended
    end: dict | None = None
    stop: BaseException | None = None
    try:
        async with AsyncExitStack() as stack:
            try:
                end = await _body(stack, uid, attempt, arm_cfg, fixture, journal, api_key, spend, head, notify, sleep, deadline_s, max_tries)
            except (Halt, ArmGone, KeyboardInterrupt) as exc:
                stop = exc  # raised again below, once the server is closed
    except Exception as exc:  # the body failed in a way no rule names, or the server's teardown did
        if end is None and stop is None:
            if journal.first("unit_start") is None:
                journal.append("unit_start", unit=uid, attempt=attempt, part="A", arm=arm_cfg["id"], fixture=fixture["id"], head=head)
            end = journal.append(
                "unit_end", status="technical_failure", cls="harness_error", message=scrub(f"{type(exc).__name__}: {exc}"), **summarize(journal)
            )
    if stop is not None:
        raise stop
    if end is None:
        # The conversation was cancelled under us, and the server's own task group took the
        # cancellation in. The batch's stop handler no longer causes this (see INTERRUPTS);
        # the rule stays for any other canceller. The unit stays open.
        raise asyncio.CancelledError()
    return end


def recorded_routing(journal: Journal, arm_cfg: dict) -> dict:
    """The arm as this unit's first row routed it, when it has one."""
    start = journal.first("unit_start") or {}
    order = (start.get("provider") or {}).get("order")
    return config.pinned(arm_cfg, order) if order else arm_cfg


async def _body(stack, uid, attempt, arm_cfg, fixture, journal, api_key, spend, head, notify, sleep, deadline_s=None, max_tries=None) -> dict:
    servers = await stack.enter_async_context(AsyncExitStack())  # the server's own stack, so it can be started again
    try:
        session, surface = await open_server(servers)
        check_surface(surface)
    except (SurfaceDrift, toolschema.SchemaNotCarried, OSError, asyncio.TimeoutError) as exc:
        if journal.first("unit_start") is None:
            journal.append("unit_start", unit=uid, attempt=attempt, part="A", arm=arm_cfg["id"], fixture=fixture["id"], head=head)
        return journal.append("unit_end", status="technical_failure", cls="server_start", message=scrub(exc), **summarize(journal))
    _honor_interrupt()  # a request that arrived while the server was starting
    user = fixture["question"] + config.USER_SUFFIX
    if journal.first("unit_start") is None:
        journal.append(
            "unit_start",
            unit=uid,
            attempt=attempt,
            part="A",
            arm=arm_cfg["id"],
            fixture=fixture["id"],
            head=head,
            model=arm_cfg["model"],
            provider=orclient.provider_block(arm_cfg),
            reasoning={"effort": config.A_REASONING_EFFORT},
            max_tokens=config.A_MAX_TOKENS,
            sampling="provider defaults; no temperature, top_p, or seed is sent",
            stream=False,
            system_sha256=surface.instructions_sha256,
            tools_sha256=surface.tools_sha256,
            server={"name": surface.name, "version": surface.version, "protocol": surface.protocol},
            user=user,
        )
    close_lost(journal, spend)
    arm_cfg = recorded_routing(journal, arm_cfg)
    caller = Caller(
        journal, uid, attempt, arm_cfg, api_key, spend,
        stream=False, deadline_s=deadline_s or config.A_CALL_DEADLINE_S, notify=notify, sleep=sleep, max_tries=max_tries,
    )  # fmt: skip
    messages: list[dict] = [{"role": "system", "content": surface.instructions}, {"role": "user", "content": user}]
    tokens = 0
    try:
        for n in range(1, config.A_STEP_CAP + 1):
            body = request_body(arm_cfg, messages, surface.definitions)
            # The model call runs here, in the loop's own thread, on purpose: the server is idle
            # while the model answers, and with no worker thread an interrupt leaves nothing
            # running behind the batch's back. It is also the one place in a conversation where
            # an interrupt may be raised as it arrives: this is the harness's own blocking code.
            prior = INTERRUPTS.open
            INTERRUPTS.open = True
            try:
                _honor_interrupt()  # a mark left since the last step: honored before the call leaves
                row = caller.call(n, body, config.A_MAX_TOKENS)
            finally:
                INTERRUPTS.open = prior
            _honor_interrupt()
            message = dict(row.get("message") or {})
            calls = _normalize_tool_calls(message, n)
            messages.append(orclient.echo_message({**message, "tool_calls": _carryable(calls)}))
            usage = row.get("usage") or {}
            tokens += (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0)
            if not calls:
                return journal.append(
                    "unit_end",
                    status="answered",
                    finish_reason=row.get("finish_reason"),
                    final_text=orclient.text_of(message.get("content")),
                    **summarize(journal),
                )
            for j, tc in enumerate(calls):
                done = _tool_row(journal, n, j)
                if done is None:
                    outcome = await _run_tool(session, tc["function"]["name"], tc["function"]["arguments"])
                    if outcome["host_error"] == "tool_timeout":
                        try:
                            await servers.aclose()
                            session, _again = await open_server(servers)
                        except Exception as exc:
                            raise TechnicalFailure("server_start", f"after a tool timeout: {type(exc).__name__}") from None
                    done = journal.append(
                        "tool",
                        n=n,
                        j=j,
                        tool_call_id=tc["id"],
                        name=tc["function"]["name"],
                        arguments=tc["function"]["arguments"],
                        **outcome,
                    )
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": done["content"]})
                _honor_interrupt()  # a request that arrived during the tool call: its row is written
            if tokens > config.A_TOKEN_CAP:
                return journal.append("unit_end", status="token_cap", final_text="", **summarize(journal))
        return journal.append("unit_end", status="step_cap", final_text="", **summarize(journal))
    except ContextExceeded as exc:
        return journal.append("unit_end", status="context_exceeded", final_text="", message=scrub(exc), **summarize(journal))
    except ModelStopped as exc:
        return journal.append("unit_end", status=exc.reason, final_text="", message=scrub(exc.message), **summarize(journal))
    except TechnicalFailure as exc:
        return journal.append("unit_end", status="technical_failure", cls=exc.cls, message=scrub(exc.message), **summarize(journal))


def close_lost(journal: Journal, spend: Spend | None = None) -> int:
    """An intent with no outcome is a call a kill cut. Record it as lost,
    holding the call's ceiling against the spend bound: its bill is unknown."""
    closed = 0
    for row in list(journal.rows):
        if row["e"] == "intent" and journal.outcome_of(row["call"]) is None:
            allowance = float(row.get("ceiling_usd") or 0.0)
            journal.append(
                "lost",
                call=row["call"],
                n=row["n"],
                allowance=allowance,
                note="no outcome row; the process ended while this call was in flight",
            )
            if spend is not None:
                spend.allow(allowance)
            closed += 1
    return closed


def run_unit(
    uid, attempt, arm_cfg, fixture, journal, api_key, spend, *, head, notify=lambda line: None, sleep=time.sleep, deadline_s=None, max_tries=None
) -> dict:
    INTERRUPTS.open, INTERRUPTS.asked = False, False
    try:
        end = asyncio.run(
            converse(uid, attempt, arm_cfg, fixture, journal, api_key, spend, head=head, notify=notify, sleep=sleep, deadline_s=deadline_s, max_tries=max_tries)
        )
    finally:
        INTERRUPTS.open = True
    _honor_interrupt()  # a request that arrived while the server was closing: the unit has its row
    return end
