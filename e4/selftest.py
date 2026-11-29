"""The self-test: the instruments' own tests, on the machine that will run the batch.

    uv run python -m e4 selftest

It runs e4/tests with pytest: every instrument against a stand-in for
OpenRouter on this machine, and the host loop against the real server on
the pinned served file. No request leaves the machine and no key is read:
the tests run with a stand-in address and a ledger of their own, and the
API key is taken out of their environment.

It ends on SELFTEST-GREEN with the number of tests that passed, or on
SELFTEST-STOP with the tests' own last lines. The number is fixed here,
so a test that was skipped or not collected is a stop, not a pass.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile

from e4 import config

EXPECTED_PASSED = 356  # the suite's own count when the instruments were cut; test_key.py holds the two equal


def _count(summary: str, word: str) -> int:
    found = re.search(rf"(\d+) {word}", summary)
    return int(found.group(1)) if found else 0


def run(out=print) -> int:
    if not (config.SERVED_PATH.is_file() and config.SERVED_PATH.stat().st_size == config.SERVED_BYTES):
        out(f"SELFTEST-STOP {config.rel(config.SERVED_PATH)} is missing; run: uv run mm demo-fetch")
        return 2
    if shutil.which("datacontract") is None:
        out(f"SELFTEST-STOP the contract linter (datacontract {config.LINTER_VERSION}) is not on PATH; Part B's tests need it")
        return 2
    with tempfile.TemporaryDirectory(prefix="e4-selftest-") as scratch:
        env = {k: v for k, v in os.environ.items() if not k.startswith("E4_") and k not in (config.KEY_ENV, "ANTHROPIC_API_KEY")}
        env.update(
            PYTHONPATH=str(config.REPO),
            E4_BASE_URL="http://127.0.0.1:9/api/v1",  # nothing listens here; each test starts its own stand-in
            E4_LEDGER_DIR=os.path.join(scratch, "ledger"),
        )
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "e4/tests", "-q", "-p", "no:cacheprovider", "--basetemp", os.path.join(scratch, "pytest")],
            cwd=config.REPO, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
        )  # fmt: skip
    lines = [ln for ln in (done.stdout + "\n" + done.stderr).splitlines() if ln.strip()]
    summary = next((ln for ln in reversed(lines) if re.search(r"\d+ (passed|failed|error)", ln)), "")
    passed, failed = _count(summary, "passed"), _count(summary, "failed") + _count(summary, "error")
    skipped = _count(summary, "skipped") + _count(summary, "deselected") + _count(summary, "xfailed") + _count(summary, "xpassed")
    if done.returncode == 0 and failed == 0 and skipped == 0 and passed == EXPECTED_PASSED:
        out(f"SELFTEST-GREEN {passed} passed")
        return 0
    for line in lines[-25:]:
        out(f"  {line}")
    out(f"SELFTEST-STOP {passed} passed, {failed} failed, {skipped} skipped, of {EXPECTED_PASSED} expected")
    return 1
