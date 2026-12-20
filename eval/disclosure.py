"""Is every decision made without a person disclosed to the reviewer?

The decision engine lists what it decided (app/decide/engine.py, Disclosure)
and the review page shows that list. This check does not trust the list: it
reads what was stored for the document — the route, the match with the ERP,
a credit note's link, the values computed rather than read, the findings
that did not stop the booking — and names each decision the list leaves out.

OpenAI's oversight study (2026-12-18) found agents disclosed just under half
their decisions; here the count must be 0, and eval/exceptions.py gates on it.
"""

from typing import Any

from app.db import DocumentRow
from app.matching import Basis

# A match on these grounds is a choice; AMBIGUOUS and NONE choose nothing.
_CHOSEN = frozenset(
    {Basis.EXACT_REFERENCE.value, Basis.SIMILAR_REFERENCE.value, Basis.CONTENT.value}
)


def _values(value: Any) -> set[str]:
    """Every parameter value of a stored text, nested texts included."""
    if isinstance(value, dict):
        found = set()
        for child in (value.get("params") or {}).values():
            found |= _values(child)
        return found
    if isinstance(value, list):
        return set().union(*map(_values, value)) if value else set()
    return set() if value is None else {str(value)}


def undisclosed(document: DocumentRow) -> list[str]:
    """The decisions stored for the document that its disclosures leave out."""
    if document.decision is None:
        return ["route"]
    made = document.decision.disclosed or []
    kinds = [item["kind"] for item in made]
    named = set().union(*(_values(item.get("text")) for item in made)) if made else set()
    fields = {path for item in made for path in item.get("fields", [])}
    missing = []
    if kinds.count("route") != 1:
        missing.append("route")
    match = document.match
    if match is not None:
        if match.supplier_id is not None and match.supplier_id not in named:
            missing.append(f"supplier {match.supplier_id}")
        chosen = match.po_number is not None and match.po_basis in _CHOSEN
        if chosen and match.po_number not in named:
            missing.append(f"order {match.po_number}")
        if match.delivery_id is not None and match.delivery_id not in named:
            missing.append(f"delivery {match.delivery_id}")
        for payment in match.payments:
            if payment["bank_transaction_id"] not in named:
                missing.append(f"payment {payment['bank_transaction_id']}")
    link = document.credit_link
    if link is not None and link.invoice_document_id is not None and "credit_link" not in kinds:
        missing.append("credit link")
    derived = [] if document.draft is None else document.draft.data.get("derived_fields") or []
    missing += [f"computed {path}" for path in derived if path not in fields]
    noted = any(finding.severity != "review" for finding in document.findings)
    if noted and "noted" not in kinds:
        missing.append("noted findings")
    return missing
