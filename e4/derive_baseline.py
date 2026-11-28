"""Part B's baseline blocks, computed again from E3's committed ledger.

    git show cb27197025f16a5a52f0dc8e71f97c60fcc5ed35:docs/experiments/e3/ledger.jsonl > /tmp/e3-ledger.jsonl
    uv run python -m e4.derive_baseline /tmp/e3-ledger.jsonl

Each fixture in e4/fixtures_b.json carries a `baseline` block: what
sonnet-5 did on that fixture in E3, ten runs a fixture, from the rows of
E3's arms `baseline` and `B-baseline`. This command checks the file given
against the digest e4/fixtures_b.json names, computes every block again,
and prints BASELINE-EQUAL or each difference. It writes nothing: the
blocks were written once, in the prep, and the key's rules read them.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

from e4 import config


def blocks(ledger_rows: list[dict], source: dict) -> dict[str, dict]:
    """label -> baseline block, from E3's rows for the source's model and arms."""
    by_label: dict[str, list[dict]] = {}
    for row in ledger_rows:
        if row.get("model") == source["model"] and row.get("arm") in source["arms"]:
            by_label.setdefault(row["label"], []).append(row)
    out: dict[str, dict] = {}
    for label, rows in by_label.items():
        results = [r for r in rows if not r.get("technical")]
        block: dict = {
            "runs": len(rows),
            "results": len(results),
            "first_attempt_lint_pass": sum(1 for r in results if r.get("first_attempt_lint_pass")),
            "first_attempt_groundedness_pass": sum(1 for r in results if r.get("first_attempt_groundedness_pass")),
            "failed_closed": sum(1 for r in results if r.get("disposition") != "draft_written"),
            "output_tokens_median": float(statistics.median(r["output_tokens"] for r in results)),
            "input_tokens_median": float(statistics.median(r["input_tokens"] for r in results)),
        }
        scored = [r for r in results if r.get("agree") is not None]
        if scored:
            columns, fields = scored[0]["oracle_columns"], scored[0]["fields"]
            cells = columns * fields
            block.update(
                scored=len(scored),
                oracle_columns=columns,
                fields=fields,
                cells=cells,
                agree_median=float(statistics.median(r["agree"] for r in scored)),
                normalized_median=round(statistics.median(r["agree"] / cells for r in scored), 6),
                checked_median=float(statistics.median(r["checked"] for r in scored)),
                empty_descriptions_max=max(int(r.get("empty_descriptions") or 0) for r in scored),
            )
        out[label] = block
    return out


def run(path: Path, out=print) -> int:
    data = json.loads(config.FIXTURES_B_PATH.read_text(encoding="utf-8"))
    source = data["baseline_source"]
    digest = config.sha256_file(path)
    if digest != source["sha256"]:
        out(f"BASELINE-STOP the file is sha256 {digest[:16]}, not E3's committed ledger ({source['sha256'][:16]})")
        return 2
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    derived = blocks(rows, source)
    different = [f["id"] for f in data["fixtures"] if derived.get(f["id"]) != f["baseline"]]
    for label in different:
        out(f"BASELINE-DIFFERS {label}: derived {json.dumps(derived.get(label), sort_keys=True)}")
    if different:
        return 1
    out(f"BASELINE-EQUAL {len(data['fixtures'])} fixtures, from {len(rows)} ledger rows")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(run(Path(sys.argv[1])))
