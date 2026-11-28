"""Part B: head's proposers, run through an adapter, unchanged.

Each unit is one ordinary proposer run on main: `harness.run_proposer`
with head's prompt, head's proposal schema, head's validators and
renderer, the same effort and output cap (config/default.yaml), and the
same bounded repair turns. Two things differ, both outside src/:

- the client. The harness takes an injected client (the eval lane's own
  seam). This one sends each call to OpenRouter's chat completions route
  as a streamed structured-output request and hands the answer back in
  the shape the harness reads. The key says why this route was chosen.
- the model resolution. The proposers' allow-list (D-34) names Claude
  models only, by decision. The experiment adds its arm's model to the
  list in this process alone; nothing on disk changes and nothing here
  graduates.

A run that the process dies in is replayed, never repeated: the adapter
returns every recorded answer from the unit's journal and sends only the
calls that have none, and the run's clock is the unit's own first stamp,
so the harness writes into the same outbox folder.

The fixtures are E3's fourteen (the key, Section 4). The amend fixture
amends the contract as it stood at 1.2.0, kept under e4/fixtures/.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Callable

from e4 import config, orclient
from e4.calls import Caller, ContextExceeded, ModelStopped, Spend, TechnicalFailure
from e4.host import close_lost, recorded_routing, summarize
from e4.journal import Journal, scrub

EVIDENCE_FILES = ("record.json", "proposal.json", "raw_response.txt", "draft.odcs.yaml")
EMPTY_TURN = "(the previous attempt produced no output)"


def _head():
    """Head's proposer modules, imported on first use."""
    from metricmine.agents import harness, mapping_proposer, models, render, silver_proposer
    from metricmine.agents.render import render_amend
    from metricmine.agents.validate import validate_amend

    return SimpleNamespace(
        harness=harness, mapping_proposer=mapping_proposer, models=models, render=render,
        silver_proposer=silver_proposer, render_amend=render_amend, validate_amend=validate_amend,
    )  # fmt: skip


def allow_model(arm_cfg: dict) -> None:
    """Add the arm's model to the proposers' allow-list, in this process only."""
    models = _head().models
    if arm_cfg["model"] not in models.MODELS:
        models.MODELS = MappingProxyType(
            {**models.MODELS, arm_cfg["model"]: models.Rates(arm_cfg["price_in"], arm_cfg["price_out"])}
        )


def build_run(fixture: dict) -> tuple[object, dict]:
    """The spec and the run_proposer arguments for one fixture, at head's
    prompts with no context and no skeleton (E3's baseline arms)."""
    h = _head()
    repo = config.REPO
    stance = fixture["stance"]
    kwargs: dict = {"profile": str(repo / fixture["profile"])}
    if stance == "cleanup":
        spec = h.silver_proposer.build_spec(repo, source=fixture.get("source"), target=fixture.get("target"))
    elif stance == "propose":
        spec = h.mapping_proposer.build_spec(repo, table=fixture.get("table"), target=fixture.get("target"))
    elif stance == "describe":
        spec = h.silver_proposer.build_describe_spec(repo, fixture["table"])
    elif stance == "amend":
        import yaml

        committed_path = repo / fixture["committed"]
        committed_bytes = committed_path.read_bytes()
        committed = yaml.safe_load(committed_bytes.decode("utf-8"))
        base, _current, _current_bytes = h.silver_proposer.build_amend_spec(repo, fixture["table"])
        spec = dataclasses.replace(
            base,
            render=lambda proposal, provenance, version: h.render_amend(committed, proposal, provenance, version),
            validate=lambda proposal, profile: h.validate_amend(proposal, profile, committed, allow_relaxation=False),
        )
        bound = h.harness.GovernedInput(
            kind="committed_contract",
            path=str(committed_path),
            content_hash=h.render.canonical_contract_bytes(committed_bytes),
            schema_version=str(committed.get("version", "")),
        )
        kwargs["extra_inputs"] = [(bound, committed_bytes.decode("utf-8"))]
        kwargs["intent"] = fixture["intent"].strip()
        kwargs["provenance_extras"] = {"amendsContract": h.render.amends_contract_stamp(committed, committed_bytes)}
    else:
        raise config.ConfigError(f"fixture {fixture['id']!r} declares an unknown stance {stance!r}")
    return spec, kwargs


class AdapterClient:
    """What `run_proposer` calls as `client.messages.create(...)`."""

    def __init__(self, caller: Caller, arm_cfg: dict) -> None:
        self.caller = caller
        self.arm = arm_cfg
        self.messages = self
        self.n = 0

    def create(self, *, model, max_tokens, system, messages, output_config, **_ignored):
        self.n += 1
        wire = [{"role": "system", "content": system}]
        for m in messages:
            content = m["content"]
            if m["role"] == "assistant" and not str(content or "").strip():
                content = EMPTY_TURN  # some providers refuse an empty message; the repair turn still names the errors
            wire.append({"role": m["role"], "content": content})
        body = {
            "model": self.arm["model"],
            "messages": wire,
            "max_tokens": max_tokens,
            "reasoning": {"effort": output_config["effort"]},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "proposal", "strict": True, "schema": output_config["format"]["schema"]},
            },
            "provider": orclient.provider_block(self.arm),
        }
        try:
            row = self.caller.call(self.n, body, max_tokens)
        except ModelStopped as stopped:
            # The provider reported the model's own stop as an error. The harness reads it as it
            # reads any answer that did not end its turn: an incomplete proposal.
            reason = "max_tokens" if stopped.reason == orclient.OUTPUT_CAP else "refusal"
            return SimpleNamespace(
                id=None, stop_reason=reason, usage=SimpleNamespace(input_tokens=0, output_tokens=0), content=[SimpleNamespace(type="text", text="")]
            )
        usage = row.get("usage") or {}
        finish = row.get("finish_reason")
        stop_reason = {"stop": "end_turn", "length": "max_tokens"}.get(finish, str(finish))
        text = orclient.text_of((row.get("message") or {}).get("content"))
        return SimpleNamespace(
            id=row.get("id"),
            stop_reason=stop_reason,
            usage=SimpleNamespace(input_tokens=usage.get("prompt_tokens") or 0, output_tokens=usage.get("completion_tokens") or 0),
            content=[SimpleNamespace(type="text", text=text)],
        )


def bounded_lint(path: Path) -> tuple[bool, str]:
    """Head's lint step (`datacontract lint <draft>`), with a time bound and in a session of its
    own, so a key pressed in the terminal never reaches it and reads as the model's error. A
    linter that cannot run or does not finish is the instrument's failure, never a lint result."""
    try:
        proc = subprocess.run(
            ["datacontract", "lint", str(path)], capture_output=True, text=True, stdin=subprocess.DEVNULL,
            timeout=config.LINT_TIMEOUT_S, start_new_session=True,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise TechnicalFailure("linter", "the contract linter did not finish in time") from None
    except OSError as exc:
        raise TechnicalFailure("linter", f"the contract linter could not run ({type(exc).__name__})") from None
    return proc.returncode == 0, proc.stdout + proc.stderr


def relativize(node):
    """Evidence as a public ledger may carry it: no worktree or home prefix."""
    if isinstance(node, dict):
        return {k: relativize(v) for k, v in node.items()}
    if isinstance(node, list):
        return [relativize(v) for v in node]
    if isinstance(node, str):
        out = node.replace(str(config.REPO) + "/", "").replace(str(config.REPO), ".")
        home = str(Path.home())
        return out.replace(home, "<home>") if home != "/" else out
    return node


def _evidence_path(journal: Journal) -> Path:
    name = journal.path.name[: -len(".jsonl")]
    return journal.path.parent / f"{name}.evidence"


def copy_evidence(run_dir: Path, dest: Path) -> list[str]:
    """The run's record, proposal or raw answer, and draft, made portable."""
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in EVIDENCE_FILES:
        src = Path(run_dir) / name
        if not src.exists():
            continue
        if name.endswith(".json"):
            data = relativize(json.loads(src.read_text(encoding="utf-8")))
            (dest / name).write_bytes((json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
        else:
            (dest / name).write_bytes(relativize(src.read_text(encoding="utf-8")).encode("utf-8"))
        copied.append(name)
    return copied


def run_unit(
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
    lint_runner=None,
) -> dict:
    """Run, or replay and finish, one proposer run. Returns its unit_end row.

    Halt and ArmGone pass through with no unit_end written.
    """
    if journal.ended:
        return journal.ended
    h = _head()
    allow_model(arm_cfg)
    cfg = h.harness.load_agents_config(config.REPO)
    start = journal.first("unit_start")
    if start is None:
        start = journal.append(
            "unit_start",
            unit=uid,
            attempt=attempt,
            part="B",
            arm=arm_cfg["id"],
            fixture=fixture["id"],
            head=head,
            model=arm_cfg["model"],
            provider=orclient.provider_block(arm_cfg),
            reasoning={"effort": cfg["effort"]},
            max_tokens=cfg["max_tokens"],
            max_retries=cfg["max_retries"],
            sampling="provider defaults; no temperature, top_p, or seed is sent",
            stream=True,
            response_format="json_schema, strict, head's proposal schema as the harness strips it",
        )
    close_lost(journal, spend)
    arm_cfg = recorded_routing(journal, arm_cfg)
    caller = Caller(
        journal, uid, attempt, arm_cfg, api_key, spend,
        stream=True, deadline_s=config.B_CALL_DEADLINE_S, idle_s=config.B_IDLE_S, notify=notify, sleep=sleep,
    )  # fmt: skip
    now = datetime.fromisoformat(start["ts"])
    report: dict = {}
    try:
        spec, kwargs = build_run(fixture)
        with contextlib.redirect_stderr(io.StringIO()):
            code = h.harness.run_proposer(
                spec, config.REPO, model_flag=arm_cfg["model"], client=AdapterClient(caller, arm_cfg),
                lint_runner=lint_runner or bounded_lint, now=now, report=report, quiet=True, **kwargs,
            )  # fmt: skip
    except ContextExceeded as exc:
        return journal.append("unit_end", status="context_exceeded", message=scrub(exc), **summarize(journal))
    except TechnicalFailure as exc:
        return journal.append("unit_end", status="technical_failure", cls=exc.cls, message=scrub(exc.message), **summarize(journal))
    record = report.get("record")
    if record is None:
        # run_proposer refused before any call: a precondition of the instrument, not a model's result.
        return journal.append(
            "unit_end", status="technical_failure", cls="precondition", message=f"run_proposer exited {code} before any call", **summarize(journal)
        )
    dest = _evidence_path(journal)
    if dest.exists():
        shutil.rmtree(dest)
    copied = copy_evidence(Path(report["run_dir"]), dest)
    log = record["validation"].get("attempt_log") or []
    first = log[0] if log else {}
    return journal.append(
        "unit_end",
        status="completed",
        exit=code,
        disposition=record["disposition"],
        attempts=record["validation"]["attempts"],
        first_attempt={
            "stop_reason": first.get("stop_reason"),
            "schema_pass": bool(first.get("schema_pass")),
            "groundedness_pass": bool(first.get("groundedness_pass")),
            "completeness_pass": bool(first.get("completeness_pass")),
            "lint_pass": bool(first.get("lint_pass")),
            "errors": len(first.get("errors") or []),
        },
        stance=record["stance"],
        prompt_version=record["prompt_version"],
        evidence=config.rel(dest) if config.REPO in dest.resolve().parents else dest.name,
        evidence_files=copied,
        **summarize(journal),
    )
