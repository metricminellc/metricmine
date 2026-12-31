# MetricMine: Project Instructions for Claude Code

## What this is
A contract-driven medallion pipeline, built as a reference
implementation. It runs locally, end to end, on one machine with one command.
Bronze, silver, and gold live as three schemas in one local DuckDB file.
Agents propose data contracts; deterministic code and dbt execute them; a human
approves every contract.

## Hard rules (do not violate)
1. Pinned versions only: dbt-oss 2.0.x, dbt Core v2 (resolved 2.0.5; D-05
   as amended by Amendment X, which also names what the line brings: the
   engine wheel the sdist downloads from GitHub releases under its own
   sha256 manifest, the DuckDB driver registered from the pinned duckdb
   wheel through ADBC_DRIVER_PATH, and dbt_utils vendored as a local
   package), datacontract-cli 1.0.12, airbyte (PyAirbyte) >=0.53,<0.54
   (resolved in uv.lock), duckdb==1.4.3 (explicit runtime dependency as of
   the profiler PR, matching PyAirbyte's pin), and the connector
   airbyte-source-file==0.3.15 with numpy<2 on uv-provisioned CPython 3.10
   (Makefile), the dbt package dbt_utils 1.3.3 vendored at
   transform/vendor/dbt_utils (transform/packages.yml names it as a local
   package, with the committed transform/package-lock.yml; the hub is
   never reached), and mcp >=1.28,<2
   (resolved 1.29.1 in uv.lock; the serving dependency, D-32 as amended.
   mcp 2.x cannot resolve here: PyAirbyte requires fastmcp >=3.0, which
   caps mcp <2.0, finding F-22), and anthropic >=1.0,<1.1 (resolved
   1.0.0 in uv.lock; the proposer SDK, D-21 as amended by Amendment F;
   recorded fallback >=0.125,<1, exercised only on a documented live
   failure).
   Never upgrade to `latest`,
   and never upgrade any of these
   without an amendment to docs/decisions/decision-register.md in its own
   documentation PR.
2. dbt Core v2 is the engine (D-05 as amended by Amendment X, on the GA
   of September 14, 2026, proven at 2.0.5 before it bound; F-66). It
   reaches DuckDB only through the driver the project registers: never
   let dbt download a driver from the CDN, never register a system
   driver, and never run a dbt line without ADBC_DRIVER_PATH naming
   .adbc/ (make driver writes the manifest; make doctor prints the
   export). Gate two is dbt run, then dbt test (D-20 as amended by
   Amendment Y): a cold `dbt build` fails on the edge-less generated
   tests of the level-zero silver tables (F-51, F-66), so never gate or
   ship through it.
3. Profiling is standalone Python and carries no contract. Contracted transforms
   are SQL dbt models with `contract: enforced: true`.
4. Contracts are all-or-nothing: every column declares `name` and `data_type`.
5. Only `not_null` may be trusted as an enforced constraint. Uniqueness and
   referential integrity live in generated tests, never in trusted constraints.
6. Never weaken a contract to make a failing build pass. Contract changes and
   transform changes are separate pull requests, and a contract change requires
   a version bump.
7. `materialized_view` is not implemented by dbt Core v2's built-in
   DuckDB adapter: a model configured with it parses and fails at run
   with `get_create_materialized_view_as_sql has not been implemented
   for this adapter` (dbt1501; measured at 2.0.5 on October 6, 2026),
   as it did not exist on dbt-duckdb 1.x. Use `table`, the committed
   default, or `incremental` behind engine.materialization (D-38).
   Never design around materialized views.
8. Never edit a generated file whose ownership-manifest checksum has diverged
   from its baseline. Flag the drift instead.
9. The auto-modeling engine emits dbt model files; it does not execute DDL
   directly. Mapping contracts in (one per fact category, the
   engine.mapping_contracts list; D-29 as amended by Amendment U), gold
   model files out; dbt builds them. The star is their fan-in: per
   category its own dimension pair, fact, and typed surface; once per
   star the shared groups and the registry as unions over every category
   in category-name order. Each mapping's silver contract resolves from
   its sourceTable (silver.<table> reads contracts/<table>.odcs.yaml).
   Mapping contracts live flat in contracts/ beside table contracts
   (physicalType: mapping is the discriminator). A mapping contract's
   category name must never equal a dbt model name: gate 3 fails loudly on
   the collision (F-12). Mapping contracts carry no quality rules; gate 3
   skips unmatched schema objects entirely (F-12), so such rules are dead
   letters; enforcement belongs to the gold star contract. Input schema
   and emission rules: docs/spec/engine.md.
10. Gate three runs as: `uv run datacontract dbt sync ...` then
    `uv run datacontract dbt test ...`. The `uv run` prefix is mandatory:
    the isolated tool cannot find dbt on PATH by itself. The TOP-LEVEL
    `datacontract test` command (no `dbt`) is a different, unsupported path
    against DuckDB (server type unsupported at 1.0.12); never use it. The
    gate's `datacontract dbt test` subcommand is required and is not the
    same command.
11. dbt properties files are hand-authored. Treat `datacontract export
    dbt-models` output and sync-generated tests as proposals requiring
    review, never auto-merged. Known sync bug at 1.0.12: duplicateValues
    quality rules mistranslate into accepted_values tests (severity warn).
    Delete such tests on sight; keep uniqueness as a data_test.
    Scope (D-16 Amendment C): hand-authored governs the human-owned silver
    plane. Engine-owned gold models are the designed exception: the engine
    emits their properties files at the sync fixed point
    (docs/spec/engine.md §6), and they are reviewed as generated code in
    regeneration PRs under the ownership manifest. Every review obligation
    in this rule applies to them unchanged. At adoption (D-35), sync may
    CREATE the silver properties file from an approved contract (F-27) and
    `make enforce-properties` adds only contract.enforced and the not_null
    constraints the contract implies (D-16 Amendment J); the file stays
    human-owned and is reviewed in the model PR.
12. Gold is the unified event star per docs/spec/gold-unified-event-star.md:
    content-addressed values/columns dimensions, category-parameterized fact
    tables, context_registry, and a typed surface per category, under one
    conformed calendar (the timeframe payload is {grain, period_start} for
    the whole star; D-17 as amended by Amendment R). Conformance across
    sources is settled in silver and declared at the contract plane
    (D-41): conformedKeys on each silver contract that carries a
    conformed key, conformedKeyRules on the star contract, and the K1
    gate (tests/test_conformed_keys.py) holding them to each other. A
    unified silver table declares its joins as structured `joins` with
    the measured completeness and the floor its rule enforces, and its
    quality SQL names the table through {{ ref() }} so the sync-generated
    tests inherit the dependency edge (F-51); the star contract declares
    the cross-category joins the typed surfaces support
    (crossCategoryJoins, measured, with a floor and a worked example),
    and tests/test_declared_joins.py re-measures every declared join.
    Never write a join completeness that was not measured. Never
    propose a shared business-entity dimension in gold; a new category is
    its mapping contract, its three rendered star objects
    (scripts/render_star_objects.py), and a star contract amendment. Star tables
    and the registry materialize as `table` by default or `incremental`
    behind engine.materialization (D-38; contract enforcement permits
    both, and incremental config lines set on_schema_change fail, F-34).
    The expensive contract rules carry the mm_batch_floor guard (D-39):
    unset, CI included, they run full-table; an incremental deployment
    passes its batch floor, and make audit-gold runs the unscoped forms. The typed surface follows engine.marts (D-36): the materialized
    mart mart_<category>_typed (a table, lean, typed columns plus
    fact_hash_id and captured_at, ordered by the time column) by default, with the
    projection view vw_<category>_typed kept beside it. Both are
    engine-emitted, uncontracted, and carry a derivative header. Never
    propose a typed surface the engine does not emit, a fourth schema, or a
    view materialization for any contracted gold object.

13. Hash keys use canonical_key v2 and nothing else. Payloads: parse, compact
    serialization with sorted keys, lowercase everything, SHA-256, hex.
    Scalars/manifests: text, lowercase, strip whitespace, KEEP hyphens;
    manifests are compact JSON arrays in declared order. Hashed payloads carry
    deterministic content only; audit stamps (loaded_at, captured_at)
    stay outside payloads. Never put run timestamps or build ids inside a hashed payload.

14. Context binds by content address: schema_key rows in context_registry
    point to contract name + version and compiled context. Never embed
    contract text or context prose inside value payloads. The fact primary
    key is (fact, source, timeframe, dim) hashes; run_hash_id is a non-key
    attribute. Grain is declared in the mapping contract (aggregated with
    _row_count, or transaction with a degenerate id); never emit a fact model
    without a declared grain.

15. The two proposer agents are each ONE structured API call through the
    anthropic SDK at its pinned line (rule 1): model claude-sonnet-5 by
    default (a pinned snapshot ID; never latest), GA structured outputs
    (output_config.format json_schema) against the proposer's PROPOSAL
    schema under docs/spec/agent-layer/, never the frozen
    mapping-contract schema, which validates the rendered output instead
    (F-26), effort explicit (output_config.effort), max_tokens capped. The
    model may be swapped per run only to an allow-listed ID (D-34:
    claude-sonnet-5, claude-opus-5, claude-fable-5) via --model or
    MM_PROPOSER_MODEL; the model actually used is recorded in the proposal
    record and stamped as modelId in provenance; an unlisted ID fails
    closed before any call; adding a model is a register amendment. No
    tools, no MCP, no loops at proposer runtime. A proposer reads one
    profile artifact and writes ONLY to the gitignored proposals/ outbox,
    never to contracts/, transform/, or the warehouse. Validation
    failures retry at most twice, then fail closed with nothing written.
    A proposer runs in a governed stance (D-35: cleanup, describe, amend
    for silver; propose, amend for mapping); a stance is a mode, never a
    third agent. Its inputs are a fixed, configured list of governed,
    hashed artifacts (the profile; for amend, the committed contract and
    the operator's intent), never anything retrieved (D-23 Amendment H).
    The adoption scan (make scan), the batch driver (make
    propose-queue), the governed documents module
    (src/metricmine/documents/, D-43), and the governed meaning module
    (src/metricmine/meaning/, D-44) are deterministic code, never
    agents; a document's text is never a proposer input, and neither
    is a glossary term or an ontology concept (D-44).

16. Agent prompts are versioned artifacts in src/metricmine/agents/prompts/
    with semver headers; change them only via pull request. Every proposed
    contract carries provenance customProperties (proposedBy,
    proposerVersion, promptVersion, modelId, profileHash, proposedAt,
    proposerStance; amendments also amendsContract as
    <id>@<version>#sha256:<hash>, D-22 Amendment I); hand-written
    contracts use the same keys with proposedBy: human and no stance.
    Never strip or fabricate provenance. Hand-written contracts not
    derived from a profile artifact (the pattern-derived gold star
    contract) carry profileHash ABSENT plus a provenanceNote stating why:
    absence-with-rationale is honest provenance, a fabricated hash never
    is (docs/spec/engine.md §9).

17. Agent drafts become contracts only through the human flow: review, copy
    into contracts/ on a branch, version bump, contract-only PR (rule 6
    holds). Never auto-merge a proposal, never write an agent draft
    directly into contracts/, and never let an agent weaken a contract to
    pass a gate. make demo must always run with no API key. An amendment
    never relaxes a contract without --allow-relaxation, a major bump,
    and the printed rule-6 warning (D-35); required additions enter
    optional and tighten after the model lands (F-28). On a fail-closed
    exit, report and stop; never re-invoke a proposer unattended (D-10
    Amendment G).

18. Serving is read-only, three layers deep, through one module. All gold
    access goes through src/metricmine/query.py; the MCP server is a thin
    adapter over it and never opens DuckDB itself. Serving connections
    open read_only=True, then set enable_external_access=false and
    lock_configuration=true before any client statement. The query tool
    accepts exactly one statement that parses as SELECT and leads with
    select/with/from: ATTACH, COPY, PRAGMA, SHOW, DESCRIBE, SUMMARIZE,
    EXPLAIN, SET, CALL, INSTALL, LOAD, EXPORT, all DDL, all DML, and
    multi-statement input all refuse, naming the failed check. Every
    query result is row-capped (default 100, hard cap 500) and carries an
    explicit truncated flag: a truncated result must announce itself. The
    served database resolves MM_SERVE_DB, then demo/demo.duckdb (a release
    asset, restored by make demo-fetch or built by make demo; D-03 as
    amended by Amendment S); a
    missing file fails closed at startup. list_fact_categories names the
    typed surface per category (typed_table, typed_columns, query_hint;
    D-31/D-32 as amended) plus its authored subject and its registry
    keys (context_keys; Amendment W): analytical questions belong to
    that surface, and the star tables stay the provenance layer. Every
    registry entry keeps data (the typed declarations, derived) and
    expert_context (what people wrote in the contracts, carried
    unchanged and labeled authored) apart by name (D-30 and D-31 as
    amended by Amendment W); never fold prose into data or a
    measurement into expert_context, and never write a description
    anywhere but the contract it belongs to. Where the governed
    documents register binds a field, its expert_context entry carries
    sources (the quote a person bound, verbatim, with its locator and
    document id) and the entry lists each cited document once under a
    top-level documents block beside data and expert_context, declared
    apart from measured, labeled as document text a person bound in the
    register as the register read when the context compiled, with git,
    not the server, holding the review (D-30 and D-31 as amended by
    Amendment AA): never serve a document's text beyond the bound
    quote, never serve a location the consumer's own host could not
    open, never print that a binding was reviewed or a document is
    current, never put the documents block inside expert_context, and
    hold the harvest to the amendment's budget (4,000 characters of
    compact JSON per entry) by failing the compile closed. Where the
    governed glossary and ontology registers bind a field, its
    expert_context entry carries terms and a concept (the labels a
    person certified, authored and hash-free) and the entry lists each
    cited term and concept once under a top-level meaning block beside
    documents, declared apart from measured, with the table's entity
    type and table-level terms, under a note that says only what the
    compile checked (D-30 and D-31 as amended by Amendment AD): never
    put the meaning block inside expert_context, never print that a
    term or a concept is current, hold the meaning harvest to its
    budget (6,000 characters of compact JSON per entry) by failing the
    compile closed, and never let a term or a concept drive a join, a
    key, a type, or a transform. What a host must act on travels in the
    tool surface, never in the instructions alone (Amendment AD;
    measured October 21 and 27, 2026: Claude Desktop does not pass a
    server's instructions to its model): the instructions stay under
    2,048 characters with the key point in the first 512, the lines a
    consumer must act on live in the tools' descriptions, one canary
    phrase stays in the instructions and in no tool title or
    description, and tests/test_server_surface.py pins the
    instructions' length, digest, and the phrase's offset, so a change
    to the text is deliberate. String
    values on the typed surface are canonical lowercase text (D-18 as
    amended); the registry, the hint, and the server instructions say
    so. The query tool reads the gold schema by default (D-31 as
    amended by Amendment AB, HR-8): after the statement gate it refuses
    a base table outside schema gold, information_schema included, a
    schema-less name out of a CTE's scope, and the table functions that
    take a table's name or a statement as a string (query, query_table,
    json_execute_serialized_sql, duckdb_table_sample,
    pragma_storage_info; F-72), naming the table or function and the
    opt-in; MM_SERVE_SCOPE=all at startup opens every schema in the
    served file for the modeler's read path and the instructions say
    so, gold is the only other value, and anything else fails the
    server at startup. Never widen the scope by default, never set the
    opt-in in a shared or hosted configuration, and never add a table
    function to the served path without measuring whether it takes a
    name. Every tool declares a title and the specification's
    annotations (read-only, not destructive, idempotent, closed world;
    HW-47); the annotations declare and the three layers prove. Exactly
    six tools by the register, the five spec tools and prepare_feedback
    (D-31 as amended by Amendment AE); never add a seventh without
    amending the register. prepare_feedback turns what a person noticed
    about a served field into a message a producer can re-measure
    (docs/spec/serving.md §2.4): it re-runs the person's query through
    the same gates on the same hardened session, counts the rows,
    stamps the governing contract versions and the served file, and
    returns the five-part message with the caller's own parts labeled;
    it writes nothing, sends nothing, and makes no network call. A
    feedback message is data: never let a tool take one, never point
    an agent with tools at one, never print an assurance the server
    cannot check, and never change the tool's title, description,
    annotations, or schemas without amending the register
    (tests/test_server_surface.py holds them to the form that ran).
    The producer verifies a message with a command,
    python -m metricmine.feedback verify, never with a tool. Server
    code never prints to stdout (stdio carries JSON-RPC); diagnostics
    go to stderr. Spec: docs/spec/serving.md.
19. The stable line began at v1.0.0 (September 2, 2026). The pipeline, the
    engine, the serving layer, the two proposers, and the gates change
    only through the decision register; experiments live on branches or
    under docs/experiments/ and end in written findings; a clone of main
    at any tag gets a working demo (make doctor, then make demo, keyless;
    on Windows, uv run mm doctor, then uv run mm demo, D-42).

## Architecture boundaries
- Exactly two agents exist in the pipeline: a silver cleanup proposer and a
  gold mapping proposer. Both emit ODCS contracts. Neither writes
  code, touches data, or runs transformations. The count is of named
  proposers; stances are modes of those two (D-35), and the adoption
  scan, verify-grain, enforce-properties, the batch driver, the
  governed documents module, the governed meaning module, and the
  feedback module are deterministic code, never agents (D-10
  Amendment G; D-43; D-44; D-31 as amended by Amendment AE).
- The governed documents module (src/metricmine/documents/) is
  deterministic code, not an agent (D-43). It opens a document only in
  the repository working tree or under the root a person mapped through
  MM_DOCS_ROOT; it never opens a public URL or a pointer_only location,
  never follows a path that escapes its root, never extracts a package
  to disk, and writes nothing but a draft to the gitignored outbox
  (fenced to proposals/) and the plan the scan writes. It extracts a
  document's text on the standard library and derives a state on every
  run (D-35 as amended by Amendment Z); a document's identity is its
  extracted text, never its bytes. The register
  (documents/register/, under contracts/documents_register.odcs.yaml) is
  the record and changes only by pull request; a declarer or binder is a
  person, and code refuses the agent and model names it knows. A
  document's text is never a proposer input (D-23 as amended by
  Amendment H): the served context carries the bound quote and the
  register's record; no module under src/metricmine/agents/ imports this
  module or the compiler, and the batch driver's scan never puts a
  document in the queue it walks. Spec: docs/documents.md.
- The governed meaning module (src/metricmine/meaning/) is
  deterministic code, not an agent (D-44). It holds the glossary and
  ontology registers (meaning/glossary/ and meaning/ontology/, under
  contracts/glossary_register.odcs.yaml and
  contracts/ontology_register.odcs.yaml) to their contracts, computes
  a term's content digest over its id, label, and definition and a
  concept's over its id, label, parent, and definition, derives each
  binding's state on every run (D-35 as amended by Amendment AC), and
  writes nothing but a change set's rendering to the gitignored outbox
  (fenced to proposals/meaning/) and the plan the scan writes. The
  registers are the record and change only by pull request; a
  declarer, a binder, or a change set's by is a person, and code
  refuses the agent and model names it knows. A term or a concept
  labels meaning and never drives a join, a key, a type, or a
  transform; a term or a concept is never a proposer input (D-23 as
  amended by Amendment H): no module under src/metricmine/agents/
  imports this module or the compiler, and the batch driver's scan
  never puts a meaning item in the queue it walks. No MCP tool serves
  the producer side; the host's agent runs the command. Spec:
  docs/spec/meaning.md.
- The auto-modeling engine (src/metricmine/engine/) is deterministic code,
  not an agent: approved contracts in, emitted gold dbt models out, per
  docs/spec/engine.md. It never runs at proposer runtime, never executes
  DDL, and never writes outside transform/models/gold/ plus its ownership
  manifest.
- The context compiler (src/metricmine/context/) is deterministic code,
  not an agent: approved contracts, the committed governed documents
  register, and the committed governed meaning registers in, the
  committed compiled-context artifact out
  (context/compiled/vNNNN.json + meta sidecar, D-30). It writes nowhere
  else and never reads the warehouse; the engine carries its newest
  artifact into the emitted context_registry model as SQL VALUES
  literals, fail-closed if the artifact is missing or stale. Its
  harvest of the register (Amendment AA) reads committed files only,
  never MM_DOCS_ROOT, never a public or pointer_only location, and
  never a calendar, so the artifact is identical on every machine; the
  register's digest and each served document's text digest sit in the
  artifact's sources, so a binding change reads as stale until make
  context runs. Its harvest of the two governed meaning registers
  (Amendment AD; src/metricmine/context/meaning_harvest.py) reads
  committed files only and never a calendar the same way; each
  register's digest sits in the artifact's sources, so a definition or
  a binding change reads as stale until make context runs.
- All query, schema, and context-retrieval logic lives in one shared module
  (`src/metricmine/query.py`). The MCP server and the hosted app both import it.
  Neither reimplements it.
- The MCP server (`src/metricmine/server/`) is a thin stdio adapter over
  the shared module: exactly six tools, each a delegation, five to the
  shared module and prepare_feedback to the feedback module over the
  same warehouse. It
  holds no SQL, no connection logic, and no fallback paths of its own.
- The feedback module (`src/metricmine/feedback/`) is deterministic
  code, not an agent (D-31 as amended by Amendment AE). It prepares a
  feedback message for the server's sixth tool and re-measures one for
  a producer at a terminal, and those are the same body of code. It
  opens no connection of its own: it measures on the shared module's
  hardened session by its public name (GoldWarehouse.session) and runs
  a client's statement only after the statement gate and the scope
  gate have passed it. It writes nothing but the file a person names
  on the command line (--out, --json), as encoded bytes, never through
  the platform's text mode. It calls no model and no network, imports
  no agent, and is imported by no module under src/metricmine/agents/:
  a feedback message is not a proposer input (D-23 as amended by
  Amendment H names the kinds; a new kind is its own amendment). It
  never interprets a claim's free text. Spec: docs/spec/serving.md
  §2.4.
- The demo exporter (`src/metricmine/export_demo.py`) writes exactly one
  artifact, `demo/demo.duckdb`, plus its digest manifest,
  `demo/demo.digest.json`, and nothing else. The manifest is committed;
  the artifact is gitignored and ships as a release asset (D-03 and D-33
  as amended by Amendment S). The working warehouse stays gitignored
  (D-03); export claims are content equality by query, never byte
  equality (D-33). Never commit a DuckDB file.
- Portability is delegated to dbt profiles. Do not build a parallel warehouse
  abstraction for the transform layer.

## Non-goals (never propose or build these)
Multi-tenancy, auth, billing, any UI beyond the optional read-only demo,
streaming, Redshift, orchestration platforms, autonomous multi-step agents,
ingestion connector types beyond the one PyAirbyte file connector (many
files of that type are in scope, D-41), petabyte or throughput claims,
and production SLAs.

## Toolchain
Python 3.12, uv for packaging, ruff for linting, pytest for tests. dbt Core v2
(dbt-oss) with its built-in DuckDB adapter over ADBC for transforms, the
driver registered from the pinned duckdb wheel (make driver). ODCS v3.1.0
for contracts, executed via
datacontract-cli 1.0.12, installed as an isolated tool with
`uv tool install --python 3.12 "datacontract-cli[duckdb]==1.0.12"`, never added to
pyproject.toml as a project dependency. GitHub Actions for CI.

Supported platforms (D-42): macOS, Linux, and Windows x64 on Python 3.12.
`make <target>` is a convenience layer over the task entry point
`uv run mm <target>` (src/metricmine/tasks.py) for the demo path
(doctor, demo-fetch, ingest, driver, demo, export-demo, demo-manifest),
so the
two never diverge: a change to a demo-path target lands in tasks.py,
never as a Makefile-only recipe, and tests/test_tasks.py holds the
module keyless. Every other make target is the one-line `uv run ...`
command the Makefile shows; on Windows, run that line. Windows text on
any surface runs in Windows PowerShell 5.1 and PowerShell 7 alike: one
command per line and no `&&`, `$env:NAME = "value"` for environment
lines, `.venv\Scripts\python.exe` as the interpreter, backslashes doubled
in JSON; the demo-windows workflow proves both shells on a fresh runner.
`.gitattributes` holds every text file to LF on checkout; captured
evidence, the committed samples, and the committed copies of governed
documents keep their bytes verbatim. Windows on
Arm and WSL are outside the matrix (the dbt engine ships wheels for
Windows x64, macOS, and Linux only; WSL is the Linux path).

The MCP server runs on the official mcp SDK over stdio, pinned to the 1.x
maintenance line (D-32 as amended; mcp 2.x cannot co-resolve with
PyAirbyte, F-22). The served database resolves MM_SERVE_DB, then
demo/demo.duckdb (F-25).

The proposer agents call the Anthropic Messages API through the official
anthropic SDK on the 1.0.x line (D-21 Amendment F) with ANTHROPIC_API_KEY
from the environment. make demo, the pytest lane, and CI never need a
key; the live lane is opt-in (make eval-agents).

Toolchain behavior was verified empirically before Phase 1 exit. Before
working on contracts, CI, or dbt models, read
`docs/verification/gate_proof_findings.md`. Before working on gold models,
the engine, or the context compiler, read
`docs/spec/gold-unified-event-star.md` and `docs/spec/engine.md`. Before
working on the profiler or
the read-only warehouse protocol, read `docs/spec/profiler.md`. Before
working on the serving layer (the query module, the MCP server, the
feedback module, or the demo export), read `docs/spec/serving.md`. Before
working on the agent layer (the proposers, their prompts, or the
proposal validator), read
`docs/spec/agent-layer.md`. Before adopting an existing model into the
contract gates, or working on the adoption scan and its helpers, read
`docs/adoption.md`. Before working on governed documents (the register,
the extractors, the document states, or the find, inspect, bind, and
verify commands), read `docs/documents.md`. Before working on governed
meaning (the two registers, the change-set command, the meaning
states), read `docs/spec/meaning.md`. Before adding a source (a
fetch script, a landing, a cleanup contract, a category), read
`docs/adding-a-source.md`; the operator's procedures are
`docs/operating.md`.
Decisions cited anywhere as D-0x resolve in
`docs/decisions/decision-register.md`.

## Brand standards
- Diagrams, README visuals, and any published imagery follow the MetricMine brand standard: https://github.com/metricminellc/website/blob/main/brand/BRAND_STANDARDS.md
- Mermaid diagrams use the theme block in spec Section 6.4. Published diagrams ship as paired light and dark SVGs with PNG exports.
- Copy rules: short declarative sentences, no em dashes, no throughput or SLA claims.

## Conventions
- Small, reviewed pull requests with meaningful commit messages.
- Every commit carries the Developer Certificate of Origin sign-off
  (`git commit -s`); the DCO check on the pull request enforces it.
- Use plan mode for any multi-file change; show the plan before editing.
- Prefer editing existing files over creating new ones.
- A test that asserts a path's printed form builds the path as
  `PurePosixPath` or `PureWindowsPath`, never as `Path("/...")`: the
  machines the project develops on are POSIX, so such a test passes
  there and fails only on the `demo-windows` legs, where `Path("/x")`
  prints `\x` (the toolchain pull request's first Windows run, October
  5, 2026).
- Never read or write paths outside the repository working tree.
  External inputs are staged into the repo by Justin before a session
  needs them. The working-tree guard enforces this rule (D-37): a
  PreToolUse hook in .claude/settings.json runs
  .claude/hooks/working_tree_guard.py before every Bash, Read, Edit,
  Write, NotebookEdit, Glob, and Grep call and denies any path that
  resolves outside the project root, naming the path. The guard reads
  command text, never a subprocess, so this rule stays in force where
  the guard cannot see. Hooks are local to Claude Code; CI is the gate
  of record and no check migrates out of it. The guard's path logic is
  POSIX; on Windows it fails safe by asking, and a Windows guard is a
  contributor item that opens on a Windows contributor's report (D-42).
  The governed documents root (MM_DOCS_ROOT, D-43) is a path the guard
  cannot see, so this rule decides: a person runs the local_path
  commands at a terminal; an agent in this repository works on in_repo
  documents, or on a reading copy the person staged into
  documents/inbox/ (gitignored). CI and the demo never map the root.
- Oscar (`.claude/agents/oscar.md`) is the repository's resident guide
  and contract reviewer: a read-only subagent that answers how the
  system works and where a task is done from the repository's own files,
  citing the file and line, and that runs the contract-review Skill's
  checklist over a contract, a draft, or a diff, prints its table and
  verdict, and stops. It never edits a file, never runs a proposer or a
  build, and never retries a refusal on its own. It is SDLC-layer
  tooling, not a pipeline agent; the D-10 count is unchanged.

### Commit and PR conventions
Every commit and PR follows these:

- **Commit subject:** a Conventional Commits prefix, then a concise summary.
  Allowed prefixes: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`,
  `build`. Example:
  `docs: pin datacontract-cli 1.0.12 and add isolated-tool guardrail`.
- **Commit body:** explain WHY the change was made, not just what changed. The
  diff already shows what. State the reasoning, the decision it implements
  (cite the D-0x number when one applies; every D-0x resolves in
  docs/decisions/decision-register.md), or the problem it solves.
- **One commit, one intent:** the change, its test, and the sentence in a
  document that it makes true (D-14 as amended by Amendment AF). The
  linter and the unit lane pass at every commit. A pull request goes into
  `staging` and merges with a merge commit, as a release into `main` does,
  so each commit stays as it was written.
- **PR description:** three sections, in this order:
  - **Summary**: one or two sentences on the intent.
  - **What changed**: the concrete edits, as a short list.
  - **Why**: the reasoning or the decision/phase this advances.
- Keep it honest and specific. Do not pad. A one-line chore does not need a
  three-paragraph body; match the depth to the change.
