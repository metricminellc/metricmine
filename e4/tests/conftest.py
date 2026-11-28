"""Fixtures for E4's tests: a stand-in server and a ledger of its own."""

from __future__ import annotations

import json

import pytest

from e4 import config
from e4.stub.server import Stub
from e4.tests import support


@pytest.fixture
def stand_in(monkeypatch, tmp_path):
    """A factory: stand_in(scenario) starts a stub and points this process at it."""
    started: list[Stub] = []

    def make(scenario: dict | None = None, plan: dict | None = None, scale: str = "0.001") -> Stub:
        stub = Stub(scenario or {})
        url = stub.start()
        started.append(stub)
        monkeypatch.setenv("E4_BASE_URL", url)
        monkeypatch.setenv("E4_LEDGER_DIR", str(tmp_path / "ledger"))
        monkeypatch.setenv("E4_TIME_SCALE", scale)
        monkeypatch.setenv(config.KEY_ENV, "stand-in-key-for-tests")
        if plan is not None:
            monkeypatch.setenv("E4_TEST_PLAN", json.dumps(plan))
        stub.url = url
        stub.ledger = tmp_path / "ledger"
        return stub

    yield make
    for stub in started:
        stub.stop()


@pytest.fixture(scope="session")
def recorded_proposals():
    return support.proposals()


needs_served_file = pytest.mark.skipif(not support.served_file_present(), reason="the pinned served file is not present (uv run mm demo-fetch)")
