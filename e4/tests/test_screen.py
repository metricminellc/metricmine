"""The screen catches each class it names, and tells a hold from a block."""

from __future__ import annotations

import re

import pytest

from e4 import config, screen


def run(tmp_path, text: str, *, authored: bool = False, name: str = "r01.a1.jsonl") -> tuple[int, list[str]]:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    lines: list[str] = []
    return screen.run([tmp_path], authored=authored, out=lines.append), lines


def test_a_clean_ledger_is_clean(tmp_path):
    code, lines = run(tmp_path, '{"e":"result","message":{"content":"Carrier ev had the highest average delay."}}\n')
    assert code == 0 and lines == ["SCREEN-CLEAN 1 files"]


@pytest.mark.parametrize(
    "text,label",
    [
        ("see /Users" + "/someone/code/file.txt", "local path"),
        ("see /home" + "/runner/work", "local path"),
        ("open ~" + "/notes.txt", "local path"),
        ("at /var" + "/folders/ab/T/x", "local path"),
        ("write to someone@" + "a-real-host.io today", "email address"),
        ('{"content": "the file is at C:' + '\\\\Users\\\\someone"}', "local path"),
        ("key sk-or-" + "v1-abcdef0123456789abcdef", "token or key"),
        ("key sk-" + "ant-api03-zzzz", "token or key"),
        ("Authorization: Bearer " + "abcdefghijklmnop1234", "token or key"),
        ("OPENROUTER_API_KEY" + "=whatever", "token or key"),
        ("token ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789", "token or key"),
    ],
)
def test_each_blocking_class_blocks(tmp_path, text, label):
    code, lines = run(tmp_path, text + "\n")
    assert code == 1 and lines[-1].startswith("SCREEN-BLOCKED 1 of 1 files")
    assert label in lines[0] and "line(s) 1" in lines[0]
    assert text.split()[-1] not in "\n".join(lines), "the screen never prints what it matched"


def test_the_keys_own_value_blocks_whatever_its_shape(tmp_path, monkeypatch):
    monkeypatch.setenv(config.KEY_ENV, "an-odd-shaped-secret-value")
    code, lines = run(tmp_path, '{"content":"x an-odd-shaped-secret-value y"}\n')
    assert code == 1 and "the API key's own value" in lines[0] and "an-odd-shaped-secret-value" not in "\n".join(lines)


def test_this_machines_names_block(tmp_path, monkeypatch):
    monkeypatch.setattr(screen, "machine_names", lambda: ["someaccount", "Some Person"])
    code, lines = run(tmp_path, "run by someaccount on a laptop\n")
    assert code == 1 and "account or machine name" in lines[0]
    code, lines = run(tmp_path, "signed, Some Person\n")
    assert code == 1
    code, lines = run(tmp_path, "someaccounting is a different word\n")
    assert code == 0


def test_a_copy_rule_word_in_a_models_text_holds_and_does_not_block(tmp_path):
    word = "car" + "eer"
    code, lines = run(tmp_path, f'{{"content":"a long {word} of flights"}}\n')
    assert code == 3 and lines[-1].startswith("SCREEN-HOLD 1 of 1 files") and "HOLD" in lines[0]
    code, lines = run(tmp_path, f"a {word} note\n", authored=True, name="KEY.md")
    assert code == 1 and "BLOCKED" in lines[-2]


def test_an_em_dash_blocks_authored_text_only(tmp_path):
    dash = "\u2014"
    assert run(tmp_path, f"a model wrote this {dash} with a dash\n")[0] == 0
    code, lines = run(tmp_path, f"an authored line {dash} with a dash\n", authored=True, name="README.md")
    assert code == 1 and "em dash" in lines[0]


def test_a_block_outranks_a_hold_and_a_binary_file_blocks(tmp_path):
    word = "hir" + "ing"
    (tmp_path / "a.jsonl").write_text(f"{word}\n", encoding="utf-8")
    (tmp_path / "b.jsonl").write_text("/Users" + "/x/y\n", encoding="utf-8")
    lines: list[str] = []
    assert screen.run([tmp_path], out=lines.append) == 1 and lines[-1].startswith("SCREEN-BLOCKED 1 of 2")
    (tmp_path / "b.jsonl").unlink()
    (tmp_path / "c.bin").write_bytes(b"\x00\x01")
    assert screen.run([tmp_path], out=lines.append) == 1


def test_the_instruments_own_text_is_clean():
    """The key, the README, the data files, and the source: no em dash, no
    copy-rule word (the screen's own pattern aside), no key shape, no path."""
    authored = [config.KEY_PATH, config.E4 / "README.md", config.ARMS_PATH, config.FIXTURES_A_PATH, config.FIXTURES_B_PATH]
    authored += sorted(p for p in config.E4.rglob("*.py") if "__pycache__" not in p.parts and p.name != "test_screen.py")
    for path in authored:
        text = path.read_text(encoding="utf-8")
        blocks, _holds = screen.screen_text(text, authored=path.name != "screen.py", names=None, secret=None)
        if path.name == "screen.py":
            blocks.pop("token or key", None)  # its own patterns spell the shapes they catch
            blocks.pop("local path", None)
        assert not blocks, f"{config.rel(path)}: {blocks}"
        assert not re.search("\u2014", text), f"{config.rel(path)} carries an em dash"


@pytest.mark.parametrize(
    "line",
    [
        '{"content": "Option A:\\nUse the typed table. Q:\\tHow many? Plan B:\\r\\n1. call the tool"}',
        '{"content": "sample value a.customer@' + 'example.com in the profile"}',
        '{"content": "contracts/silver_invoice_lines@1.2.0.odcs.yaml and gold_flights_mapping@v1.0.0.odcs.yaml"}',
        '{"content": "about ~/5 of flights; see https://site.example/home/page and https://x.example/Users/guide"}',
        '{"content": "Bearer authentication is not needed here"}',
        '{"content": "the engine printed <home>/code and <repo>/demo/demo.duckdb"}',
        '{"content": "I will resume the count after the join"}',
        '{"content": "ratio 3:\\\\x is not a path"}',
    ],
)
def test_what_is_not_private_never_blocks_or_holds(tmp_path, line):
    code, lines = run(tmp_path, line + "\n")
    assert code == 0, lines


def test_a_json_file_is_read_by_its_strings_and_authored_text_keeps_the_stricter_word_list(tmp_path):
    (tmp_path / "scores.json").write_text('{"note": "line one\\nA:\\nline two", "path": "/Users' + '/someone/x"}', encoding="utf-8")
    lines: list[str] = []
    assert screen.run([tmp_path], out=lines.append) == 1 and "local path" in lines[0]
    blocks, holds = screen.screen_text("we " + "res" + "ume here", authored=False, names=None, secret=None)
    assert not blocks and not holds
    blocks, _ = screen.screen_text("we " + "res" + "ume here", authored=True, names=None, secret=None)
    assert "career or employer language" in blocks
