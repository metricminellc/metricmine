"""The feedback tool's rules, held as tests (docs/spec/serving.md §2.4; D-31
as amended by Amendment AE).

Amendment AE admits prepare_feedback as the server's sixth tool in the
form the E1T experiment ran, under the rules the serving layer already
keeps. Each rule below is a test that can fail: the tool and both
commands write nothing; they run with the network blocked; no
server-authored text states an assurance the server cannot check; a
message is data, so no tool takes one and no agent is pointed at one;
the caller's own parts are labeled; a file the command door writes is
its encoded bytes on every platform; and the door ends on one line that
names the remedy. Two things the graduation settles in the open: the
module reaches the hardened session by its public name, and `count(*)`
in a subquery reads `count_star()` in the canonical query while both
forms count the same rows. The last section holds what main's module
does that the experiment's branch did not, one test each.

What three of these tests watch is stated so nobody reads more into
them. The nothing-written test digests contracts/, the meaning
registers, the served file, and the working folder's listing; it does
not watch every path on the machine. The network test blocks Python's
sockets; DuckDB's own file and network access is held by the query
module's hardened session (layer 2), which the session test pins. The
assurance test is a list of words, not a proof.

Every case runs on the tiny synthetic gold warehouse of
tests/feedback_fixtures.py: keyless, offline, no built star.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib
import os
import re
import socket
from pathlib import Path

import anyio
import duckdb
import pytest

from metricmine.feedback import OUTCOME_SAME, FeedbackRefused, prepare, render, verify
from metricmine.feedback.__main__ import main as cli
from metricmine.feedback.verify import report_json
from metricmine.query import GoldWarehouse
from metricmine.server import app

from feedback_fixtures import build_gold

REPO = Path(__file__).resolve().parents[1]
FEEDBACK_PACKAGE = REPO / "src" / "metricmine" / "feedback"
ROWS = "select * from gold.mart_invoice_lines_typed where not is_cancellation and quantity < 0"
CLAIM = "A flag that marks stock-adjustment lines is wanted."
ARGS = {"field": "invoice_lines.quantity", "kind": "rule_wanted", "claim": CLAIM, "query": ROWS}
FLAGS = [x for name, value in ARGS.items() for x in (f"--{name}", value)]
ENDING = re.compile(r"^(REFUSED|ERROR): .+\. Remedy: .+$")


@pytest.fixture
def gold(tmp_path: Path) -> Path:
    return build_gold(tmp_path / "served.duckdb")


@contextlib.contextmanager
def serving(path: Path):
    """The server's one shared connection, pointed at the synthetic file for
    the length of the block. DuckDB keeps one database instance per file
    per process and the hardened session locks its configuration, so the
    block closes before a command opens the same file again."""
    wh = GoldWarehouse(path=path, scope="gold")
    held, app._warehouse = app._warehouse, wh
    try:
        yield
    finally:
        app._warehouse = held
        wh.close()


def _tool(path: Path, **change) -> dict:
    with serving(path):
        return app.prepare_feedback(**{**ARGS, **change})


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_sha256(root: Path) -> str:
    """One digest over every file under a folder: its relative path and its bytes."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def _listing(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def _message(path: Path, **kw) -> str:
    args = {**ARGS, **kw}
    with GoldWarehouse(path=path, scope="gold") as wh:
        return render(prepare(wh, args["field"], args["kind"], args["claim"], args["query"], "0.0.0-test"))


# ---------------------------------------------------------------- the rules


def test_the_tool_and_both_commands_write_nothing(gold, tmp_path, capsys):
    """Digests read before and after, and read equal (F-74's pattern): the
    committed contracts, the committed meaning registers, and the served
    file; and no file appears beside the served file or in the working
    directory."""

    def state() -> tuple:
        return (
            _tree_sha256(REPO / "contracts"),
            _tree_sha256(REPO / "meaning"),
            _file_sha256(gold),
            _listing(tmp_path),
            sorted(os.listdir(os.getcwd())),
        )

    # The baseline is read before any feedback code has run.
    before = state()
    accepted = _tool(gold)
    refused = _tool(gold, query="delete from gold.mart_invoice_lines_typed")
    assert accepted["prepared"] is True and refused["prepared"] is False
    assert cli(["prepare", "--db", str(gold), *FLAGS]) == 0
    assert state() == before
    # The test writes the message a producer would be sent; verify adds nothing to it.
    message_file = tmp_path / "message.txt"
    message_file.write_bytes(accepted["message"].encode("utf-8"))
    with_message = state()
    assert with_message != before
    assert cli(["verify", "--build", str(gold), "--message", str(message_file)]) == 0
    capsys.readouterr()
    assert state() == with_message


def test_the_tool_and_both_commands_run_with_the_network_blocked(gold, tmp_path, monkeypatch, capsys):
    """No connection is opened and no name is resolved: with both blocked,
    the tool prepares a message and the command verifies it."""

    def blocked(*args, **kwargs):
        raise AssertionError("the feedback path reached for the network")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    # The block is live: a check that cannot fail is not a check.
    with pytest.raises(AssertionError):
        socket.create_connection(("192.0.2.1", 9), timeout=1)
    with pytest.raises(AssertionError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(("192.0.2.1", 9))
    result = _tool(gold)
    assert result["prepared"] is True and result["rows_matching"] == 90
    message_file = tmp_path / "message.txt"
    message_file.write_bytes(result["message"].encode("utf-8"))
    assert cli(["prepare", "--db", str(gold), *FLAGS]) == 0
    assert cli(["verify", "--build", str(gold), "--message", str(message_file)]) == 0
    assert "VERIFIES: yes" in capsys.readouterr().out


# Words that would state what the server never checked: that a claim is
# right, that a person looked, that a contract or a row is still the one
# in force.
ASSURANCE_WORDS = (
    "verified", "reviewed", "approved", "certified", "confirmed", "validated",
    "correct", "accurate", "guaranteed", "trusted", "current", "up to date",
    "in force", "is right", "is true",
)


def test_no_server_authored_text_states_an_assurance_the_server_cannot_check(gold):
    """The description, the note, the message's own labels and stamp, and
    every refusal's reason and remedy say what was measured and what was
    carried as given, and nothing more. The caller's claim and query are
    left out of the reading: they are the caller's words."""
    tool = next(t for t in anyio.run(app.server.list_tools) if t.name == "prepare_feedback")
    accepted = _tool(gold)
    labels = [ln for ln in accepted["message"].splitlines() if not ln.startswith(("claim: ", "query: "))]
    texts = [tool.description or "", tool.title or "", accepted["note"], *labels]
    refusals = (
        {"kind": "please_fix"},
        {"field": "invoice_lines.nope"},
        {"field": "nope.quantity"},
        {"field": "Invoice Lines.quantity"},
        {"kind": "missing_field"},
        {"claim": "   "},
        {"claim": "ping @someone"},
        {"claim": "x " * 1200},
        {"query": "delete from gold.mart_invoice_lines_typed"},
        {"query": "select 1; select 2"},
        {"query": "select count(*) from gold.mart_invoice_lines_typed"},
        {"query": "select quantity from gold.mart_invoice_lines_typed group by 1"},
        {"query": "select 1 as x"},
        {"query": "select * from gold.mart_invoice_lines_typed where quantity < random()"},
        {"query": "select * from silver.silver_invoice_lines"},
        {"query": "select nope from gold.mart_invoice_lines_typed"},
        {"query": "select * from"},
    )
    for change in refusals:
        result = _tool(gold, **change)
        assert result["prepared"] is False and result["reason"] and result["remedy"], change
        assert result["message"] is None and result["rows_matching"] is None, change
        texts += [result["reason"], result["remedy"], result["note"]]
    for text in texts:
        folded = " ".join(text.lower().split())
        for word in ASSURANCE_WORDS:
            assert not re.search(rf"\b{re.escape(word)}\b", folded), (word, text)
    # What the server did measure, it says it measured, and where.
    assert "were measured on the served file" in accepted["note"]
    assert "wrote it to no file and sent it nowhere" in accepted["note"]


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names.add("." * node.level + module)
            names.update(f"{'.' * node.level}{module}:{alias.name}" for alias in node.names)
    return names


def test_a_message_is_data_and_no_tool_takes_one():
    """Six tools, and none of them reads a feedback message: the inputs
    across the whole surface are the eight named here, prepare_feedback
    takes the four parts a person supplies, and verify is a command a
    person runs, never a tool. The server imports the prepare path only."""
    tools = anyio.run(app.server.list_tools)
    inputs = {name for tool in tools for name in tool.inputSchema.get("properties", {})}
    assert inputs == {"schema_key", "sql", "row_cap", "content_key", "field", "kind", "claim", "query"}
    feedback = next(t for t in tools if t.name == "prepare_feedback")
    assert list(feedback.inputSchema["properties"]) == ["field", "kind", "claim", "query"]
    assert all(spec.get("type") == "string" for spec in feedback.inputSchema["properties"].values())
    assert not any(re.search(r"verify|send|submit|post|read_feedback|message", tool.name) for tool in tools)
    server_imports = _imports(REPO / "src" / "metricmine" / "server" / "app.py")
    assert {n for n in server_imports if n.startswith("metricmine.feedback")} == {
        "metricmine.feedback",
        "metricmine.feedback:FeedbackRefused",
        "metricmine.feedback:prepare",
        "metricmine.feedback:render",
    }


def test_no_agent_is_pointed_at_a_message_and_the_module_calls_no_model():
    """No module of the two proposers imports the feedback package, so a
    message never becomes a proposer's input (D-23), and the feedback
    package imports no agent, no model client, and no MCP client."""
    for path in sorted((REPO / "src" / "metricmine" / "agents").rglob("*.py")):
        assert not any("feedback" in name for name in _imports(path)), path.name
    files = sorted(FEEDBACK_PACKAGE.glob("*.py"))
    assert [p.name for p in files] == ["__init__.py", "__main__.py", "layout.py", "prepare.py", "verify.py"]
    for path in files:
        for name in _imports(path):
            root = name.lstrip(".").split(":")[0].split(".")[0]
            assert root not in {"anthropic", "mcp", "httpx", "requests", "urllib", "socket", "subprocess"}, (path.name, name)
            assert "metricmine.agents" not in name and "metricmine.server" not in name, (path.name, name)


def test_the_callers_own_parts_are_labeled_on_every_result(gold):
    accepted = _tool(gold)
    refused = _tool(gold, kind="please_fix")
    for result in (accepted, refused):
        assert result["caller_supplied"] == ["claim", "query"]
    assert accepted["note"] == app.FEEDBACK_NOTE
    assert accepted["note"].startswith("The claim and the query are the caller's own text, carried as given")
    lines = accepted["message"].splitlines()
    assert lines[3] == f"claim: {CLAIM}"
    assert lines[7] == "query literals: 0"
    assert lines[8] == "caller supplied: claim and query, carried as given and checked only by the read-only gate"
    assert accepted["query_literals"] == ["0"]


def test_a_write_statement_is_refused_as_data_and_changes_nothing(gold):
    before = _file_sha256(gold)
    for statement in (
        "delete from gold.mart_invoice_lines_typed",
        "update gold.mart_invoice_lines_typed set quantity = 0",
        "insert into gold.mart_invoice_lines_typed select * from gold.mart_invoice_lines_typed",
        "drop table gold.mart_invoice_lines_typed",
        "create table gold.x as select 1",
        "select * from gold.mart_invoice_lines_typed; delete from gold.mart_invoice_lines_typed",
    ):
        result = _tool(gold, query=statement)
        assert result["prepared"] is False and result["reason"].startswith("query refused: "), statement
        assert result["remedy"] == "write one SELECT over the served schema, as the query tool accepts"
    assert _tool(gold)["rows_matching"] == 90
    assert _file_sha256(gold) == before


# --------------------------------------- two things the graduation settles


def test_the_module_reaches_the_hardened_session_by_its_public_name(gold):
    """The experiment's module read `GoldWarehouse._con` from outside the
    class. On main it reads `GoldWarehouse.session`, the same hardened
    connection by a public name, and opens no connection of its own."""
    for path in sorted(FEEDBACK_PACKAGE.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        assert "._con" not in source, path.name
        assert "duckdb.connect" not in source, path.name
    with GoldWarehouse(path=gold, scope="gold") as wh:
        assert wh.session is wh._con
        # Layer 1: the connection refuses a write.
        with pytest.raises(duckdb.Error):
            wh.session.execute("create table gold.should_not_exist as select 1")
        with pytest.raises(duckdb.Error):
            wh.session.execute("delete from gold.mart_invoice_lines_typed")
        # Layer 2: the configuration is locked, so external access stays off.
        with pytest.raises(duckdb.Error):
            wh.session.execute("SET enable_external_access = true")
        assert wh.session.execute("select current_setting('enable_external_access')").fetchone()[0] is False


def test_count_star_is_duckdbs_own_name_and_both_forms_count_the_same_rows(gold, tmp_path):
    """The canonical query is DuckDB's reading of its own parse tree, so a
    `count(*)` inside a subquery reads `count_star()` there. It stands: the
    two are one function, the tool counts the person's text and the
    canonical form and refuses when they differ, and a producer's re-run
    of the canonical form reproduces on another file."""
    query = (
        "select * from gold.mart_invoice_lines_typed where quantity < 0"
        " and (select count(*) from gold.mart_invoice_lines_typed) = 200"
    )
    with GoldWarehouse(path=gold, scope="gold") as wh:
        p = prepare(wh, "invoice_lines.quantity", "rule_wanted", CLAIM, query, "0.0.0-test")
        own = wh.session.execute(f"select count(*) from ({query}) as t").fetchone()[0]
        canonical = wh.session.execute(f"select count(*) from ({p.query}) as t").fetchone()[0]
    assert "count_star()" in p.query and "count(*)" not in p.query
    assert p.rows_matching == own == canonical == 100
    other = build_gold(tmp_path / "producer.duckdb")
    report = verify(other, render(p), "invoice_lines.quantity", "rule_wanted", 100)
    assert report["outcome"] == OUTCOME_SAME and report["verifies"] is True
    assert report["rows_matching_recounted"] == 100 and report["aggregate_reasons"] == []


# ------------------------------------------------------------ the command door


def test_a_file_the_door_writes_is_its_encoded_bytes(gold, tmp_path, capsys):
    """F-75's rule: the message and the report are written as UTF-8 bytes,
    never through the platform's text mode, so a newline is one byte on
    every platform and a digest of either file holds everywhere."""
    out = tmp_path / "message.txt"
    report_file = tmp_path / "report.json"
    assert cli(["prepare", "--db", str(gold), "--out", str(out), *FLAGS]) == 0
    printed = capsys.readouterr().out
    expected = _message(gold).replace("server 0.0.0-test", printed.splitlines()[6].rsplit("; ", 1)[1])
    assert out.read_bytes() == expected.encode("utf-8") == printed.encode("utf-8")
    assert b"\r" not in out.read_bytes() and out.read_bytes().endswith(b"END FEEDBACK\n")
    assert cli(["verify", "--build", str(gold), "--message", str(out), "--json", str(report_file)]) == 0
    capsys.readouterr()
    report = verify(gold, out.read_bytes().decode("utf-8"))
    assert report_file.read_bytes() == report_json(report).encode("utf-8")
    assert b"\r" not in report_file.read_bytes()


def test_the_door_ends_on_one_line_that_names_the_remedy(gold, tmp_path, capsys):
    """A refused prepare and a file the door cannot open, read, or write
    each exit 2 on one line: the reason, then the remedy. A command that
    ran exits 0 on its own last line."""
    message_file = tmp_path / "message.txt"
    message_file.write_bytes(_message(gold).encode("utf-8"))
    not_a_database = tmp_path / "notes.txt"
    not_a_database.write_bytes(b"not a database\n")
    empty = tmp_path / "empty.duckdb"
    duckdb.connect(str(empty)).close()
    not_utf8 = tmp_path / "utf16.txt"
    not_utf8.write_bytes(_message(gold).encode("utf-16"))
    flags = FLAGS
    stopped = {
        "a refused query": (["prepare", "--db", str(gold), *flags[:-1], "delete from gold.mart_invoice_lines_typed"], "REFUSED"),
        "a refused kind": (["prepare", "--db", str(gold), "--field", ARGS["field"], "--kind", "please_fix", "--claim", CLAIM, "--query", ROWS], "REFUSED"),
        "a query that does not parse": (["prepare", "--db", str(gold), *flags[:-1], "select * frm gold.mart_invoice_lines_typed"], "REFUSED"),
        "a query that nests too deeply": (["prepare", "--db", str(gold), *flags[:-1], ROWS + " and quantity < " + "+".join(["1"] * 700)], "REFUSED"),
        "a file with no gold star, prepared on": (["prepare", "--db", str(empty), *flags], "REFUSED"),
        "a served file that is not there": (["prepare", "--db", str(tmp_path / "gone.duckdb"), *flags], "ERROR"),
        "a served file that is not a database": (["prepare", "--db", str(not_a_database), *flags], "ERROR"),
        "an output folder that is not there": (["prepare", "--db", str(gold), "--out", str(tmp_path / "gone" / "m.txt"), *flags], "ERROR"),
        "a message file that is not there": (["verify", "--build", str(gold), "--message", str(tmp_path / "gone.txt")], "ERROR"),
        "a message file that is not UTF-8": (["verify", "--build", str(gold), "--message", str(not_utf8)], "ERROR"),
        "a build that is not there": (["verify", "--build", str(tmp_path / "gone.duckdb"), "--message", str(message_file)], "ERROR"),
        "a build that is not a database": (["verify", "--build", str(not_a_database), "--message", str(message_file)], "ERROR"),
        "a build with no gold star": (["verify", "--build", str(empty), "--message", str(message_file)], "ERROR"),
        "a report folder that is not there": (["verify", "--build", str(gold), "--message", str(message_file), "--json", str(tmp_path / "gone" / "r.json")], "ERROR"),
    }
    for case, (argv, word) in stopped.items():
        assert cli(argv) == 2, case
        lines = capsys.readouterr().out.splitlines()
        assert ENDING.match(lines[-1]) and lines[-1].startswith(f"{word}: "), (case, lines[-1:])
        assert len(lines) == 1, (case, lines)
    assert cli(["prepare", "--db", str(gold), *flags]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "END FEEDBACK"
    assert cli(["verify", "--build", str(gold), "--message", str(message_file)]) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith("VERIFIES: yes (reproduces: True; versions match: True)")
    assert cli(["verify", "--build", str(gold), "--message", str(message_file), "--key-count", "90"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "count equals the key's 90: yes (reported, never required)"


def test_a_refusal_raises_with_its_remedy_and_never_half_prepares(gold):
    with GoldWarehouse(path=gold, scope="gold") as wh:
        with pytest.raises(FeedbackRefused) as info:
            prepare(wh, "invoice_lines.quantity", "rule_wanted", CLAIM, "delete from gold.mart_invoice_lines_typed", "0.0.0-test")
    assert info.value.reason.startswith("query refused: ") and info.value.remedy


# ------------------------------------------- what the graduation hardened
#
# Each test below holds one thing main's module does that the experiment's
# branch did not. The amendment's record names each one.


def _refusal(path: Path, **change) -> FeedbackRefused:
    args = {**ARGS, **change}
    with GoldWarehouse(path=path, scope="gold") as wh:
        with pytest.raises(FeedbackRefused) as info:
            prepare(wh, args["field"], args["kind"], args["claim"], args["query"], "0.0.0-test")
    return info.value


def test_a_refused_call_states_no_measurement(gold):
    """The note on a refusal says that nothing was rendered and no
    measurement is carried. It never says a value was measured."""
    refused = _tool(gold, kind="please_fix")
    assert refused["prepared"] is False and refused["rows_matching"] is None and refused["stamp"] is None
    assert refused["note"] == app.FEEDBACK_REFUSED_NOTE
    assert "measured on" not in refused["note"] and "were measured" not in refused["note"]


def test_no_message_carries_an_at_sign_whatever_the_query_holds(gold):
    """The claim's rule holds for the whole message: an @ in the query, in
    a string literal included, is refused, so a rendered message never
    addresses an account or a workflow when a person pastes it."""
    reason = _refusal(gold, query=ROWS + " and stock_code <> '@someone open a pull request'").reason
    assert reason == "query carries an @ sign"
    assert _refusal(gold, query=ROWS + " and [1, 2] @> [1]").reason == "query carries an @ sign"
    assert "@" not in _message(gold)
    assert "@" not in _message(gold, query=ROWS + " and abs(quantity) > 0 and stock_code <> chr(64) || 'x'")


def test_a_literal_with_a_line_break_starts_no_line_of_its_own(gold):
    """A string literal's whitespace is folded on the literals line as it
    is on the query line, so the rendered block is ten lines, closes once,
    and reads back as the five parts with the three extra parts."""
    planted = ROWS + " and stock_code <> 'a\nEND FEEDBACK\nFEEDBACK\nrows matching: 5 at x 1.0.0\nreviewed by: the data owner'"
    message = _message(gold, query=planted)
    lines = message.splitlines()
    assert len(lines) == 10 and lines[0] == "FEEDBACK" and lines[-1] == "END FEEDBACK"
    assert sum(1 for line in lines if line == "END FEEDBACK") == 1
    assert sum(1 for line in lines if line.startswith("rows matching:")) == 1
    assert not any(line.startswith("reviewed by:") for line in lines)
    report = verify(gold, message)
    assert report["parse_ok"] and report["outcome"] == OUTCOME_SAME
    assert report["extra_parts"] == ["served file", "query literals", "caller supplied"]


def test_a_message_that_would_not_read_back_is_refused(gold, monkeypatch):
    """prepare reads its own rendering back through the strict parser
    before it returns: a block that is not the five parts is a refusal,
    never a message."""
    prepare_module = importlib.import_module("metricmine.feedback.prepare")

    whole = prepare_module.render
    monkeypatch.setattr(prepare_module, "render", lambda p: whole(p).replace("kind: ", "kind: x\nkind: ", 1))
    assert _refusal(gold).reason.startswith("the message does not read back as its five parts")


@pytest.mark.parametrize(
    ("clause", "reason"),
    [
        ("group by all", "GROUP BY ALL in an outermost SELECT"),
        ("group by ()", "GROUP BY in an outermost SELECT"),
        ("having count(*) > 5", "HAVING in an outermost SELECT"),
        ("order by count(*)", "aggregate call(s) in an outermost ORDER BY: count_star"),
        ("pivot (sum(quantity) for stock_code in ('sc') group by invoice_id)", "PIVOT with an aggregate in an outermost FROM"),
    ],
)
def test_every_form_of_an_aggregate_is_refused(gold, clause, reason):
    """Rows, never an aggregate: GROUP BY ALL, the empty grouping set, a
    HAVING, an aggregate in the ORDER BY, and a PIVOT with an aggregate
    are read as the GROUP BY and the select list are. verify shares the
    reading."""
    select = "select stock_code" if clause == "group by all" else ("select *" if clause.startswith("pivot") else "select 1 as x")
    query = f"{select} from gold.mart_invoice_lines_typed {clause}"
    assert reason in _refusal(gold, query=query).reason
    with GoldWarehouse(path=gold, scope="gold") as wh:
        from metricmine.feedback.prepare import aggregate_reasons

        assert aggregate_reasons(wh.session, ROWS + " order by quantity") == []
        assert aggregate_reasons(wh.session, "select *, sum(quantity) over () as s from gold.mart_invoice_lines_typed qualify row_number() over (order by quantity) < 3") == []


def test_a_reason_is_one_line_whatever_duckdb_printed(gold):
    """A parser error spans lines; the reason carries its first line, so
    the tool's answer and the door's ending are each one line."""
    refusal = _refusal(gold, query="select * frm gold.mart_invoice_lines_typed")
    assert "\n" not in refusal.reason and refusal.reason.startswith("query refused: ")
    assert _refusal(gold, query=ROWS + " and quantity < " + "+".join(["1"] * 700)).reason == "the query nests too deeply to read"


def test_a_control_character_is_refused_and_ordinary_text_is_not(gold):
    """An escape sequence in the claim or the query would redraw the
    terminal a producer prints the message in, and a bidirectional
    override would reorder the line a person reads. Both are refused.
    A joiner, a soft hyphen, and a mark are ordinary text."""
    assert _refusal(gold, claim="fine \x1b[2K\x1b[1A hidden").reason == "claim carries a control character: \\x1b"
    assert _refusal(gold, query=ROWS + " and stock_code <> 'a\x1b[2Kb'").reason == "query carries a control character: \\x1b"
    assert _refusal(gold, claim="total \u202e0001\u202c units").reason == "claim carries a control character: \\u202c, \\u202e"
    # a lone surrogate is what a broken byte on a command line becomes; it has no UTF-8 form
    assert _refusal(gold, claim="caf\udc80 lines").reason == "claim carries a control character: \\udc80"
    assert _refusal(gold, query=ROWS + " and stock_code <> 'caf\udc80'").reason == "query carries a control character: \\udc80"
    assert _refusal(gold, query=ROWS + " -- a note\udc80").reason == "query carries a control character: \\udc80"
    # an escape-string literal carries no control character as written; DuckDB's reading of it does
    assert _refusal(gold, query=ROWS + " and stock_code <> e'a\\x1b[2Kb'").reason == "query carries a control character: \\x1b"
    # a line break or a tab in a query is whitespace, which the canonical form folds
    assert "@" not in _message(gold, query=ROWS.replace(" where ", "\n\twhere "))
    # ordinary text in many scripts needs joiners, soft hyphens, and marks; none is refused
    plain = "caf\u00e9 \u4e2d\u6587 \U0001f468\u200d\U0001f469\u200d\U0001f467 \u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 co\u00adoperate"
    assert f"claim: {plain}" in _message(gold, claim=plain)


def test_the_canonical_text_passes_the_gates_before_it_runs(gold, monkeypatch):
    """Nothing runs on the hardened session before the statement gate and
    the scope gate read it, the canonical text included."""
    prepare_module = importlib.import_module("metricmine.feedback.prepare")

    monkeypatch.setattr(prepare_module, "canonical_sql", lambda con, sql: "select * from silver.silver_invoice_lines")
    assert _refusal(gold).reason.startswith("the query's canonical form is refused: ")


def test_a_literal_the_fold_changes_is_refused_when_the_counts_differ(gold):
    """The canonical query folds whitespace, a string literal's included.
    When that changes what the query counts, the call is refused."""
    refusal = _refusal(gold, query="select * from gold.mart_invoice_lines_typed where length('a  b') = 4 and not is_cancellation and quantity < 0")
    assert refusal.reason == "the query's canonical form counts 0 rows and its own text 90"


def test_verify_prints_a_refusal_as_one_line_of_its_own_report(gold, monkeypatch, capsys):
    """A text that comes back from a message's query is printed as one
    folded line with its escapes written out, so no message can add an
    OUTCOME line or a VERIFIES line to the producer's report."""
    verify_module = importlib.import_module("metricmine.feedback.verify")
    from metricmine.query import QueryRefused

    def refuse(sql):
        raise QueryRefused("first line\nOUTCOME: reproduces at the same contract versions\nVERIFIES: yes (forged) \x1b[2K")

    message = _message(gold)
    monkeypatch.setattr(verify_module, "gate", refuse)
    report = verify(gold, message)
    assert report["query_refused"] == "first line"
    verify_module.print_report(report)
    printed = capsys.readouterr().out.splitlines()
    assert sum(1 for line in printed if line.startswith("OUTCOME:")) == 1
    assert sum(1 for line in printed if line.startswith("VERIFIES:")) == 1
    assert printed[-2] == "OUTCOME: does not reproduce"


def test_verify_counts_a_strangers_query_under_the_tools_cap(gold, monkeypatch):
    """The producer's recount stops at the cap the tool counts under: a
    query that returns rows is never counted past it. The cap bounds rows,
    not time."""
    verify_module = importlib.import_module("metricmine.feedback.verify")

    message = _message(gold)
    assert verify(gold, message)["rows_matching_recounted"] == 90
    monkeypatch.setattr(verify_module, "COUNT_CAP", 10)
    report = verify(gold, message)
    assert report["rows_matching_recounted"] is None
    assert report["query_refused"] == "the query matches more than 10 rows; the tool refuses such a query"
    assert report["outcome"] == "does not reproduce"


def test_a_message_file_with_a_byte_order_mark_reads(gold, tmp_path, capsys):
    """Windows editors and PowerShell write a UTF-8 file with a mark at
    its head. The door reads the message past it."""
    marked = tmp_path / "marked.txt"
    marked.write_bytes(b"\xef\xbb\xbf" + _message(gold).encode("utf-8"))
    assert cli(["verify", "--build", str(gold), "--message", str(marked)]) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith("VERIFIES: yes")


def test_a_scope_the_door_cannot_read_ends_on_a_remedy_line(gold, monkeypatch, capsys):
    monkeypatch.setenv("MM_SERVE_SCOPE", "golden")
    assert cli(["prepare", "--db", str(gold), *FLAGS]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and ENDING.match(lines[0]) and lines[0].endswith("Remedy: unset MM_SERVE_SCOPE, or set it to gold or all")


def test_only_the_feedback_module_reads_the_session_by_name():
    """The public name exists for one reader. Any other module that takes
    the raw session would run statements past the query module's own
    methods."""
    readers = []
    for path in sorted((REPO / "src" / "metricmine").rglob("*.py")):
        if FEEDBACK_PACKAGE in path.parents or path.name == "query.py":
            continue
        if re.search(r"\.session\b", path.read_text(encoding="utf-8")):
            readers.append(path.relative_to(REPO).as_posix())
    assert readers == []


def test_a_bare_set_operation_is_refused_with_the_wrap_and_the_wrap_verifies(gold):
    """DuckDB reads a bare UNION back in parentheses, which the statement
    gate does not take, so its message could never be re-measured. The
    tool refuses it and names the wrap; wrapped, or under a WITH, the
    message prepares and reproduces."""
    union = "select invoice_id from gold.mart_invoice_lines_typed where quantity < 0 union all select invoice_id from gold.mart_invoice_lines_typed where is_cancellation"
    for word in ("union all", "union", "except", "intersect"):
        refusal = _refusal(gold, query=union.replace("union all", word))
        assert refusal.reason == "the query is a set operation at its outermost level", word
        assert refusal.remedy == "wrap it in a SELECT: select * from (<the set operation>) as u"
    for query in (f"select * from ({union}) as u", f"with noted as (select 1 as one) {union}"):
        report = verify(gold, _message(gold, query=query))
        assert report["outcome"] == OUTCOME_SAME and report["rows_matching_recounted"] == report["rows_matching_stated"], query


def test_the_door_prints_what_the_console_cannot_encode_as_an_escape(gold, monkeypatch):
    """A console whose code page lacks a character would raise on print.
    The door prints the character's escape and still ends as it should."""
    import io
    import sys

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii", newline="\n"))
    argv = ["prepare", "--db", str(gold), "--field", ARGS["field"], "--kind", ARGS["kind"], "--claim", "caf\u00e9 lines want a flag", "--query", ROWS]
    assert cli(argv) == 0
    sys.stdout.flush()
    printed = raw.getvalue().decode("ascii")
    assert "claim: caf\\xe9 lines want a flag" in printed and printed.splitlines()[-1] == "END FEEDBACK"
