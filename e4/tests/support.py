"""Shared helpers for E4's tests."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from e4 import config


def served_file_present() -> bool:
    path = config.SERVED_PATH
    return path.is_file() and path.stat().st_size == config.SERVED_BYTES


def proposals() -> list[dict]:
    """A recorded, valid proposal for each Part B fixture, keyed the way the
    stand-in finds it: the stance's prompt and the profile's content hash."""
    from e4 import proposer

    h = proposer._head()
    out = []
    for fx in config.fixtures_b():
        spec, kwargs = proposer.build_run(fx)
        _meta, body = h.harness.parse_prompt_front_matter(spec.prompt_path)
        artifact = json.loads(Path(kwargs["profile"]).read_text(encoding="utf-8"))
        recorded = config.REPO / "tests" / "agents" / "fixtures" / "recorded" / f"{fx['id']}.proposal.json"
        if not recorded.exists():
            recorded = config.E4 / "tests" / "data" / f"{fx['id']}.proposal.json"
        out.append(
            {
                "id": fx["id"],
                "system_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
                "needle": artifact["content_hash"],
                "text": recorded.read_text(encoding="utf-8"),
            }
        )
    return out


def batch_env(base_url: str, ledger: Path, plan: dict | None = None, scale: str = "0.001") -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("E4_")}
    env.update(
        {
            "E4_BASE_URL": base_url,
            "E4_LEDGER_DIR": str(ledger),
            "E4_TIME_SCALE": scale,
            config.KEY_ENV: "stand-in-key-for-tests",
            "PYTHONPATH": str(config.REPO),
        }
    )
    if plan is not None:
        env["E4_TEST_PLAN"] = json.dumps(plan)
    return env


def run_cli(args: list[str], env: dict, timeout: float = 600.0) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "e4", *args], cwd=config.REPO, env=env, capture_output=True, text=True, timeout=timeout)


def _default_interrupt() -> None:
    # A test run started in the background of a script inherits "ignore" for the interrupt
    # signal; the batch under test must hear it whatever started the tests.
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def start_cli(args: list[str], env: dict) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "e4", *args], cwd=config.REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        preexec_fn=_default_interrupt,
    )  # fmt: skip
