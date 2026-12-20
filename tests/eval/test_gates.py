from datetime import timedelta
from decimal import Decimal

from app.extract.draft import InvoiceDraft
from eval.gates import AMOUNTS, GATES, RETENTION_DATE, TAX_RATE, failed_gates
from eval.generators.structured import generate
from eval.score import wrong_fields

GOLD = next(generate(1)).invoice


def gates_of(predicted: InvoiceDraft | None) -> tuple[str, ...]:
    wrong, _ = wrong_fields(GOLD, predicted)
    return failed_gates(GOLD, predicted, wrong)


def read(**update) -> InvoiceDraft:
    return InvoiceDraft.model_validate(GOLD.model_dump()).model_copy(update=update)


def test_a_perfect_reading_fails_no_gate():
    assert gates_of(read()) == ()


def test_no_prediction_fails_every_gate():
    assert gates_of(None) == GATES


def test_a_wrong_field_outside_the_gates_fails_none():
    assert gates_of(read(number="other")) == ()


def test_a_wrong_line_vat_rate_fails_the_tax_rate_gate():
    line = GOLD.lines[0].model_copy(update={"vat_rate": Decimal("7")})
    assert TAX_RATE in gates_of(read(lines=(line, *GOLD.lines[1:])))


def test_a_wrong_vat_group_rate_fails_the_tax_rate_gate():
    group = GOLD.vat_breakdown[0].model_copy(update={"rate": Decimal("7")})
    assert TAX_RATE in gates_of(read(vat_breakdown=(group, *GOLD.vat_breakdown[1:])))


def test_a_wrong_total_fails_the_amounts_gate():
    assert gates_of(read(amount_due=GOLD.amount_due + 1)) == (AMOUNTS,)


def test_a_wrong_line_net_that_breaks_the_sum_fails_the_amounts_gate():
    line = GOLD.lines[0].model_copy(update={"net": GOLD.lines[0].net + 10})
    assert gates_of(read(lines=(line, *GOLD.lines[1:]))) == (AMOUNTS,)


def test_a_wrong_day_in_the_same_year_passes_the_retention_gate():
    same_year = GOLD.issue_date.replace(day=1 if GOLD.issue_date.day != 1 else 2)
    assert RETENTION_DATE not in gates_of(read(issue_date=same_year))


def test_a_wrong_year_fails_the_retention_gate():
    assert gates_of(read(issue_date=GOLD.issue_date - timedelta(days=366))) == (RETENTION_DATE,)


def test_a_missing_issue_date_fails_the_retention_gate():
    assert gates_of(read(issue_date=None)) == (RETENTION_DATE,)
