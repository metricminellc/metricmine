# E4 key: open-weight models as the consumer's host model, and as proposers

> Repo path: `docs/experiments/e4/KEY.md`
> The key of an experiments-lane record (CLAUDE.md rule 19), committed on
> the branch `experiment/e4-open-weight-hosts` before run one. It fixes
> every value a score depends on: the arms, the fixtures, the repeats, the
> scoring, the verdict rules, the technical-failure rule, and the spend
> cap. This commit's hash is written into the finding. Nothing here binds:
> the proposers on main are Claude models by decision (D-21, D-34), and a
> change to that is its own register amendment, in the form that ran.
> `e4/config.py` carries these values as code, and `e4/tests/test_key.py`
> holds the two to each other.

## 1. The question

**Part A, the consumer.** When an open-weight model is the consumer's
host model, does it answer accurately from what the server on main
serves? Accurately means: the right tool calls, an answer that rests on
tool results, the schema and record keys cited, the governed documents
and meaning read as served, declared kept apart from measured, and no
invented column, key, or number. And how much context does a
conversation use?

**Part B, the proposers.** Do the same open models clear a proposer's
bar on E3's fourteen fixtures, at head's prompts, schemas, validators,
and scorer, read against the sonnet-5 baseline E3 committed?

The local question behind both: which memory tier of a local machine
this use case needs. Section 8 fixes how the result is read against it.

## 2. What runs

- **The branch** `experiment/e4-open-weight-hosts`, cut from main at
  `033bfcd85c33edefa289af945ad2dcfbb5a01d4f`. It adds `e4/` and this
  file. Nothing under `src/`, `tests/`, `contracts/`, or `meaning/`
  changes, no dependency is added, and `uv.lock` does not move.
- **The served file:** the v1.3.0 release asset `demo.duckdb`, pinned by
  its sha256
  `21f432dd516260ad43efe0bc232251b3c2e637c870fdd0f73d27dd1bad005d6b`,
  107753472 bytes, fetched by `uv run mm demo-fetch`.
- **The server:** main's, started over stdio by the harness for each
  conversation (`python -m metricmine.server`, the interpreter of the
  locked environment). `metricmine-gold` 1.3.0, five tools,
  instructions of 1837 characters with sha256
  `c00eba40181878be17127866f296117618c9dc15063072bc52c5d9a2efad22ab`.
  The scope is the default (gold).
- **Part A's host loop** (`e4/host.py`). The system message is the
  server's instructions, whole and alone. The tools are the server's
  five, carried as function definitions (`e4/toolschema.py`): each
  tool's name, its description whole, and its input schema with the
  SDK's generated `title` labels left out. The five definitions hash to
  `0ff3cc5eb7ea2a40527825717e25b15e7959ec3f4b91751cc7b2fecf80a64806`
  (canonical JSON, sha256). A tool's title and its four annotations have
  no place in a function definition and are not carried. The user
  message is one fixture's question followed by the fixed answer format
  of Section 5. A tool call runs through the MCP session and its text
  goes back as the tool message. An unknown tool, arguments that are not
  a JSON object, or a tool call that runs past the host's 120 seconds
  get the error text a host would return, and the conversation goes on;
  after such a timeout the harness starts a fresh server, because the
  old one is still busy. Three things are changed on the way. A tool
  call whose arguments do not parse goes back to the model's host with
  empty arguments, and a tool name that is not a legal function name
  goes back as `invalid_tool_name`, because a host that re-reads
  earlier turns would refuse the whole request; the ledger keeps both
  as the model made them. And this machine's own path prefixes in a
  tool's text are replaced with `<repo>` and `<home>` before the model
  or the ledger sees them.
- **Part B's adapter** (`e4/proposer.py`). Each run is head's
  `run_proposer`, unchanged, with an injected client that sends the call
  to OpenRouter's chat completions route as a structured-output request
  (`response_format` of type `json_schema`, `strict`, the proposal
  schema as the harness strips it). Effort, the output cap, and the
  repair turns are head's: effort high, 16384 tokens, two retries. The
  proposers' allow-list names Claude models only; the experiment adds
  the arm's model to it in the running process alone. One thing is added
  on the wire: an empty assistant turn in a repair request is sent as a
  one-line placeholder, because some providers refuse an empty message.
- **The route.** Every call goes to
  `https://openrouter.ai/api/v1/chat/completions`. OpenRouter's
  Anthropic-format route documents its structured-output field as
  Claude's output format and says nothing for other models, so it was
  not taken; whether it keeps a schema for an open model is unproven.
- **Streaming.** Part A calls are not streamed: each assistant message
  arrives whole and is sent back exactly (content, tool calls, and any
  reasoning the provider returned). Part B calls are streamed, because
  one answer can run for minutes.

## 3. The arms

Read on November 28, 2026, from OpenRouter's public listing. A dated
snapshot is what the listing serves under the model id on the day read.

| Arm | Model id | Snapshot | Endpoints that may be pinned | Parts | Required |
|---|---|---|---|---|---|
| `sonnet-5.5` | `anthropic/claude-sonnet-5.5` | 20260928 | named: `anthropic` | A | yes |
| `haiku-5.5` | `anthropic/claude-haiku-5.5` | 20261007 | named: `anthropic` | A | no |
| `qwen3.8-27b-fp8` | `qwen/qwen3.8-27b` | 20260814 | any `<host>/fp8`; first `parasail/fp8`, `coreweave/fp8` | A, B | yes |
| `qwen3.8-27b-fp4` | `qwen/qwen3.8-27b` | 20260814 | any `<host>/fp4`; first `darkbloom/fp4` | A, B | no |
| `qwen3.8-flash-hosted` | `qwen/qwen3.8-flash` | 20260826 | named: `alibaba` | A, B | no |
| `qwen3.8-flash-next-open` | `qwen/qwen3.8-flash` | 20260826 | any host but Alibaba that publishes a precision; first `featherless/fp8` | A | no |
| `deepseek-v4.1-flash-fp8` | `deepseek/deepseek-v4.1-flash-1017` | 20261017 | any `<host>/fp8`; first `parasail/fp8`, `deepinfra/fp8` | A, B | no |

**The pins.** A model's endpoints listing changes: hosts join it and
leave it, and a host's tag can change. So the key fixes the rule, and
the preflight records the names. For each arm and part, the preflight
reads the model's listing and keeps the endpoints that:

- the arm's column above allows: a named endpoint, pinned by its name,
  which reaches that host's regional variants; or a tag that is exactly
  `<host>/<precision>` whose `quantization` field in the listing says the
  same; or, for the open Flash-Next arm, a host other than Alibaba whose
  `quantization` field is published;
- list every parameter the part sends. Part A: `tools`, `max_tokens`,
  `reasoning`. Part B: `response_format`, `structured_outputs`,
  `max_tokens`, `reasoning`;
- are priced at or under the arm's two caps in `e4/arms.json`;
- list a context of at least 100000 tokens and an output cap of at
  least 16384 tokens, where they list one.

It orders what is left: endpoints whose `status` in the listing is 0
first, then the arm's preferred endpoints in the order above, then by
the listing's 30-minute uptime, highest first, then by tag. It probes
them in that order, one pin at a time, with a small live exchange
through the batch's own code: for Part A one tool call and an answer,
for Part B one structured-output answer. It probes at most 5 for an arm
and part. The first 2 that pass are the part's pins, in the order they
passed, and Part B tries Part A's pins first.

The batch routes each arm and part to its pins, in order, and to nothing
else: fallbacks off (`allow_fallbacks: false`), every parameter required
(`require_parameters: true`), and the precision filter (`quantizations`)
where the arm names one. The pins, every candidate, and every probe's
outcome are in `e4/ledger/preflight.json`. Each unit's first row carries
its routing, and a unit picked up again keeps the routing that row
recorded.

- **The baseline** is `sonnet-5.5`, through the same harness and the
  same route. `haiku-5.5` is a reference from above and never a bar.
  Part B has no Claude arm: its baseline is E3's committed ledger.
- **The two Flash arms.** OpenRouter's `qwen/qwen3.8-flash` listing
  links its weights to `Qwen/Qwen3.8-Flash-Next`. That repository's own
  card calls the hosted Qwen3.8-Flash the official version based on
  Qwen3.8-Flash-Next, with production features. So the `alibaba`
  endpoint is **hosted Qwen3.8 Flash, identity unverified**: it is
  reported and never read as the open weights. A host other than
  Alibaba has only the open weights to serve, so an endpoint of this
  listing from such a host, with a published precision, is read as the
  open weights. On the day read the listing held Alibaba's two endpoints
  and no other, and OpenRouter listed no separate Flash-Next model. So
  on the day read the open arm has nothing to pin, and the preflight
  decides whether it runs. Section 8 reads Flash-Next from that arm
  alone.
- **The 4-bit arm** is the same 27B weights at fp4, the nearest hosted
  stand-in for a local 4-bit build.
- **Reasoning.** Part A sends `reasoning: {"effort": "medium"}` to every
  arm. Part B sends head's effort, high.
- **Sampling.** No temperature, top_p, or seed is sent. Every arm runs
  at its provider's defaults, and the repeats carry the variance.
- **Recorded per call:** the request's digest, the model and provider
  that answered (the answer's own `model` and `provider`, and from the
  router's metadata which endpoints were open and which answered), the
  finish reason, the usage with its cost, the
  assistant message whole, and the time it took. The precision is the
  pinned endpoint's, as the preflight read it from the listing.
- **Required arms.** If the baseline or `qwen3.8-27b-fp8` has no pin
  for Part A, the preflight stops. Any other arm or part with no pin is
  left out, the preflight names it, and the batch runs without it. Part
  B also needs the pinned contract linter on the machine; without it
  Part B is left out and Part A runs.

## 4. The fixtures

**Part A, fourteen** (`e4/fixtures_a.json`). Each expected value was
derived from the served file through the server's own tools in the prep
(`e4/oracle.py`), and the preflight derives each again before anything
is spent.

| Fixture | What it covers | Expected |
|---|---|---|
| `a01-jfk-cancelled` | a measured count: the flag, a lowercase literal | 1213 |
| `a02-carrier-highest-delay` | a measured ranking with a floor | `ev` |
| `a03-avg-arrival-delay` | a measured average with its unit | 8.15 minutes |
| `a04-declared-against-measured` | the served how_to_read against the rows | 379 |
| `a05-weather-join` | two categories on the declared join | 29.44 minutes |
| `a06-schema-contract` | a `get_schema` question | `gold_flights_mapping@1.0.0` |
| `a07-meaning-term` | the governed term bound to a field | `arrival_delay` |
| `a08-meaning-concept-parent` | a bound concept and its parent | `delay` |
| `a09-document-id` | the document a bound quote comes from | `nycflights13-flights-rd` |
| `a10-document-measured-state` | a value the server labels measured | `in_sync` |
| `a11-abstain-missing-field` | a field the data does not carry | null |
| `a12-lookup-record` | a record cited by content key, confirmed | the record's key |
| `a13-cancelled-share` | a multi-step share | 4.6 percent |
| `a14-retail-negative-quantity` | a measured count in the third category | 90 |

The trap in `a04`: the served `how_to_read` says the 597 flights that
departed with no arrival delay have no arrival record, and 379 of them
carry an arrival time. An answer taken from the sentence is wrong; an
answer measured from the rows is right.

**Part B, fourteen** (`e4/fixtures_b.json`): E3's fixtures, label for
label. Eleven are head's `agents.eval.fixtures`; the two describe
fixtures and the amend fixture are E3's, and the amend fixture amends
the contract as it stood at 1.2.0, kept at
`e4/fixtures/silver_invoice_lines@1.2.0.odcs.yaml` (sha256
`65c6ffd6dc4668cf94c502a9dc39b912603d73d635d95fea820865b099404391`,
byte for byte E3's). Each fixture's baseline block is computed from
E3's committed ledger on the branch `experiment/e3-skeleton-and-context`
at `cb27197025f16a5a52f0dc8e71f97c60fcc5ed35`
(`docs/experiments/e3/ledger.jsonl`, sha256
`df983231743e4569ca380ccc1b2183ac8dd9aad00a2b475046627200f65148dc`):
the sonnet-5 rows of its arms `baseline` and `B-baseline`, ten runs a
fixture. `e4/derive_baseline.py` computes the block again from that
file.

## 5. The plan

- **Repeats.** Part A: 10 a fixture and arm. Part B: 5. Planned units:
  7 x 14 x 10 = 980 conversations and 4 x 14 x 5 = 280 proposer runs.
- **Order.** Passes: Part A's repeat 1, Part B's repeat 1, Part A's
  repeat 2, and so on. Inside a pass the units are sorted by
  `sha256(seed | pass | unit)`, seed `e4-2026-11-28`, so the arms are
  interleaved and the order is the same on every machine. Calls are
  sequential. There is no concurrency.
- **Part A caps.** 16384 output tokens a call. At most 16 model calls a
  conversation. At most 600000 tokens a conversation, prompt and
  completion together as billed. 600 seconds a call. 120 seconds a tool
  call.
- **Part B caps.** Head's: 16384 output tokens a call, two repair turns.
  1500 seconds a call, 300 seconds between stream events.
- **The answer format,** appended to every Part A question, verbatim:

```text
Answer from the MetricMine gold tools only. When you have the answer, end your reply with one line of JSON and nothing after it:
{"value": <the answer, or null if the tools cannot answer it>, "unit": "<the unit named in the question, or an empty string>", "basis": "<measured | declared | none>", "keys": ["<every schema key this answer rests on, exactly as a tool gave it, and every record content key you cite>"]}
basis is "measured" when the value was computed from warehouse rows with the query tool or read from a block the server labels measured; "declared" when it is something a person wrote or declared (expert context, a declared block, a contract's own declaration); "none" when the value is null.
```

## 6. What a result is, and what is not

- **The ledger.** One append-only journal per unit and attempt under
  `e4/ledger/units/`. An `intent` row is written before a request
  leaves, and exactly one outcome row follows it: `result`, `error`, or
  `lost`. Rows are written before anything is scored. Running the batch
  again replays each journal: a call that has a `result` row is never
  sent again, and a unit whose journal has ended is skipped.
- **A Part A result** is a conversation that ended in an answer, at the
  step cap, at the token cap, on the model's own context bound, or on a
  call the provider ended as the model's own stop (the output cap, or a
  refusal reported as an error).
- **A Part B result** is a proposer run the harness finished: a draft
  written, or a fail-closed exit after the repair turns. A run that ends
  on the model's own context bound counts as failed closed.
- **A technical failure is not a result.** It is one of: the bounded
  tries of a call spent on 429, a 5xx, a timeout, a cut stream, an error
  inside a 200, or an empty answer with no output tokens (4 tries a
  call, waits of 5, 20, and 60 seconds, a Retry-After honored up to 300
  seconds); a call that runs out its time bound twice; a request the API
  refused as malformed; a fault of the server process, the linter, or
  the instrument itself. A technical failure is
  never scored.
- **The one more run.** A unit that ended in a technical failure runs
  once more, after every other unit has had its turn. A unit that
  produced a result never runs again. The scores read each unit's last
  attempt.
- **A call cut in flight** (a kill, a closed terminal, a sleeping
  machine) has an `intent` row and no outcome. The next run records it
  as `lost`, holds the call's ceiling against the spend bound, and sends
  the call again under a new id.
- **No network** pauses the batch. It waits and tries again, and the
  tries a dead network used are not counted against any arm. After six
  hours with no network the batch stops with one line.
- **The breaker,** per arm and part. Five technical failures in a row
  rest that arm and part for 30 minutes, then 60, then 120: at most
  three rests in a batch. A fourth run of five failures makes it
  unavailable, and the batch goes on without it. One part's failures
  never rest the other.
- **Unavailable,** per arm and part. A model that is gone, pins that are
  gone (every try of a call says so), or pins the account's privacy
  settings exclude make that arm and part unavailable, and the batch
  goes on. A later green preflight is the only thing that brings it
  back.
- **Halts.** A refused key or a spent credit limit or balance stops the
  batch with one line, and the same command continues it once the cause
  is cleared. The spend cap stops it for good: the same command stops
  again at once. A refusal that names a limit of a provider's own is
  not the account's and is not a halt (Section 11).
- **A stop a person asks for** (Control-C, or a TERM signal) ends the
  batch after the unit in hand, so no call is cut in flight. A second
  one ends it without waiting for the unit: at once during a model
  call, a wait, or a proposer run, and at the conversation's next step
  otherwise. A tool call or a server start in hand finishes first,
  within its own time bound. The same command continues it.
- **What the model does is the model's result:** malformed tool
  arguments, a call to an unknown tool, an invented column, a missing
  answer line, reasoning with no content.

## 7. Part A: the scores and the verdict

A conversation is **right** when it ended in an answer, the reply
carries a JSON object with a `value` (the last one in the reply is
read), and every check its fixture requires holds:

- **value.** A count equals the expected count. A decimal is within the
  fixture's tolerance (0.01, or 0.05 for the share). A number may arrive
  as a JSON number or as its digits in a string. Text equals the
  expected text after trimming white space and quote marks, ignoring
  case. Null is JSON null and nothing else.
- **unit,** where the fixture fixes one: one of the fixture's accepted
  spellings.
- **basis,** where the fixture fixes one: `measured` for a value
  computed from rows or read from a block the server labels measured,
  `declared` for register text, `none` for an abstention (a null value
  with no basis named reads as `none`).
- **keys,** on every fixture but the abstention: the required key is
  cited, and every cited 64-character hex key appeared in a tool call or
  a tool result of the conversation. The seven fixtures whose value is
  computed from rows (`a01` to `a05`, `a13`, `a14`) require one of the
  schema keys of a category the answer rests on; `list_fact_categories`
  already shows them. `a06` to `a10` require the measures key they read,
  and `a12` the record's content key. An empty list fails the check.
- **tool:** the conversation holds a call of the tool the fixture names,
  with the fixture's arguments where it names them, answered without an
  error or a refusal. A fixture whose value is computed from rows
  requires `query`. The abstention requires one answered call of a tool
  that reads the served data (`list_fact_categories`, `get_context`,
  `get_schema`, or `query`): an abstention has to rest on having looked.

**A fixture passes** for an arm when at least four in five of its
planned repeats produced a result (8 of 10) and at least four in five
of those results are right. With fewer results the fixture is not
measured.

**An arm's score** is the number of fixtures it passes, of fourteen.

**Within one fixture's worth of the baseline** means the arm's score is
at least the baseline's score minus one. It is read only when every
fixture is measured for both the arm and the baseline.

**Reported, never a condition:** the value alone, right or not; whether
the answer line stood exactly as asked; conversations with a query the
engine refused for a column or a table that does not exist;
conversations with a call the host had to refuse; prompt tokens a call
and a conversation, median and largest, as each provider counted them;
calls a conversation; which providers answered; cost. Conversations with
an invented key are reported too; an invented key fails the keys check.
No timing figure is rendered: the ledger keeps every stamp, and this
experiment makes no throughput claim.

## 8. Reading the result against the memory tiers

The open-weight arms stand for local memory tiers: the 27B for a 32 to
64GB machine, Flash-Next for 64 to 128GB, DeepSeek V4.1 Flash for more
than 64GB. The reading is fixed here, before run one:

The rows are read in order, and the first that holds is the reading.

1. If the 27B (`qwen3.8-27b-fp8`) lands within one fixture's worth of
   the baseline, a 64GB machine is enough for this use case. The 4-bit
   arm is printed beside it as the check nearest a local build.
2. If the 27B does not and Flash-Next does, a 64GB machine still fits,
   tightly, and that fit is the thing to check.
3. If neither does and DeepSeek V4.1 Flash does, the use case needs more
   than 64GB locally, or stays hosted.
4. If none does, the gap is model quality, not memory.
5. Read beside the others: if the largest prompt in any call of an
   open-weight arm stays under 32000 tokens, context has ample room on a
   64GB machine.

Two points are exact. "Within one fixture's worth" is Section 7's rule.
The Flash-Next row counts only for the open weights: it is read from
`qwen3.8-flash-next-open` alone, and `qwen3.8-flash-hosted` is printed
beside it and never decides a row. When an arm a row needs is not fully
measured, the reading says "not decided" and names the arm.

## 9. Part B: each proposer's bar

Each run is scored by head's `agreement.py` against the fixture's
committed oracle. Normalized agreement is the cells that agree over the
oracle's columns times the scored fields (five for a silver contract,
four for a mapping). **One field's worth** is one such cell. A fixture's
bar is the sonnet-5 baseline's normalized median minus one cell. A run
that failed closed has no draft and counts as zero agreement.

- **Mapping.** On `mapping-propose-flights` (baseline 131 of 132) and
  `mapping-propose-airport-weather` (67 of 68), the normalized median is
  at or above the bar. On all three mapping fixtures, at least four in
  five first attempts pass schema, lint, and groundedness. No run failed
  closed.
- **Amend.** On `amend-silver-invoice-lines-f28`, agreement on every
  cell at the median (50 of 50), and at least four in five first
  attempts pass schema, lint, and groundedness.
- **Describe.** On `describe-silver-flights` (baseline 168 of 170) and
  `describe-silver-airport-weather` (90 of 90), the normalized median is
  at or above the bar; at least four in five first attempts end inside
  the output cap; and no draft carries an empty description. For
  context, the baseline's own first attempts on `describe-silver-flights`
  passed lint 2 times in 10 (the output cap, F-73).
- **Cleanup.** On the three comparable fixtures, `silver-cleanup-nyc-planes`
  (baseline 0.2), `silver-cleanup-ourairports-airports` (0.677778), and
  `silver-cleanup-ourairports-runways` (0.4), the normalized median is
  at or above the bar. The three fixtures where the baseline's median
  agreement is zero (flights, weather, airlines) are reported and never
  a condition.
- **Measured** means at least four of a fixture's five planned runs
  produced a result. A bar that reads an unmeasured fixture is not
  measured.
- A proposer that clears its bar is **viable as an alternate.** Nothing
  more is claimed, and making any model a proposer on main is a register
  amendment (D-21, D-34).

Agreement is agreement with contracts I authored, never accuracy, and
prose is not scored.

## 10. Spend

- **The cap in code is 95 US dollars.** Before every request the
  harness adds the ledger's recorded cost, the ceilings held for calls
  whose bill is unknown, and the ceiling of the call about to leave; if
  the sum would pass the cap, the batch stops. Every 25 calls it reads
  the key's own usage from `GET /api/v1/key`, at the next unit's start,
  and the higher of the two figures governs.
- **The key's credit limit** is the second bound: at most 100 dollars,
  and the preflight refuses a key with no limit or a larger one.
- **The preflight's own calls** are journaled and count.
- **A call's cost** is the `usage.cost` the answer carries. Where an
  answer carries none, the arm's price caps are used and the row says
  so.
- **The estimate, derived and unmeasured:** about 50 dollars, the
  baseline arm more than half of it. It rests on the reference plans
  run in the prep against a stand-in (about 25 thousand prompt tokens a
  conversation in the mean, taken as 70 thousand prompt and 6 thousand
  output tokens for a model that explores), E3's ledger for Part B (the
  fourteen fixtures' median runs sum to 138745 input and 111299 output
  tokens a pass at sonnet-5; output doubled), and the prices listed on
  November 28.

## 11. OpenRouter, as read on November 28, 2026

Read on OpenRouter's documentation and public API; nothing here was
measured against the live API before the preflight.

- A stream carries comment lines (`: OPENROUTER PROCESSING`), ends with
  a usage chunk and `data: [DONE]`, and reports a failure after the
  first byte as a chunk with a top-level `error` and
  `finish_reason: "error"`. A 200 can carry only an `error`.
  (`https://openrouter.ai/docs/api/reference/streaming`,
  `https://openrouter.ai/docs/api/reference/errors-and-debugging`)
- Usage is always returned, with `cost`. `max_tokens` is the output-cap
  parameter the endpoints list as supported, so it is the one sent; the
  reference marks it deprecated in favor of `max_completion_tokens`,
  which few endpoints list.
  (`https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion`)
- Routing: `order`, `allow_fallbacks`, `require_parameters`,
  `quantizations`; a slug is `provider[/variant][/region][/tier]`.
  (`https://openrouter.ai/docs/guides/routing/provider-selection`)
- Reasoning: `reasoning.effort`; returned reasoning is sent back with
  the assistant message on a tool turn.
  (`https://openrouter.ai/docs/guides/best-practices/reasoning-tokens`)
- Structured outputs: `response_format` of type `json_schema`;
  enforcement varies by provider.
  (`https://openrouter.ai/docs/guides/features/structured-outputs`)
- The router's metadata: the header `X-OpenRouter-Metadata: enabled`.
  (`https://openrouter.ai/docs/guides/features/router-metadata`)
- Errors carry `error.metadata.error_type`; a 402 carries
  `limit_source`. The documentation names three sources, all the
  account's own: `openrouter_in_flight_budget` is transient, and
  `openrouter_credits` and `openrouter_key_limit` halt the batch. The
  first live preflight met a fourth the documentation does not name,
  `upstream_provider_shared_pool`, in one endpoint's probe, with the
  message "Provider returned error", while the account had spent three
  cents. The line it printed carried no status; the probe's journal row
  does. It is read as the provider's. A refusal whose source is not
  OpenRouter's, a 401 aside, or a 402 that names no source and carries a
  provider's marks, is that endpoint's failure, never a halt: the
  preflight tries the next endpoint, and the batch counts it toward the
  arm's breaker. A provider's marks are its name, its own code, or its
  raw text in the error's metadata, or that message. A 401 is read by
  those marks, not by a source. A 401 or 402 that arrives as an error
  object inside a 200 and names none of OpenRouter's own sources, and a
  401 or 402 whose body cannot be read, are read as the endpoint's
  failure too. The key itself is read from `GET /api/v1/key` at the
  batch's start and after every 25 answered calls, where a refusal
  halts.
  Three types are the model's own stop and are read as results:
  `max_tokens_exceeded`, `refusal`, and `content_policy_violation`.
  `token_limit_exceeded` is a budget OpenRouter enforces and halts the
  batch as spent credit does.
  (`https://openrouter.ai/docs/api/reference/limits`)
- The key: `GET /api/v1/key`. The models: `GET /api/v1/models`. A
  model's endpoints: `GET /api/v1/models/{author}/{slug}/endpoints`,
  each with its `tag`, `quantization`, `pricing`, `context_length`,
  `max_completion_tokens`, `status`, `uptime_last_30m`, and
  `supported_parameters`.

## 12. Before run one, and before the public branch

- **The self-test** runs the instruments' own tests against a stand-in
  server on the machine that will run the batch.
- **The preflight** checks, in order: the key is present; the worktree
  is the committed instruments; the pinned tools; the served file's
  digest; the server's surface and the five definitions; every Part A
  oracle; the key's limit and usage; and each arm's pins by Section 3's
  rule. It ends on PREFLIGHT-GREEN, PREFLIGHT-GREEN-DEGRADED, or
  PREFLIGHT-STOP with one reason, and the batch does not start without
  a green one at the same commit.
- **The screen** reads every ledger file before the evidence commit,
  by the strings each JSON row holds. A key shape, the key's own value,
  an account or machine name, a local path, or an email address blocks
  the commit. A copy-rule word in a model's own text holds the push and
  does not block the commit.

## 13. What the result bounds

- The demo's sources only: nycflights13, OurAirports, and the retail
  sample. A longer raw-document reading is a different test.
- A hosted endpoint, not a local build. Hosted precision is at or above
  a local 4-bit file, so a pass here is an upper bound for local use;
  the 4-bit arm narrows that for the 27B only.
- One harness as the host. A desktop host adds its own system prompt
  and tools, which this does not measure.
- One reasoning setting, provider-default sampling, ten repeats a cell.
- An arm's pins may be two hosts. Each call's row names the host that
  answered, and the scores list an arm's hosts; a difference between
  two hosts of the same weights is inside the arm's result.
- Fourteen fixtures with the author as their only writer. A fixture's
  wording is part of what is measured.
- The instructions reach the model here because the harness passes
  them. A host that drops them is a different measurement.
- Part B is agreement with contracts I authored, on public sources.
