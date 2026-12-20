"""Hard gates: errors that make the whole invoice wrong, however many of its
other fields were read right.

Field accuracy gives partial credit: an invoice with one wrong field out of
forty still scores 97.5 %. For some fields that is the wrong picture: booked,
the invoice is wrong. Like the hard veto criteria of MiniMax's Finance Last
Exam, a failed gate scores the document 0 (`eval/score.py`, gated score) and
marks it critical where it was booked without a person (`eval/sweep.py`).

- `tax_rate`: a VAT rate differs from gold, in a line (BT-152) or in a VAT
  group (BT-119). Booked, it lands on the wrong tax account.
- `amounts`: a total (BT-106, BT-109, BT-110, BT-112, BT-115) or a VAT
  group's amount differs from gold, or a sum that holds on the gold invoice
  (app/checks/arithmetic.py) does not hold on what was read. The books would
  not reconcile with the payment.
- `retention_date`: the year the invoice is dated in differs from gold. The
  retention end is counted from it (app/retention.py), so the invoice could
  be deleted too early.

A missing prediction fails every gate.
"""

import re
from collections.abc import Iterable

from app.checks.arithmetic import evaluate
from app.extract.draft import InvoiceDraft
from app.models import Invoice

TAX_RATE = "tax_rate"
AMOUNTS = "amounts"
RETENTION_DATE = "retention_date"
GATES = (TAX_RATE, AMOUNTS, RETENTION_DATE)

_TAX_RATE_PATH = re.compile(r"^(lines\.\d+\.vat_rate|vat_breakdown\.\d+\.rate)$")
_AMOUNT_PATH = re.compile(
    r"^(line_net_total|net_total|vat_total|gross_total|amount_due"
    r"|vat_breakdown\.\d+\.(taxable_amount|tax_amount))$"
)


def _sums_that_break(gold: Invoice, predicted: InvoiceDraft) -> bool:
    """A sum that holds on the gold invoice fails on what was read. Only
    sums gold satisfies count: a document that does not add up as issued
    is not the reader's fault."""
    holds_on_gold = {
        (result.rule, result.fields)
        for result in evaluate(InvoiceDraft.model_validate(gold.model_dump()))
        if result.holds
    }
    return any(
        not result.holds
        for result in evaluate(predicted)
        if (result.rule, result.fields) in holds_on_gold
    )


def failed_gates(
    gold: Invoice, predicted: InvoiceDraft | None, wrong: Iterable[str]
) -> tuple[str, ...]:
    """The hard gates the prediction fails, in the order of GATES. `wrong`
    are the paths eval.score.wrong_fields found different."""
    if predicted is None:
        return GATES
    wrong = list(wrong)
    failed = []
    if any(_TAX_RATE_PATH.match(path) for path in wrong):
        failed.append(TAX_RATE)
    if any(_AMOUNT_PATH.match(path) for path in wrong) or _sums_that_break(gold, predicted):
        failed.append(AMOUNTS)
    if predicted.issue_date is None or predicted.issue_date.year != gold.issue_date.year:
        failed.append(RETENTION_DATE)
    return tuple(failed)
