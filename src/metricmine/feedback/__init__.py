"""Consumer feedback a person starts (D-31 as amended by Amendment AE, in
the form the E1T experiment ran).

Two commands over one body of code, the same code the server's
prepare_feedback tool delegates to:

    python -m metricmine.feedback prepare --field <category>.<column> --kind <kind> --claim "..." --query "select ..."
    python -m metricmine.feedback verify --build <warehouse.duckdb> --message <file>

prepare renders the five-part message from the served file and writes
nothing; verify re-measures a message on the producer's build. Nothing
here calls a model or the network, and nothing here is an agent: a
message is data, read by a person and re-measured by a command, and no
tool takes one. Every statement runs on the query module's own hardened
session (`GoldWarehouse.session`); this package opens no connection of
its own. Spec: docs/spec/serving.md §2.4.
"""

from .layout import FENCE_CLOSE, FENCE_OPEN, KINDS, LABELS, MEANING_KINDS, extract_block, parse_block
from .prepare import CLAIM_CAP, COUNT_CAP, FeedbackRefused, Prepared, prepare, render
from .verify import OUTCOME_MOVED, OUTCOME_NO, OUTCOME_PARSE, OUTCOME_SAME, verify

__all__ = [
    "CLAIM_CAP",
    "COUNT_CAP",
    "FENCE_CLOSE",
    "FENCE_OPEN",
    "KINDS",
    "LABELS",
    "MEANING_KINDS",
    "OUTCOME_MOVED",
    "OUTCOME_NO",
    "OUTCOME_PARSE",
    "OUTCOME_SAME",
    "FeedbackRefused",
    "Prepared",
    "extract_block",
    "parse_block",
    "prepare",
    "render",
    "verify",
]
