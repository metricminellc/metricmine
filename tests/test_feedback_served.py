"""Local-lane tests for prepare_feedback on the built star (D-31 as amended
by Amendment AE).

Marked `local`: needs the working warehouse `make demo` builds and, for
the cross-file case, the demo artifact it exports. The three requests are
the ones the E1T experiment measured on the v1.3.0 release asset, one per
category and each a different kind; their counts are what that experiment
recorded (90, 379, and 3,312 rows), so a change in the demo's content
that moves one of them is seen here. The cross-file case is the
producer's own path: a message prepared on the served file is re-measured
on a different file with equal gold content, and it reproduces at the
same contract versions.
"""

from pathlib import Path

import pytest

from metricmine.feedback import OUTCOME_SAME, extract_block, parse_block, prepare, render, verify
from metricmine.query import GoldWarehouse

_REPO = Path(__file__).resolve().parents[1]
_WAREHOUSE = _REPO / "warehouse" / "metricmine.duckdb"
_DEMO = _REPO / "demo" / "demo.duckdb"

pytestmark = pytest.mark.local

# (field, kind, the rows in question, the count the experiment recorded)
SERVED_REQUESTS = (
    (
        "invoice_lines.quantity",
        "rule_wanted",
        "select * from gold.mart_invoice_lines_typed where not is_cancellation and quantity < 0",
        90,
    ),
    (
        "flights.arr_delay_minutes",
        "meaning_unclear",
        "select * from gold.mart_flights_typed where not is_cancelled and arr_delay_minutes is null and arr_hhmm is not null",
        379,
    ),
    (
        "airport_weather.wind_gust_mph",
        "i_depend_on_this",
        "select * from gold.mart_airport_weather_typed where wind_gust_mph is not null",
        3312,
    ),
)


def _prepared(path: Path, field: str, kind: str, query: str):
    with GoldWarehouse(path=path, scope="gold") as wh:
        return prepare(wh, field, kind, "A note for the people who own this data.", query, "0.0.0-test")


@pytest.fixture(scope="module")
def warehouse() -> Path:
    if not _WAREHOUSE.is_file():
        pytest.skip(f"warehouse not built at {_WAREHOUSE}; run `make demo` first")
    return _WAREHOUSE


@pytest.mark.parametrize("field,kind,query,count", SERVED_REQUESTS, ids=[r[0] for r in SERVED_REQUESTS])
def test_the_three_served_requests_count_what_the_experiment_recorded(warehouse, field, kind, query, count):
    p = _prepared(warehouse, field, kind, query)
    assert (p.field, p.kind, p.rows_matching) == (field, kind, count)
    category = field.partition(".")[0]
    # The governing contracts are stamped from the registry, mapping first.
    assert list(p.contracts)[0] == f"gold_{category}_mapping"
    assert all(version.count(".") == 2 for version in p.contracts.values())
    parsed = parse_block(extract_block(render(p)))
    assert parsed.ok and parsed.message.rows_matching == count and parsed.message.contracts == p.contracts


@pytest.mark.parametrize("field,kind,query,count", SERVED_REQUESTS, ids=[r[0] for r in SERVED_REQUESTS])
def test_a_message_prepared_on_the_served_file_reproduces_on_the_build(warehouse, field, kind, query, count):
    """Across files: the exported artifact is the served file, the working
    warehouse is the producer's build, and the two are different files
    with equal gold content (D-33)."""
    if not _DEMO.is_file():
        pytest.skip(f"demo artifact not present at {_DEMO}; run `make demo` or `make demo-fetch` first")
    assert _DEMO.resolve() != warehouse.resolve()
    message = render(_prepared(_DEMO, field, kind, query))
    report = verify(warehouse, message, field, kind, count)
    assert report["outcome"] == OUTCOME_SAME and report["verifies"] is True
    assert report["rows_matching_stated"] == report["rows_matching_recounted"] == count
    assert report["contracts_moved"] == {} and report["contracts_unknown"] == []
    assert report["count_equals_key"] is True and report["query_refused"] is None
