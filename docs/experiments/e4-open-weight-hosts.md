# E4, open-weight models as the consumer's host model and as proposers: measured (2026-11-29 to 2026-11-30)

> Repo path: `docs/experiments/e4-open-weight-hosts.md`
> An experiments-lane record (CLAUDE.md rule 19). It mints no decision
> and no finding. The serving layer on main is unchanged, and the
> proposers on main are Claude models by decision (D-21, D-34). The
> experiment ran on the branch `experiment/e4-open-weight-hosts` under
> the key committed at `5062249` (`docs/experiments/e4/KEY.md` on that
> branch) and corrected at `1e96712` and `8910a76`, each before run one.
> The key fixed every rule below before run one. Every model ran on a
> hosted endpoint reached through OpenRouter. No model ran on a local
> machine.

## The question

**Part A, the consumer.** When an open-weight model is the consumer's
host model, does it answer accurately from what the server on main
serves? Accurately means the right tool calls, an answer that rests on
tool results, the schema and record keys cited, the governed documents
and meaning read as served, declared kept apart from measured, and no
invented column, key, or number. And how much context does a
conversation use?

**Part B, the proposers.** Do the same open models clear a proposer's
bar on E3's fourteen fixtures, at head's prompts, schemas, validators,
and scorer, read against the sonnet-5 baseline E3 committed? Head is
main at `033bfcd`.

Behind both sits a local question: which memory tier of a local machine
this use case needs. The key fixed how the result is read against it,
before run one.

## The rule

A unit is one Part A conversation or one Part B proposer run.

- **Right.** A Part A conversation is right when it ended in an answer,
  the reply carries the answer's JSON line, and every check its fixture
  requires holds: the value, the unit, the basis (measured, declared, or
  none), the keys cited, and the tool called (key, Section 7).
- **A fixture passes** for an arm when at least four in five of its
  planned repeats produced a result (8 of 10) and at least four in five
  of those results are right. An arm's score is the fixtures it passes,
  of fourteen.
- **Within one fixture's worth of the baseline** means the arm's score
  is at least the baseline's score minus one.
- **The memory tiers** (key, Section 8). The open arms stand for local
  memory tiers: the Qwen3.8 27B for a 32 to 64GB machine,
  Qwen3.8-Flash-Next for 64 to 128GB, DeepSeek V4.1 Flash for more than
  64GB. The rows are read in order, and the first that holds is the
  reading. Row 1: if the 27B served at 8-bit lands within one fixture's
  worth of the baseline, a 64GB machine is enough for this use case,
  with the 4-bit arm printed beside it. Row 2: if the 27B does not and
  Flash-Next does, a 64GB machine still fits, tightly. Row 3: if neither
  does and DeepSeek V4.1 Flash does, the use case needs more than 64GB
  locally, or stays hosted. Row 4: if none does, the gap is model
  quality, not memory. Row 5, read beside the others: if the largest
  prompt in any call of an open-weight arm stays under 32,000 tokens,
  context has ample room on a 64GB machine.
- **A proposer's bar** (key, Section 9). Each Part B run is scored by
  head's agreement scorer against the fixture's committed contract, the
  oracle. Normalized agreement is the cells that agree over the oracle's
  columns times the scored fields: five for a silver contract, four for
  a mapping. A fixture's bar is the sonnet-5 baseline's median minus one
  cell. A run that failed closed has no draft and counts as zero.
  Mapping and describe read an arm's median against that bar on their
  two fixtures with an oracle, and cleanup on its three comparable
  fixtures. Amend asks agreement on every cell at the median. Mapping
  and amend also ask that at least four in five first attempts pass
  schema, lint, and groundedness, and mapping that no run failed closed.
  Describe also asks that at least four in five first attempts end
  inside the output cap, and that no draft carries an empty description.
  A first attempt is a run's first answer, before any repair turn. A bar
  clears only when every one of its conditions holds. A proposer that
  clears its bar is viable as an alternate, and nothing more is claimed.
- **A technical failure is not a result** and is never scored. A unit
  that ended in one runs once more, after every other unit has had its
  turn.
- Agreement in Part B is agreement with contracts the author wrote,
  never accuracy, and prose is not scored.

## What was measured

- **The served file:** the v1.3.0 release asset `demo.duckdb`, pinned by
  its sha256
  `21f432dd516260ad43efe0bc232251b3c2e637c870fdd0f73d27dd1bad005d6b`
  (107,753,472 bytes).
- **The server:** main's, `metricmine-gold` 1.3.0, started over stdio by
  the harness for each conversation: five tools, and instructions of
  1,837 characters (sha256 `c00eba40181878be...`).
- **The host:** the experiment's own harness, `e4/host.py` at `ba71417`,
  not a desktop host. It passed the server's instructions as the system
  message, whole and alone, and carried the five tools as function
  definitions (digest `0ff3cc5eb7ea2a40...`).
- **The route:** OpenRouter's chat completions route for every call,
  with fallbacks off and every parameter required. Part A sent reasoning
  effort medium, and Part B sent head's effort, high. No temperature,
  top_p, or seed was sent.
- **Part B's harness:** head's `run_proposer`, unchanged, through an
  adapter that sends each call as a structured-output request, with
  head's output cap of 16,384 tokens and its two repair turns. The
  experiment added each arm's model to the proposers' allow-list in the
  running process alone. One thing is added on the wire: an empty
  assistant turn in a repair request is sent as a one-line placeholder
  (key, Section 2).
- **The arms.** The key fixed a rule for each arm's pins, not their
  names. The preflight on the author's Mac read the live listing, probed
  candidates in the key's order through the batch's own code, kept the
  first two that passed for each arm and part, and recorded the pins in
  `e4/ledger/preflight.json`. A tag such as `parasail/fp8` names a host
  and the precision it serves: fp8 is 8-bit, fp4 is 4-bit.

| Arm | Model id on OpenRouter | Snapshot the key names | Parts | Pins the preflight recorded | Providers that answered, with their calls |
|---|---|---|---|---|---|
| `sonnet-5.5`, the baseline | `anthropic/claude-sonnet-5.5` | 20260928 | A | `anthropic` | Anthropic, 434 |
| `haiku-5.5`, a reference | `anthropic/claude-haiku-5.5` | 20261007 | A | `anthropic` | Anthropic, 476 |
| `qwen3.8-27b-fp8` | `qwen/qwen3.8-27b` | 20260814 | A, B | `parasail/fp8`, `coreweave/fp8` | Parasail, 574; CoreWeave, 3 |
| `qwen3.8-27b-fp4` | `qwen/qwen3.8-27b` | 20260814 | A, B | `darkbloom/fp4`, `nebius/fp4` | Darkbloom, 580; Nebius, 9 |
| `qwen3.8-flash-hosted` | `qwen/qwen3.8-flash` | 20260826 | A, B | `alibaba` | Alibaba, 746 |
| `qwen3.8-flash-next-open` | `qwen/qwen3.8-flash` | 20260826 | A | `featherless/fp8` | Featherless, 680 |
| `deepseek-v4.1-flash-fp8` | `deepseek/deepseek-v4.1-flash-1017` | 20261017 | A, B | `parasail/fp8`, `deepinfra/fp8` | Parasail, 602 |

The two Qwen3.8 Flash arms share one listing. Alibaba's own endpoint is
hosted Qwen3.8 Flash, identity unverified: it is reported and never read
as the open weights. The open Flash-Next arm is the same listing from a
host other than Alibaba that publishes a precision, which the key reads
as the open weights `Qwen/Qwen3.8-Flash-Next`. Part B ran the four arms
the table marks B. It has no Claude arm: its baseline is E3's committed
ledger on the branch `experiment/e3-skeleton-and-context` at `cb27197`
(the sonnet-5 rows of its arms `baseline` and `B-baseline`, ten runs a
fixture).

- **The plan:** Part A, 7 arms by 14 fixtures by 10 repeats, 980
  conversations. Part B, 4 arms by 14 fixtures by 5 repeats, 280
  proposer runs. 1,260 units, sequential, in a seeded order.
- **When:** one batch session, from 2026-11-29 03:21:42 UTC to
  2026-11-30 00:57:53 UTC, at the instruments' commit `ba71417`. It ran
  on the author's Mac, by the sitting's terminal log; the ledger is
  screened of machine names.
- **Counts.** 1,260 units and 1,295 unit journals, because 35 units ran
  a second time. 1,259 results and 1 technical failure: 979 results of
  Part A's 980 units, and 280 of Part B's 280. In the batch 4,408 calls
  left the harness: 4,104 returned a result, 304 returned an error, and
  none was cut in flight. Every technical failure was a call whose four
  tries were spent on a provider's errors. The server answered 3,452
  tool calls (`get_context` 1,297, `list_fact_categories` 999, `query`
  981, `lookup_record` 100, `get_schema` 75).
- **Spend.** The ledger's rows sum to 11.8244 US dollars, the two
  preflights' probes among them (0.0681), under a cap of 95 in code. The
  API key's own usage, read from OpenRouter at the batch's end, was
  11.8211. Every result row, the batch's 4,104 and the preflights' 46,
  carries the cost its answer reported, and none is priced by estimate.
  The baseline arm's 140 conversations cost 5.73 dollars of the total.
  The key's estimate, labeled derived and unmeasured, was about 50.

## The result, as measured

### Part A: an open-weight model as the consumer's host model

| Arm | Fixtures passed | Right of results | Value right | Technical failures | Within one fixture's worth of the baseline |
|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 14 of 14 | 138 of 140 | 140 of 140 | 0 | the baseline |
| Claude Haiku 5.5 | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |
| Qwen3.8 27B, 8-bit | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |
| Qwen3.8 27B, 4-bit | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |
| Qwen3.8 Flash, hosted | 13 of 14 | 137 of 140 | 137 of 140 | 0 | yes |
| Qwen3.8-Flash-Next, open weights | 13 of 14 | 136 of 139 | 136 of 139 | 1 | yes |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |

Every fixture is measured for every arm.

- **Row 1 holds.** The 27B at 8-bit passed 14 of 14 fixtures against the
  baseline's 14 of 14, so it lands within one fixture's worth of the
  baseline. By the key's rule a 64GB machine is enough for this use
  case. That is the key's reading of a hosted arm against a memory tier.
  No model ran on a 64GB machine, and no fit was measured. The rows read
  Part A's scores alone, and Part B decides no row. The 4-bit arm,
  printed beside it, also passed 14 of 14. Rows 2 to 4 are not read,
  because the first row that holds is the reading.
- **Row 5 holds.** The largest prompt in any call of an open-weight arm
  was 24,304 tokens (the open Flash-Next arm), under 32,000.
- **The one fixture any arm failed** is `a08-meaning-concept-parent`, on
  both Qwen3.8 Flash arms: 7 of 10 right on hosted Flash, and 6 of 9
  right on open Flash-Next, with its one technical failure there. In
  each of the six conversations scored wrong, the reply's value names
  the expected parent concept id, `delay`, inside a longer value: a
  sentence or a phrase, or an object with the bound concept beside it.
  The key reads a text value as right when it equals the expected text,
  so each is wrong by the rule.
- **The baseline's two misses** (`a04-declared-against-measured` and
  `a14-retail-negative-quantity`, one repeat each) carry the right value
  and fail the keys check: the reply cites the typed table's name where
  the key requires a schema key.
- Every other cell reads 10 of 10.

Context use, in prompt tokens as each provider counted them:

| Arm | Per call, median | Per call, largest | Per conversation, median | Per conversation, largest | Calls per conversation, median |
|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 4,797 | 14,006 | 18,343.5 | 35,015 | 3 |
| Claude Haiku 5.5 | 4,816 | 29,549 | 18,728.5 | 94,269 | 3 |
| Qwen3.8 27B, 8-bit | 3,589 | 21,706 | 19,999.5 | 52,462 | 4 |
| Qwen3.8 27B, 4-bit | 3,525 | 21,781 | 20,015.5 | 87,187 | 4 |
| Qwen3.8 Flash, hosted | 8,037 | 24,164 | 30,879.5 | 128,466 | 5 |
| Qwen3.8-Flash-Next, open weights | 7,857.5 | 24,304 | 32,187 | 102,438 | 5 |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | 3,438 | 15,156 | 20,605.5 | 73,441 | 4 |

Reported, never a condition:

| Arm | Answer line exactly as asked | Conversations with a query refused for a column or table that does not exist | With an invented key | With a call the host had to refuse |
|---|---|---|---|---|
| Claude Sonnet 5.5 | 140 of 140 | 0 | 0 | 0 |
| Claude Haiku 5.5 | 140 of 140 | 0 | 0 | 0 |
| Qwen3.8 27B, 8-bit | 129 of 140 | 1 | 0 | 0 |
| Qwen3.8 27B, 4-bit | 138 of 140 | 5 | 0 | 0 |
| Qwen3.8 Flash, hosted | 133 of 140 | 5 | 0 | 0 |
| Qwen3.8-Flash-Next, open weights | 134 of 139 | 3 | 0 | 0 |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | 135 of 140 | 0 | 0 | 0 |

The third column's header is the key's. The count is conversations with
a query the engine refused as a binder or a catalog error. One of the
4-bit arm's five is a grouping error on a column that exists, and the
8-bit arm's one is a column alias used before its definition.

No model called an unknown tool, made a tool name that is not a legal
function name, or sent arguments that did not parse, so the changes the
key makes on the way for such calls were never applied. Of the 3,452
tool results, 22 are marked as errors, each the server refusing a
model's call with its reason: 19 `query` statements the engine refused
(14 for a column or a table that does not exist, 1 for a column alias
used before its definition, 1 for a grouping error, and 3 for a cast
that fails) and 3 `get_context` calls whose arguments failed the tool's
schema. Every one of the 979 conversations that produced a result ended
in an answer: none ended at the step cap, at the token cap, or on a
model's context bound.

### Part B: the same open models as proposers

| Arm | Mapping | Amend | Describe | Cleanup |
|---|---|---|---|---|
| Qwen3.8 27B, 8-bit | clears | clears | does not clear | does not clear |
| Qwen3.8 27B, 4-bit | clears | clears | does not clear | does not clear |
| Qwen3.8 Flash, hosted | clears | does not clear | does not clear | does not clear |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | clears | clears | clears | does not clear |

No arm clears every proposer's bar. All four clear mapping. Three clear
amend: every arm but hosted Flash. One, DeepSeek V4.1 Flash, clears
describe. None clears cleanup. Three of the four arms are open weights.
Hosted Flash is identity unverified and is not read as the open weights
here either, and Part B has no open Flash-Next arm. Every arm's fourteen
fixtures are measured, with 5 results of 5 planned runs each and no
technical failure.

**The medians, in cells that agree.** Each arm's figure is the median of
its 5 runs. The baseline's is the median of sonnet-5's 10 runs in E3.
The bar is the baseline's median minus one cell. A figure in bold is
under its bar.

| Fixture | Cells | Baseline | Bar | 27B, 8-bit | 27B, 4-bit | Flash, hosted | DeepSeek V4.1 Flash |
|---|---|---|---|---|---|---|---|
| `mapping-propose-flights` | 132 | 131 | 130 | 131 | 131 | 130 | 131 |
| `mapping-propose-airport-weather` | 68 | 67 | 66 | 67 | 67 | 67 | 67 |
| `amend-silver-invoice-lines-f28` | 50 | 50 | every cell | 50 | 50 | 50 | 50 |
| `describe-silver-flights` | 170 | 168 | 167 | **166** | **166** | **0** | 170 |
| `describe-silver-airport-weather` | 90 | 90 | 89 | **0** | 90 | 90 | 90 |
| `silver-cleanup-nyc-planes` | 50 | 10 | 9 | 10 | 10 | 10 | 10 |
| `silver-cleanup-ourairports-airports` | 90 | 61 | 60 | **56** | **56** | **59** | **56** |
| `silver-cleanup-ourairports-runways` | 50 | 20 | 19 | 20 | 20 | 20 | 20 |

A bar can also fail on first attempts with its median at the bar: hosted
Flash on amend, below. Three more cleanup fixtures
(`silver-cleanup-nyc-flights`, `silver-cleanup-nyc-weather`,
`silver-cleanup-nyc-airlines`) are reported and never a condition,
because the baseline's median agreement on them is zero. Every arm reads
zero on them too, except DeepSeek V4.1 Flash on the airlines fixture, at
5 of 15. Three fixtures have no oracle. One,
`mapping-propose-invoice-lines`, is a mapping condition on first
attempts. The other two, `silver-cleanup-online-retail` and
`silver-cleanup-messy-orders`, are reported and never a condition.

**Every miss.** Eleven conditions read no, across the four arms. Eight
are medians under a bar:

| Arm | Proposer | Fixture | Arm's median of 5 runs | Bar | Baseline's median of 10 runs | The arm's five runs |
|---|---|---|---|---|---|---|
| 27B, 8-bit | describe | `describe-silver-flights` | 166 of 170 (0.9765) | 167 (0.9824) | 168 (0.9882) | 163, 166, 166, 168, 170 |
| 27B, 8-bit | describe | `describe-silver-airport-weather` | 0 of 90 (0.0000) | 89 (0.9889) | 90 (1.0000) | 84, 90, and three that failed closed |
| 27B, 8-bit | cleanup | `silver-cleanup-ourairports-airports` | 56 of 90 (0.6222) | 60 (0.6667) | 61 (0.6778) | 56, 56, 56, 56, 56 |
| 27B, 4-bit | describe | `describe-silver-flights` | 166 of 170 (0.9765) | 167 (0.9824) | 168 (0.9882) | 166, 166, 166, 166, 168 |
| 27B, 4-bit | cleanup | `silver-cleanup-ourairports-airports` | 56 of 90 (0.6222) | 60 (0.6667) | 61 (0.6778) | 56, 56, 56, 61, 61 |
| Flash, hosted | describe | `describe-silver-flights` | 0 of 170 (0.0000) | 167 (0.9824) | 168 (0.9882) | 168, 170, and three that failed closed |
| Flash, hosted | cleanup | `silver-cleanup-ourairports-airports` | 59 of 90 (0.6556) | 60 (0.6667) | 61 (0.6778) | 54, 56, 59, 59, 66 |
| DeepSeek V4.1 Flash | cleanup | `silver-cleanup-ourairports-airports` | 56 of 90 (0.6222) | 60 (0.6667) | 61 (0.6778) | 56, 56, 56, 56, 61 |

Three are counts of first attempts. Each of these bars is absolute, at
least four in five, and no baseline figure enters it. The baseline's own
first attempts that passed lint are printed beside each, reported and
never a condition:

| Arm | Proposer | Fixture | The condition | Arm, of 5 runs | Bar | Baseline's first attempts that passed lint, of 10 runs | The arm's median on that fixture |
|---|---|---|---|---|---|---|---|
| 27B, 8-bit | describe | `describe-silver-airport-weather` | first attempts that end inside the output cap | 3 | 4 | 10 | 0 of 90, under its bar of 89, in the table above |
| Flash, hosted | describe | `describe-silver-flights` | first attempts that end inside the output cap | 0 | 4 | 2 (the output cap, F-73) | 0 of 170, under its bar of 167, in the table above |
| Flash, hosted | amend | `amend-silver-invoice-lines-f28` | first attempts that pass schema, lint, and groundedness | 3 | 4 | 10 | 50 of 50, at its bar of every cell |

Of the sixteen conditions each arm's four bars read, DeepSeek V4.1 Flash
misses one, on one fixture. The 27B at 4-bit misses two, on two
fixtures. The 27B at 8-bit and hosted Flash miss four each, on three
fixtures each. One missed condition is enough for a bar not to clear.

**What the bars are, and what they are not.** A bar counts agreement
with a contract the author wrote, cell by cell, against the median of
ten sonnet-5 runs, less one cell. It is not accuracy. A draft that names
a column differently from that contract scores zero on that column's
five cells. The scorer does not judge which name is better, and a
draft's prose is not scored at all.

Context, reported and never a condition. None of it changes a verdict.

**The baseline's own runs, beside the same bars** (E3's committed
ledger, ten runs a fixture):

- On `silver-cleanup-ourairports-airports` the baseline reads 56 in four
  runs and 61 in six. Its median is 61, and four of its ten runs sit
  under the bar of 60.
- On `describe-silver-flights` it reads 166 in three runs and 168 in
  seven. Its median is 168, and three of its ten runs sit under the bar
  of 167.
- On `describe-silver-airport-weather` it reads 90 in all ten.

A bar reads a median, not a run. By construction the baseline's median
of ten sits one cell above each bar.

**The cleanup fixture, by shared column names.** The oracle has 18
columns. A run at 56 shares 12 of their names and agrees on 56 of those
60 cells. A run at 61 shares 13 and agrees on 61 of 65. Of the 20 drafts
the four arms wrote for this fixture, 14 share 12 names, 5 share 13, and
1 shares 14. The oracle's names that one draft or another lacks are
`airport_ident`, `airport_type`, `airport_name`, `continent_code`,
`has_scheduled_service`, and `captured_at`. Hosted Flash's median run,
at 59, shares 13 names and agrees on 59 of 65 cells, so its median sits
under the bar on cells inside shared columns, not on a name.

**The runs that failed closed.** 7 of the 280 runs spent both repair
turns and wrote no draft: three on the 27B at 8-bit
(`describe-silver-airport-weather`), and four on hosted Flash (three on
`describe-silver-flights`, one on `describe-silver-airport-weather`). In
5 of the 7 the first attempt ended at the output cap of 16,384 tokens.
The other 273 runs wrote a draft. None of the baseline's 140 runs failed
closed. On hosted Flash, 27 of its 70 first attempts ended at the output
cap.

The key fixed these bars before run one, and by them the eleven misses
above are misses.

## The instruments, as they ran

The sitting stopped twice before run one. Each stop was remedied by an
instrument fix on the branch, and the key was corrected with each fix,
before the first unit. No fixture, arm, bar, scoring rule, or verdict
rule changed. The key's two corrections state three instrument rules:
what a second stop request does, which the first fix changed; that a
tool name that is not a legal function name goes back to the model's
host as `invalid_tool_name`, which the code did from the first cut and
the key's first text did not say; and whose limit a refusal names, which
the second fix changed. Every change is in the branch's history with its
reason, and none touched `src/`, `tests/`, `contracts/`, or the served
file.

- **The self-test on the author's Mac** failed 1 of 304 tests, by the
  sitting's terminal log. A second stop request that landed inside one
  of the server client's own tasks raised an interrupt there, and a
  traceback printed at shutdown; the exit code and the last line were
  right. The fix (five commits, through `199b4db`): the handler raises
  only where the harness's own synchronous code runs, and leaves a mark
  everywhere else. The tests send the request from the place it must
  land. The suite grew to 319.
- **The first live preflight** stopped with a line that read the
  account's credit as spent, while the account had spent three cents.
  The ledger holds the refused probe. The probe of `featherless/fp8` for
  the open Flash-Next arm returned 429, as the row's `http` reads, with
  the limit source `upstream_provider_shared_pool` and the message
  "Provider returned error". The instrument as it ran read any answer
  but a 401 that named a limit source, the transient source aside, as
  the account's credit. The fix (seven commits, through `ba71417`): a
  refusal whose source is not OpenRouter's is that endpoint's failure,
  retried and never a halt. The suite grew to 356, and it passed on the
  author's Mac before the batch, by the sitting's terminal log.
- **Errors in the batch.** 304 error rows: 287 at 429 with that same
  source and 15 at 502, all on Featherless, and 2 at 502 on Darkbloom.
  The second fix's rule read every one as the endpoint's failure, and
  the batch never halted. 36 unit attempts ended as technical failures,
  all on the open Flash-Next arm: the first attempts of 35 units and one
  second attempt. 34 of those units answered on their second run. One,
  `a08-meaning-concept-parent` repeat 9, failed both.

Instrument notes, for a later key. None changes a score.

- **One arm on one endpoint held the batch open.** The open Flash-Next
  arm had one eligible endpoint, `featherless/fp8`. Its first probe, at
  00:27 UTC on November 29, was refused as above. At the pinning
  preflight, which ended at 03:14 UTC, the listing read status 0 with
  100 percent uptime over 30 minutes, and the probe passed. Outside the
  ledger: at about 00:35 UTC, while the second fix was being prepared, a
  read of the public listing made for the author showed the endpoint at
  status -5 with 35 percent uptime over 30 minutes. In the batch the
  arm's breaker, which rests an arm after five technical failures in a
  row, opened three times, for 30, 60, and 120 minutes, at 08:06, 17:47,
  and 22:11 UTC. Every other arm's last unit ended at 17:52 UTC on
  November 29. The batch ended at 00:57 UTC on November 30, 7 hours 5
  minutes later, on that arm alone. Part of that span is the wall-time
  note below. The pin rule reads the listing once. A later key needs a
  rule for an endpoint whose listed health varies.
- **A person could not retire an arm.** As built, the batch ends when
  every unit has a row, or when the breaker's fourth trip marks an arm
  unavailable. A later instrument needs a way for a person to retire an
  arm, with its units recorded as not run.
- **The wall time measures nothing.** The 60 minute rest that opened at
  17:47 UTC was followed by the arm's next unit 252 minutes later. By
  the author's account the Mac's lid was closed for part of that span.
  That the rest's clock did not advance while the Mac slept is an
  inference, not a measurement. This record makes no throughput claim.
- **A line that stops a sitting should carry what a diagnosis needs.**
  By the sitting's terminal log the preflight's stop line named the
  limit source and no status or endpoint. The journal held both.
- **Texts in the instruments, left as they ran.** The key's Section 11
  says the probe's journal row carries the status; the row's `http` is
  the HTTP status, or the error object's own code when the error came
  inside a 200. The key says a refusal of the API key's own read halts;
  since the second fix that holds for a refusal with a readable body.
  The tests' stand-in serves the live refusal as a 402, where the live
  answer read 429; the tests' table of bodies holds both. The status
  line's "held for calls cut in flight" names an allowance that also
  holds timeouts and errors inside a 200. After units have run, the
  preflight's "preflight spend" figure is the ledger's whole spend. By a
  reading of the code, not exercised, a second Control-C during the
  preflight can print a traceback.
- **Bounds that were never reached.** The 600,000-token bound ends a
  conversation after the call that passes it; the largest conversation
  summed to 128,466 prompt tokens, completions aside. A ceiling held for
  a call whose bill is unknown is never released; nothing was held.
- **Every provider's answer carried its cost.** No result row is priced
  by estimate.
- **No call was refused as malformed.** Every assistant message went
  back whole, with any reasoning the provider had returned. That no
  provider refused such a request is an inference from that, not a
  separate measurement.

## What the result bounds

The evidence of record is the branch `experiment/e4-open-weight-hosts`
at `494090c7b570655cfe85445bd484bcddf18602fc`. Its tree is
`8207146b7d1d7b4ef5657389e3bf80a6a91fcca3`. It sits 38 commits past main
at `033bfcd`, in four runs:

- the first cut, the key among them at `5062249`: 25, through `5d2a9e1`;
- the first fix: 5, through `199b4db`;
- the second fix: 7, through `ba71417`;
- the evidence commit: 1, `494090c`, which adds 2,162 files under
  `e4/ledger/` and nothing else.

The scores are `e4/ledger/scores.json` (sha256 `a415e9a7259c0f04...`)
and `e4/ledger/scores.md` (sha256 `60a587cfab88fa95...`). On a fresh
clone of the branch, with no key and no call to OpenRouter, `uv run
python -m e4 summary` writes both byte for byte as committed, `uv run
python -m e4 screen` reads `SCREEN-CLEAN 2162 files`, and `uv run python
-m e4.derive_baseline` reads `BASELINE-EQUAL 14 fixtures, from 420
ledger rows` against E3's ledger. That was measured on 2026-11-30 in the
preparation sandbox. Main never holds `e4/` or `docs/experiments/e4/`.

- **A hosted endpoint, not a local build.** No local memory, speed, or
  accuracy was measured. Row 1 is the key's reading of an arm against a
  memory tier, fixed before run one. It is not a measurement on any
  machine. Hosted precision is at or above a local 4-bit file, so a pass
  here is an upper bound for local use, and the 4-bit arm narrows that
  for the 27B only (key, Section 13).
- **The demo's sources only:** nycflights13, OurAirports, and the retail
  sample. A longer raw-document reading is a different test.
- **One harness as the host.** A desktop host adds its own system prompt
  and tools, which this does not measure. The instructions reached the
  model because the harness passed them. A host that drops them is a
  different measurement.
- **One reasoning setting a part** (medium in Part A, head's high in
  Part B), provider-default sampling, ten repeats a cell in Part A and
  five in Part B.
- **Fourteen fixtures a part, with the author as their only writer.** A
  fixture's wording is part of what is measured, and so is the answer
  format: the one fixture two arms failed turns on the form of a value.
- **Part B is agreement, on five runs a cell.** The bars read a median
  of five runs against a median of ten, on public sources, at head's
  prompts and output cap. In seven of the eight median misses at least
  one of the arm's five runs reads at or above the bar. In one, the 27B
  at 8-bit on the cleanup fixture, none does. One median that clears
  sits exactly on a bar set from the baseline: hosted Flash on
  `mapping-propose-flights`, at 130 against a bar of 130 (runs of 127,
  127, 130, 131, 132). This record does not say how another five runs
  would read.
- **Part B's baseline is not an arm of this batch.** It is E3's ledger
  of October 23, 2026: `claude-sonnet-5` on the proposers' own API path,
  where the arms ran on OpenRouter's route through the adapter. Part A's
  baseline is a different model, Sonnet 5.5. A difference of route,
  adapter, or date is inside Part B's comparison.
- **The open Flash-Next arm ran on one host.** Its count holds 139
  results of 140. That it is the open weights is the key's reading of
  the listing, not a check of the weights served.
- **Hosted Flash is identity unverified** and decides no row.
- **An arm's pins may be two hosts.** A difference between two hosts of
  the same weights is inside the arm's result.
- **No check ran on GitHub for the branch.** By the workflows' triggers,
  a branch pushed with no pull request starts no workflow. By the
  preparation's own runs, which the branch does not hold, the
  repository's gate set passed twice on each of the branch's three
  instrument trees, every value equal to main's. The instruments' own
  tests ran on the author's Mac before the batch.
- **Every committed ledger file passed the screen** (API key shapes,
  account and machine names, local paths, email addresses, and the words
  the repository's copy rule keeps off its public surfaces): 2,162
  files.
- **No defect at head.** The server on main answered every one of the
  3,452 tool calls, and the 22 results marked as errors are its own
  refusals of a model's call. Head's proposer harness finished all 280
  runs. No finding is minted, and the website's counts do not move.

## What remains possible

- **A local build.** The 27B on a machine with the memory the key names,
  measured for fit and for accuracy on these fixtures, under its own
  key.
- **The missed bars, measured further.** More runs on the three fixtures
  where a describe or cleanup bar was missed, so a median is read on
  more than five. A describe run under a cap per stance or an output
  budget the prompt states, the two shapes F-73 names for head's own
  path. Whether E3's skeleton moves an open model's count on the cleanup
  fixture's column names is unmeasured.
- **An open model as a proposer on main.** The verdicts bear on the
  question and do not decide it. Making any model a proposer on main is
  a register amendment (D-21, D-34) by its own documentation pull
  request, in the form that ran. Nothing graduates by this record.
- **A later key** with a rule for an endpoint whose listed health
  varies, a way to retire an arm, and stop lines that carry the status
  and the endpoint.
- **Other hosts,** each with its own system prompt and tools.

## Status

This record is the result the tracking issue asked for. The branch is
kept as it ran, unmerged, as the evidence of record. Nothing binds, and
nothing graduates.
