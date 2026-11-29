"""One live call, journaled, retried within bounds, and replayable.

The rule every unit rests on: an `intent` row is written before a request
leaves, and exactly one outcome row follows it. A re-run that finds a
`result` row for a call returns it and sends nothing, so a live call that
wrote a row is never repeated. A failed attempt is an `error` row; the
stops below decide what it means:

- the key refused, or its limit or the balance spent: the batch halts;
- the model or its pins gone on every try of a call: that arm and part
  is unavailable and the batch goes on;
- the conversation outgrew the model's context, or the provider reported
  the model's own stop (the output cap, a refusal) as an error: a result,
  not a failure;
- a malformed-request refusal: a technical failure, no retry;
- 429, 5xx, a timeout, a cut stream, an empty answer: a bounded number of
  tries with waits between them, then a technical failure;
- no network at all: the batch waits and tries again, and the tries a
  dead network used are not counted against the arm.

Spend is bounded before every request: the ledger's own total, raised to
the key's reported usage when that is higher, plus the ceiling of the
call about to leave, must stay under the cap.
"""

from __future__ import annotations

import time
from typing import Callable

from e4 import config, orclient
from e4.journal import Journal


class Halt(Exception):
    """The batch stops here. `kind` is auth, credit, spend, or offline."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class ArmGone(Exception):
    """The arm cannot be reached as pinned. The batch goes on without it."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class TechnicalFailure(Exception):
    """The unit ends without a result: never scored, eligible for one more run."""

    def __init__(self, cls: str, message: str) -> None:
        super().__init__(message)
        self.cls = cls
        self.message = message


class ContextExceeded(Exception):
    """The model refused the conversation as longer than its context: a result."""


class ModelStopped(Exception):
    """The provider reported the model's own stop as an error (the output cap, a refusal): a
    result. `reason` is output_cap or refused."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class Spend:
    """The spend bound. Ledger-based, lifted to the key's own usage when higher."""

    def __init__(self, cap: float = config.SPEND_CAP_USD, spent: float = 0.0, allowance: float = 0.0) -> None:
        self.cap = cap
        self.spent = spent
        self.allowance = allowance
        self.key_delta: float | None = None
        self.calls_since_check = 0

    def add(self, cost: float) -> None:
        self.spent += max(cost, 0.0)

    def allow(self, amount: float) -> None:
        self.allowance += max(amount, 0.0)

    def effective(self) -> float:
        return max(self.spent + self.allowance, self.key_delta or 0.0)

    def guard(self, ceiling: float) -> None:
        if self.effective() + ceiling > self.cap:
            raise Halt(
                "spend",
                f"spend {self.effective():.4f} plus the next call's ceiling {ceiling:.4f} would pass the cap {self.cap:.2f}",
            )


def online(api_key: str) -> bool:
    """Is OpenRouter answering this key right now? Halts on a refused key."""
    try:
        orclient.get_json("/key", api_key, timeout=15.0)
    except orclient.ORError as err:
        if err.kind == orclient.AUTH:
            raise Halt("auth", "the API key was refused (401)") from None
        return False
    except Exception:  # whatever else went wrong while asking, the answer is "not now"
        return False
    return True


def wait_until_online(api_key: str, notify: Callable[[str], None], sleep: Callable[[float], None] = time.sleep) -> float:
    """Block until OpenRouter answers. Returns the seconds waited; halts at the bound."""
    waited = 0.0
    step = 0
    while True:
        pause = config.OFFLINE_WAITS_S[min(step, len(config.OFFLINE_WAITS_S) - 1)]
        if waited + pause > config.OFFLINE_MAX_S:
            raise Halt("offline", f"no network for {int(waited)} seconds; run the same line again when it is back")
        notify(f"E4-WAIT offline; next check in {int(pause)} seconds")
        sleep(config.scaled(pause))
        waited += pause
        step += 1
        if online(api_key):
            notify(f"E4-ONLINE after {int(waited)} seconds")
            return waited


def _estimate_prompt_tokens(body: dict) -> int:
    # Three characters a token is a ceiling for these payloads (JSON and English).
    return len(config.canonical_json({k: body.get(k) for k in ("messages", "tools", "response_format")})) // 3 + 64


class Caller:
    """The unit's calls: journal, replay, bounded tries, the stops."""

    def __init__(
        self,
        journal: Journal,
        unit: str,
        attempt: int,
        arm_cfg: dict,
        api_key: str,
        spend: Spend,
        *,
        stream: bool,
        deadline_s: float,
        idle_s: float | None = None,
        notify: Callable[[str], None] = lambda line: None,
        sleep: Callable[[float], None] = time.sleep,
        max_tries: int | None = None,
    ) -> None:
        self.max_tries = config.MAX_TRIES if max_tries is None else max_tries
        self.journal = journal
        self.unit = unit
        self.attempt = attempt
        self.arm = arm_cfg
        self.api_key = api_key
        self.spend = spend
        self.stream = stream
        self.deadline_s = deadline_s
        self.idle_s = idle_s
        self.notify = notify
        self.sleep = sleep

    def recorded(self, n: int) -> dict | None:
        for row in self.journal.rows:
            if row["e"] == "result" and row.get("n") == n:
                return row
        return None

    def call(self, n: int, body: dict, max_tokens: int) -> dict:
        digest = config.sha256_text(config.canonical_json(body))
        done = self.recorded(n)
        if done is not None:
            if done.get("request_sha256") != digest:
                raise TechnicalFailure("replay_mismatch", f"call {n} was recorded for a different request")
            return done
        prior = [r for r in self.journal.rows if r.get("n") == n and r["e"] in ("error", "lost")]
        for row in prior:
            # The model's own stop was this call's outcome. A run picked up again reads it from
            # the row and never asks again.
            if row.get("class") == orclient.CONTEXT:
                raise ContextExceeded(row.get("message", ""))
            if row.get("class") in (orclient.OUTPUT_CAP, orclient.REFUSED):
                raise ModelStopped(row["class"], row.get("message", ""))
        attempt_no = len(prior)
        counted_rows = [r for r in prior if r["e"] == "error" and r.get("counted", True)]
        counted = len(counted_rows)
        gone = sum(1 for r in counted_rows if r.get("class") == orclient.UNAVAILABLE)
        timeouts = sum(1 for r in counted_rows if r.get("class") == orclient.TIMEOUT)
        ceiling = config.max_call_cost(self.arm, _estimate_prompt_tokens(body), max_tokens)
        while True:
            if counted >= self.max_tries or timeouts >= config.MAX_TIMEOUTS:
                last = prior[-1] if prior else {}
                if counted and gone == counted:
                    raise ArmGone("unavailable", str(last.get("message", "")))  # every try said the pins are gone
                cls = "timeouts" if timeouts >= config.MAX_TIMEOUTS else "retries_exhausted"
                marks = ", ".join(str(last[k]) for k in ("http", "detail", "limit_source") if last.get(k))
                raise TechnicalFailure(cls, f"{counted} tries failed; last: {last.get('class')}{f' ({marks})' if marks else ''} {last.get('message', '')}")
            self.spend.guard(ceiling)
            attempt_no += 1
            call_id = f"{self.unit}#a{self.attempt}/c{n:02d}/t{attempt_no}"
            self.journal.append("intent", call=call_id, n=n, request_sha256=digest, ceiling_usd=round(ceiling, 6))
            started = time.monotonic()
            try:
                res = orclient.chat(
                    body,
                    api_key=self.api_key,
                    call_id=call_id,
                    stream=self.stream,
                    deadline_s=self.deadline_s,
                    idle_s=self.idle_s,
                )
            except Exception as exc:  # the client itself tripped on a shape no rule names: a failed try, never a lost row
                if not isinstance(exc, orclient.ORError):
                    exc = orclient.ORError(orclient.RETRYABLE, f"client fault: {type(exc).__name__}", http=200, detail="client_fault")
                err = exc
                elapsed = round(time.monotonic() - started, 3)
                row = {"call": call_id, "n": n, "elapsed_s": elapsed, **err.as_row()}
                billed = (err.usage or {}).get("cost")
                if isinstance(billed, (int, float)):
                    row["cost"] = float(billed)
                elif err.kind in (orclient.TIMEOUT, orclient.OUTPUT_CAP, orclient.REFUSED) or err.http == 200:
                    # The request reached a provider and its bill is unknown: hold the ceiling.
                    row["allowance"] = round(ceiling, 6)
                counted_now = True
                halt: Halt | None = None
                if err.kind in (orclient.OFFLINE, orclient.TIMEOUT):
                    try:
                        counted_now = online(self.api_key)
                    except Halt as stop:
                        counted_now, halt = False, stop
                row["counted"] = counted_now
                self.journal.append("error", **row)
                if halt is not None:
                    raise halt
                prior.append(row | {"e": "error"})
                if "cost" in row:
                    self.spend.add(row["cost"])
                if "allowance" in row:
                    self.spend.allow(row["allowance"])
                self._after_error(err)
                if counted_now:
                    counted += 1
                    gone += err.kind == orclient.UNAVAILABLE
                    timeouts += err.kind == orclient.TIMEOUT
                    if counted < self.max_tries and timeouts < config.MAX_TIMEOUTS:  # no wait after the last try
                        wait = err.retry_after if err.retry_after else config.BACKOFF_S[min(counted - 1, len(config.BACKOFF_S) - 1)]
                        self.sleep(config.scaled(min(wait, config.RETRY_AFTER_MAX_S)))
                else:
                    wait_until_online(self.api_key, self.notify, self.sleep)
                continue
            usage = res.get("usage") or {}
            cost = res.get("cost")
            estimated = False
            if cost is None:
                estimated = True
                if usage.get("prompt_tokens") is not None:
                    cost = config.max_call_cost(self.arm, usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0)
                else:
                    cost = ceiling
            row = self.journal.append(
                "result",
                call=call_id,
                n=n,
                request_sha256=digest,
                http=res["http"],
                id=res.get("id"),
                model=res.get("model"),
                provider=res.get("provider"),
                finish_reason=res.get("finish_reason"),
                native_finish_reason=res.get("native_finish_reason"),
                message=res.get("message"),
                usage=usage or None,
                cost=round(float(cost), 8),
                cost_estimated=estimated,
                metadata=orclient.brief_metadata(res.get("metadata")),
                elapsed_s=res.get("elapsed_s"),
            )
            self.spend.add(float(cost))
            self.spend.calls_since_check += 1
            return row

    def _after_error(self, err: orclient.ORError) -> None:
        kind = err.kind
        if kind == orclient.AUTH:
            raise Halt("auth", "the API key was refused (401)")
        if kind == orclient.CREDIT:
            source = err.limit_source or "credits"
            raise Halt("credit", f"credit is spent ({source}): {err.message}")
        if kind == orclient.DATA_POLICY:
            raise ArmGone("data_policy", err.message)
        if kind == orclient.CONTEXT:
            raise ContextExceeded(err.message)
        if kind in (orclient.OUTPUT_CAP, orclient.REFUSED):
            raise ModelStopped(kind, err.message)
        if kind == orclient.INVALID:
            raise TechnicalFailure("invalid_request", f"HTTP {err.http}: {err.message}")


def ledger_spend(journals: list[Journal]) -> tuple[float, float]:
    """(costs recorded, allowances held) over a set of journals."""
    spent = allowance = 0.0
    for journal in journals:
        for row in journal.rows:
            if row["e"] in ("result", "error") and isinstance(row.get("cost"), (int, float)):
                spent += float(row["cost"])
            if row["e"] in ("error", "lost") and isinstance(row.get("allowance"), (int, float)):
                allowance += float(row["allowance"])
    return spent, allowance
