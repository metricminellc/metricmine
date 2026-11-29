# E4's instruments

The instruments of experiment E4: open-weight models, reached through
OpenRouter, measured against the MetricMine server and proposers on main.
Part A puts a model in the consumer's seat, as the host model that calls
the five tools and answers. Part B runs the same models as proposers on
E3's fourteen fixtures. The rule for every score is the key,
`docs/experiments/e4/KEY.md`, committed before run one.

This folder lives on the branch `experiment/e4-open-weight-hosts` and
nowhere else. It is an experiments-lane record (CLAUDE.md rule 19):
nothing here binds, nothing under `src/`, `tests/`, `contracts/`, or
`meaning/` changes, and no dependency is added.

## What is here

| File | What it is |
|---|---|
| `config.py` | The key's values as code. |
| `arms.json` | The arms: each model, and the rule for which of its endpoints may be pinned. |
| `fixtures_a.json` | Part A's fourteen questions, each with its oracle and expected value. |
| `fixtures_b.json` | Part B's fourteen fixtures, each with E3's sonnet-5 baseline block. |
| `fixtures/` | The one contract Part B's amend fixture amends, as it stood at 1.2.0. |
| `orclient.py` | One HTTP attempt against OpenRouter, classified. Standard library only. |
| `calls.py` | One live call: journaled, retried within bounds, replayable, under the spend cap. |
| `journal.py` | The ledger: one append-only journal per unit, and the batch's lock. |
| `toolschema.py` | The server's five tools as function definitions, or a refusal. |
| `host.py` | Part A: the host loop between a model and the server over stdio. |
| `oracle.py` | Part A's expected values, derived through the server. |
| `proposer.py` | Part B: head's proposers through an adapter, unchanged. |
| `schedule.py` | The batch's order: every unit once, in a seeded interleaving. |
| `preflight.py` | Every check before anything is spent, and the pins. |
| `batch.py` | The unattended batch, with its stops in code. |
| `status.py` | Where the batch stands, read from the ledger. |
| `screen.py` | The screen every ledger file passes before the public branch. |
| `score.py` | The deterministic scorer. |
| `summary.py` | `scores.json` and `scores.md`, rendered from the ledger. |
| `derive_baseline.py` | Part B's baseline blocks, computed again from E3's ledger. |
| `selftest.py` | The instruments' own tests, run on the machine that runs the batch. |
| `stub/` | A stand-in for OpenRouter, for the tests. It never runs in a batch. |
| `tests/` | The instruments' tests. They sit outside the repository's unit lane. |
| `ledger/` | Written by a run: the preflight's record, the journals, the scores. |

## How a run goes

Every command runs from the repository root, through `uv run`, on this
branch with the instruments committed. The API key is read from the
environment variable `OPENROUTER_API_KEY` and is never printed, logged,
or written.

```text
uv run mm demo-fetch            the pinned served file
uv run python -m e4 selftest    the instruments' own tests, against a stand-in
uv run python -m e4 preflight   every check, and the pins, before the batch
uv run python -m e4 batch       the batch; the same line continues it
uv run python -m e4 status      where it stands (safe beside a running batch)
uv run python -m e4 screen      every ledger file, before the public branch
uv run python -m e4 summary     scores.json and scores.md, from the ledger
```

The preflight ends on `PREFLIGHT-GREEN`, `PREFLIGHT-GREEN-DEGRADED` (an
optional arm or part is out, and the line names it), or `PREFLIGHT-STOP`
with one reason. The batch refuses to start without a green preflight at
the same commit.

The batch prints one line a unit and ends on `E4-BATCH-COMPLETE`. On a
Mac it holds the machine awake for as long as it runs. The same line
continues it after any stop: a unit whose journal has ended is skipped,
an open unit is replayed from its journal and finished, and no call that
wrote a row is sent again.

A person stops it with Control-C or a TERM signal. The first ends it
after the unit in hand (`E4-STOPPING`, then `E4-INTERRUPTED`), so no call
is cut in flight. A second ends it without waiting for the unit: at once
during a model call, a wait, or a proposer run, and at the conversation's
next step otherwise. A tool call or a server start in hand finishes
first, within its own time bound. A kill is safe too: it costs at most
the one call in flight. Started with `--detached`, the batch
leaves the terminal: a closed window or Control-C in it no longer reaches
the batch, and a TERM signal is the way to stop it.

What stops it on its own, each with one line:

| Line | What happened | What to do |
|---|---|---|
| `E4-SPEND-STOP` | The spend cap in code would be passed. | Nothing. The run ends here. |
| `E4-HALT auth` | The key was refused. | Set a working key, run the line again. |
| `E4-HALT credit` | The key's limit or the balance is spent. | Add credit or raise the limit, run the line again. |
| `E4-PAUSED-OFFLINE` | Six hours with no network. | Run the line again when it is back. |
| `E4-ARM-RESTING` | Five technical failures in a row on one arm and part. | Nothing. It rests and the batch goes on. |
| `E4-ARM-UNAVAILABLE` | A model or its pins are gone, for one arm and part. | Nothing. The batch goes on without it. |

## The ledger

`e4/ledger/` holds everything a score is computed from:

- `preflight.json`: the last preflight's record, with each arm's pins,
  every candidate endpoint, and every probe's outcome.
- `preflight/<stamp>/`: the journals of the preflight's own probes.
- `units/<part>/<arm>/<fixture>/rNN.aK.jsonl`: one journal per unit and
  attempt. Each is the transcript and the ledger at once: the unit's
  first row with its routing, an `intent` row before every request, the
  `result` row with the whole assistant message and the usage, every
  tool call with its arguments and its answer, and the unit's last row.
- `units/B/.../rNN.aK.evidence/`: a proposer run's record, proposal, and
  draft, as head's harness wrote them, with local prefixes removed.
- `batch.jsonl`: the batch's own events.
- `scores.json` and `scores.md`: rendered by `summary`, a pure function
  of the files above.

## Checking the instruments

`uv run python -m e4 selftest` runs `e4/tests`. Each test starts its own
stand-in server on this machine, so no request leaves it and no key is
needed. The tests cover the client against every documented failure
shape, the journal and its replay, the host loop against the real server
on the pinned served file, the scorer on scripted conversations, the
spend cap, the per-arm breaker, the pin rule, the screen, a seeded chaos
run, and a batch killed three times and continued.

`uv run python -m e4.derive_baseline <E3's ledger>` computes Part B's
baseline blocks again from E3's committed ledger and compares them to
`fixtures_b.json`.
