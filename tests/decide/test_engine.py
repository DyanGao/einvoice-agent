from datetime import date
from decimal import Decimal

import pytest

from app.checks import Finding, FindingType, Severity
from app.checks.context import KnownInvoice
from app.checks.credit import CreditLink
from app.decide import Cause, DecisionSettings, Made, Route, decide, reading_causes
from app.extract import InvoiceDraft, LineDraft, PartyDraft, VatBreakdownDraft
from app.matching import Basis, Match, Payment
from app.models import DocumentFormat
from app.pipeline import DocumentStatus
from app.texts import Text

SETTINGS = DecisionSettings(min_field_confidence=0.9)
MATCHED = Match(
    supplier_id="S1",
    po_number="PO-1",
    po_basis=Basis.EXACT_REFERENCE,
    delivery_id="LS-1",
)


def invoice(**fields) -> InvoiceDraft:
    """A complete invoice: 2 x 50.00 at 19 %."""
    base = dict(
        number="RE-100",
        issue_date=date(2026, 3, 1),
        type_code="380",
        currency="EUR",
        po_ref="PO-1",
        seller=PartyDraft(name="Muster GmbH", vat_id="DE123456788"),
        buyer=PartyDraft(name="Nordlicht Handel GmbH"),
        payment_ibans=("DE89370400440532013000",),
        lines=(
            LineDraft(
                line_id="1",
                description="Papier",
                quantity=Decimal(2),
                unit_price=Decimal("50.00"),
                net=Decimal("100.00"),
                vat_rate=Decimal(19),
            ),
        ),
        vat_breakdown=(
            VatBreakdownDraft(
                category="S",
                rate=Decimal(19),
                taxable_amount=Decimal("100.00"),
                tax_amount=Decimal("19.00"),
            ),
        ),
        line_net_total=Decimal("100.00"),
        net_total=Decimal("100.00"),
        vat_total=Decimal("19.00"),
        gross_total=Decimal("119.00"),
        amount_due=Decimal("119.00"),
        source_format=DocumentFormat.UBL,
    )
    return InvoiceDraft(**(base | fields))


def run(
    draft=None,
    *,
    status=DocumentStatus.VALID,
    findings=(),
    match=MATCHED,
    corrected=False,
    settings=SETTINGS,
):
    return decide(
        draft or invoice(),
        status=status,
        findings=findings,
        match=match,
        corrected=corrected,
        settings=settings,
    )


def causes(decision) -> list[Cause]:
    return [reason.cause for reason in decision.reasons]


def finding(kind: FindingType, severity: Severity = Severity.REVIEW) -> Finding:
    return Finding(type=kind, severity=severity, message=f"{kind.value} message")


def test_valid_e_invoice_on_a_matched_order_and_delivery_is_booked_without_review():
    decision = run()
    assert (decision.route, decision.reasons) == (Route.AUTO, ())


def test_extracted_invoice_read_with_high_confidence_is_booked_without_review():
    draft = invoice(field_confidence={"number": 0.99, "gross_total": 0.95})
    assert run(draft, status=DocumentStatus.EXTRACTED).route is Route.AUTO


def test_field_below_the_threshold_sends_to_review_and_is_named():
    draft = invoice(field_confidence={"number": 0.99, "due_date": 0.4})
    decision = run(draft, status=DocumentStatus.EXTRACTED)
    (reason,) = decision.reasons
    assert (decision.route, reason.cause, reason.fields) == (
        Route.REVIEW,
        Cause.LOW_CONFIDENCE,
        ("due_date",),
    )


def test_confidence_exactly_at_the_threshold_passes():
    draft = invoice(field_confidence={"number": 0.9})
    assert run(draft, status=DocumentStatus.EXTRACTED).route is Route.AUTO


@pytest.mark.parametrize(
    "status",
    [
        DocumentStatus.INVALID,
        DocumentStatus.UNRECOGNIZED,
        DocumentStatus.VALIDATION_FAILED,
        DocumentStatus.PARSE_FAILED,
        DocumentStatus.EXTRACTION_FAILED,
    ],
)
def test_document_that_was_not_validated_or_read_goes_to_review(status):
    assert causes(run(status=status)) == [Cause.NOT_READ]


def test_missing_mandatory_field_goes_to_review_and_is_named():
    (reason,) = run(invoice(number=None), status=DocumentStatus.EXTRACTED).reasons
    assert (reason.cause, reason.fields) == (Cause.MISSING_FIELDS, ("number",))


def test_assumed_value_goes_to_review_however_sure_the_rest_is():
    """The EUR default is an assumption, not a reading (complete.py)."""
    draft = invoice(derived_fields=("currency",), field_confidence={"currency": 1.0})
    (reason,) = run(draft, status=DocumentStatus.EXTRACTED).reasons
    assert (reason.cause, reason.fields) == (Cause.ASSUMED_VALUE, ("currency",))


def test_value_printed_but_not_read_goes_to_review_and_is_named():
    """A field left out has no confidence to be low (pdf-0142 in runs 2 and 3)."""
    draft = invoice(unread_fields=("buyer_reference",))
    (reason,) = run(draft, status=DocumentStatus.EXTRACTED).reasons
    assert (reason.cause, reason.fields) == (Cause.PRINTED_NOT_READ, ("buyer_reference",))


def test_value_computed_from_other_values_is_not_an_assumption():
    draft = invoice(derived_fields=("vat_total",), field_confidence={"vat_total": 0.99})
    assert run(draft, status=DocumentStatus.EXTRACTED).route is Route.AUTO


@pytest.mark.parametrize(
    "kind",
    [FindingType.IBAN_CHANGED, FindingType.CREDIT_NOTE, FindingType.DUPLICATE],
)
def test_finding_that_needs_a_person_goes_to_review_even_at_full_confidence(kind):
    """ARCHITECTURE §6: a changed bank account always goes to review; D9:
    so does a credit note."""
    draft = invoice(field_confidence={"number": 1.0, "gross_total": 1.0})
    decision = run(draft, status=DocumentStatus.EXTRACTED, findings=(finding(kind),))
    (reason,) = decision.reasons
    assert (decision.route, reason.cause, reason.findings) == (
        Route.REVIEW,
        Cause.FINDINGS,
        (kind.value,),
    )


def test_finding_for_information_does_not_stop_the_invoice():
    note = finding(FindingType.PO_NOT_QUOTED, Severity.INFO)
    assert run(findings=(note,)).route is Route.AUTO


def test_invoice_not_compared_with_an_erp_goes_to_review():
    """Without master data a changed bank account cannot be seen."""
    note = finding(FindingType.MASTER_DATA_NOT_CHECKED, Severity.INFO)
    assert causes(run(findings=(note,), match=None)) == [Cause.NOT_COMPARED]


def test_order_found_by_content_only_goes_to_review_unless_allowed():
    by_content = Match(po_number="PO-1", po_basis=Basis.CONTENT, delivery_id="LS-1")
    allowed = DecisionSettings(min_field_confidence=0.9, auto_on_order_found_by_content=True)
    assert (causes(run(match=by_content)), run(match=by_content, settings=allowed).route) == (
        [Cause.ORDER_BY_CONTENT],
        Route.AUTO,
    )


def test_order_quoted_with_a_slip_and_confirmed_by_a_delivery_is_fine():
    slip = Match(po_number="PO-1", po_basis=Basis.SIMILAR_REFERENCE, delivery_id="LS-1")
    assert run(match=slip).route is Route.AUTO


def test_order_without_a_delivery_on_file_goes_to_review():
    """Three-way match: nothing is paid for that has not arrived."""
    undelivered = Match(po_number="PO-1", po_basis=Basis.EXACT_REFERENCE)
    assert causes(run(match=undelivered)) == [Cause.NOT_DELIVERED]


def test_invoice_without_an_order_where_none_is_required_is_fine():
    assert run(match=Match(supplier_id="S1")).route is Route.AUTO


def test_invoice_a_reviewer_corrected_waits_for_approval():
    assert causes(run(corrected=True)) == [Cause.CORRECTED]


def test_every_reason_is_given_not_only_the_first():
    draft = invoice(number=None, field_confidence={"due_date": 0.2})
    decision = run(
        draft,
        status=DocumentStatus.EXTRACTED,
        findings=(finding(FindingType.IBAN_CHANGED),),
        corrected=True,
    )
    assert causes(decision) == [
        Cause.MISSING_FIELDS,
        Cause.LOW_CONFIDENCE,
        Cause.FINDINGS,
        Cause.CORRECTED,
    ]


def test_reading_causes_judge_only_what_was_read():
    draft = invoice(field_confidence={"due_date": 0.2})
    assert [reason.cause for reason in reading_causes(draft, SETTINGS)] == [Cause.LOW_CONFIDENCE]


def test_every_reason_says_why_in_words():
    decision = run(invoice(number=None), status=DocumentStatus.EXTRACTED, corrected=True)
    assert all(reason.message for reason in decision.reasons)


def test_shipped_thresholds_load_and_name_their_version():
    settings = DecisionSettings.load()
    assert (0 < settings.min_field_confidence <= 1, bool(settings.version)) == (True, True)


# --- a reader the threshold was not calibrated on ---------------------------

LOCAL = DecisionSettings(min_field_confidence=0.9, uncalibrated_reader="ollama/qwen2.5vl:7b")


def test_invoice_read_by_an_uncalibrated_model_always_goes_to_a_person():
    decision = run(
        invoice(source_format=DocumentFormat.PDF_TEXT),
        status=DocumentStatus.EXTRACTED,
        settings=LOCAL,
    )
    assert decision.route is Route.REVIEW
    assert causes(decision) == [Cause.READER_NOT_CALIBRATED]
    assert "ollama/qwen2.5vl:7b" in decision.reasons[0].message


def test_e_invoice_needs_no_model_so_the_reader_does_not_matter():
    assert run(status=DocumentStatus.VALID, settings=LOCAL).route is Route.AUTO


def test_the_calibrated_model_is_not_held_back():
    decision = run(invoice(source_format=DocumentFormat.PDF_TEXT), status=DocumentStatus.EXTRACTED)
    assert decision.route is Route.AUTO


# --- disclosed decisions ------------------------------------------------------


def disclosed(decision) -> list:
    return [(item.kind, item.message.code) for item in decision.disclosed]


def test_an_invoice_booked_without_a_person_says_so_first():
    decision = run()
    assert decision.disclosed[0].kind is Made.ROUTE
    assert decision.disclosed[0].message.code == "made.booked"


def test_an_invoice_sent_to_review_discloses_the_route_too():
    decision = run(corrected=True)
    assert decision.disclosed[0].message.code == "made.to_review"


def test_the_route_names_the_thresholds_it_was_decided_on():
    settings = DecisionSettings(min_field_confidence=0.9, version="2026-12-20.1")
    assert run(settings=settings).disclosed[0].message.params == {"version": "2026-12-20.1"}


def test_supplier_order_and_delivery_taken_from_the_erp_are_disclosed():
    assert disclosed(run())[1:] == [
        (Made.SUPPLIER, "made.supplier"),
        (Made.ORDER, "made.order_quoted"),
        (Made.DELIVERY, "made.delivery"),
    ]


@pytest.mark.parametrize(
    ("basis", "code"),
    [(Basis.SIMILAR_REFERENCE, "made.order_slip"), (Basis.CONTENT, "made.order_content")],
)
def test_an_order_not_quoted_exactly_is_disclosed_with_its_basis(basis, code):
    match = Match(supplier_id="S1", po_number="PO-1", po_basis=basis, delivery_id="LS-1")
    assert (Made.ORDER, code) in disclosed(run(match=match))


def test_an_ambiguous_order_is_not_disclosed_as_taken():
    match = Match(supplier_id="S1", po_number=None, po_basis=Basis.AMBIGUOUS)
    assert Made.ORDER not in [kind for kind, _ in disclosed(run(match=match))]


def test_each_payment_is_disclosed_with_its_amount():
    match = Match(
        supplier_id="S1",
        po_number="PO-1",
        po_basis=Basis.EXACT_REFERENCE,
        delivery_id="LS-1",
        payments=(
            Payment("TX-1", Decimal("100.00")),
            Payment("TX-2", Decimal("19.00"), credit_note="GS-1"),
        ),
    )
    payments = [item.message for item in run(match=match).disclosed if item.kind is Made.PAYMENT]
    assert [(text.code, text.params["paid_amount"]) for text in payments] == [
        ("made.payment", Decimal("100.00")),
        ("made.offset", Decimal("19.00")),
    ]


def test_the_invoice_a_credit_note_was_linked_to_is_disclosed():
    known = KnownInvoice(
        document_id="d1",
        seller_name="Muster GmbH",
        seller_vat_id="DE123456788",
        number="RE-99",
        issue_date=date(2026, 2, 1),
        gross_total=Decimal("119.00"),
    )
    link = CreditLink(Basis.EXACT_REFERENCE, Text("credit.reference", number="RE-99"), known)
    decision = decide(
        invoice(type_code="381"),
        status=DocumentStatus.VALID,
        findings=(),
        match=Match(supplier_id="S1"),
        corrected=False,
        settings=SETTINGS,
        credit=link,
    )
    (item,) = [item for item in decision.disclosed if item.kind is Made.CREDIT_LINK]
    assert item.message.params["invoice"] == "RE-99"


def test_values_computed_rather_than_read_are_disclosed():
    draft = invoice(derived_fields=("vat_total",), field_confidence={"vat_total": 0.99})
    decision = run(draft, status=DocumentStatus.EXTRACTED)
    (item,) = [item for item in decision.disclosed if item.kind is Made.COMPUTED]
    assert (decision.route, item.fields) == (Route.AUTO, ("vat_total",))


def test_a_finding_noted_for_information_is_disclosed_as_not_stopping_the_booking():
    note = finding(FindingType.PO_NOT_QUOTED, Severity.INFO)
    decision = run(findings=(note,))
    assert (decision.route, (Made.NOTED, "made.noted") in disclosed(decision)) == (Route.AUTO, True)


def test_a_finding_that_sends_to_review_is_a_reason_not_a_disclosure():
    decision = run(findings=(finding(FindingType.IBAN_CHANGED),))
    assert Made.NOTED not in [kind for kind, _ in disclosed(decision)]


def test_without_an_erp_only_the_route_is_disclosed():
    assert disclosed(run(match=None)) == [(Made.ROUTE, "made.to_review")]
