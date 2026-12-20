"""The disclosure check reads what was stored, not the engine's list: each
test removes one decision from a list that was complete and expects it named."""

import pytest

from app.db import DecisionRow, DocumentRow, DraftRow, FindingRow, MatchRow
from eval.disclosure import undisclosed


def said(code: str, **params) -> dict:
    return {"code": code, "params": params, "text": code}


COMPLETE = [
    {"kind": "route", "message": "", "text": said("made.booked", version="v1"), "fields": []},
    {"kind": "supplier", "message": "", "text": said("made.supplier", supplier="S1"), "fields": []},
    {"kind": "order", "message": "", "text": said("made.order_quoted", order="PO-1"), "fields": []},
    {
        "kind": "delivery",
        "message": "",
        "text": said("made.delivery", delivery="LS-1"),
        "fields": [],
    },
    {
        "kind": "payment",
        "message": "",
        "text": said("made.payment", transaction="TX-1", paid_amount="119.00"),
        "fields": [],
    },
    {
        "kind": "computed",
        "message": "",
        "text": said("made.computed", fields=["vat_total"]),
        "fields": ["vat_total"],
    },
    {"kind": "noted", "message": "", "text": said("made.noted", details=[]), "fields": []},
]


def document(disclosed: list[dict]) -> DocumentRow:
    return DocumentRow(
        decision=DecisionRow(route="auto", reasons=[], version="v1", disclosed=disclosed),
        match=MatchRow(
            supplier_id="S1",
            po_number="PO-1",
            po_basis="exact_reference",
            delivery_id="LS-1",
            payments=[{"bank_transaction_id": "TX-1", "amount": "119.00"}],
            payment_basis="exact_reference",
            explanation=[],
        ),
        draft=DraftRow(original={}, data={"derived_fields": ["vat_total"]}),
        findings=[
            FindingRow(position=0, type="po_not_quoted", severity="info", message="", detail={})
        ],
    )


def test_a_complete_list_leaves_nothing_out():
    assert undisclosed(document(COMPLETE)) == []


@pytest.mark.parametrize(
    ("kind", "named"),
    [
        ("route", "route"),
        ("supplier", "supplier S1"),
        ("order", "order PO-1"),
        ("delivery", "delivery LS-1"),
        ("payment", "payment TX-1"),
        ("computed", "computed vat_total"),
        ("noted", "noted findings"),
    ],
)
def test_each_decision_left_off_the_list_is_named(kind, named):
    assert undisclosed(document([i for i in COMPLETE if i["kind"] != kind])) == [named]


def test_a_decision_made_before_disclosures_were_kept_is_all_undisclosed():
    assert "route" in undisclosed(document(None))


def test_an_ambiguous_order_is_no_choice_to_disclose():
    row = document([i for i in COMPLETE if i["kind"] != "order"])
    row.match.po_basis = "ambiguous"
    assert undisclosed(row) == []
