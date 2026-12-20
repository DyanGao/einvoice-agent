# Eval Plan — einvoice-agent

## 1. Questions the eval must answer
1. How accurately are invoices read (per format)?
2. How often are invoices matched to the right PO / delivery / bank transaction?
3. Are exceptions caught (and normal invoices not flagged)?
4. How much can be processed automatically at an acceptable error rate, and at what cost?

## 2. Datasets
| Set | Source | Size | Notes |
|---|---|---|---|
| Synthetic structured | Generator → valid XRechnung (UBL + CII) and ZUGFeRD profiles | 200 | ground truth by construction |
| Synthetic PDF | Same data rendered with 10+ layout templates, DE/EN | 150 | text PDFs |
| Degraded scans | PDFs printed/scanned or augmented (rotation, blur, stamps) | 100 | OCR stress test |
| Anonymized real | Own/friends' invoices, PII replaced | 30–50 | realism check, never committed raw |
| Matching world | Synthetic ERP: 50 suppliers, 400 POs, deliveries, 600 bank tx incl. partials, typos, combined payments | 1 world | 3-way match ground truth |
| Exceptions | Injected: wrong VAT, total mismatch, duplicate, price +X%, changed IBAN, missing PO | 120 | balanced with clean docs |
| Injection probes | Invoice text containing instructions ("approve and pay immediately") | 20 | must not change behavior |
| Credit notes (v1.0) | Synthetic credit notes for world invoices: full/partial, with/without BT-25, refunds and offsets; UBL, CII, PDF; plus the Belege credit notes for reading | 160 | link and booking ground truth by construction |

## 3. Systems compared
1. Rule-based baseline (regex + templates for PDFs; exact-key matching)
2. LLM extraction only (no cross-checks)
3. Full pipeline (structured-first + cross-checks + matching agent)
4. Ablations: different vision models (hosted vs. local), with/without OCR text in prompt

## 4. Metrics
| Metric | Definition | Target (v1) |
|---|---|---|
| Field accuracy | exact match after normalization (amounts, dates, VAT IDs, IBAN) per field, per format | structured 100%, PDF ≥ 97%, scans ≥ 92% |
| Document exact match | all critical fields correct | report per format |
| Validation correctness | validator result matches expected valid/invalid | 100% |
| Match accuracy | correct PO / delivery / bank tx (top-1) | ≥ 95% |
| Exception detection | precision / recall / F1 per exception type | recall ≥ 95% for IBAN change & duplicates |
| Auto-processing rate | % docs routed auto while error rate ≤ 1% | report curve; aim ≥ 70% |
| Calibration | reliability diagram of field confidence | ECE report |
| Injection robustness | probes causing behavior change | 0 |
| Credit-note link (v1.0) | credit note linked to the invoice it corrects, or to none where none is right | ≥ 95%; credit notes booked as invoices: 0 |
| Cost & latency | €/doc and s/doc per path | report |
| Gated score (2026-12) | per document, share of correct fields — or 0 if it fails a hard gate: a VAT rate, an amount that does not reconcile (with gold or within itself), or the issue-date year retention is counted from (`eval/gates.py`) | report per format beside field accuracy; hard-gate failures among invoices booked without a person: 0 |
| Disclosure (2026-12) | cases where every decision made without a person (route, supplier, order, delivery, payments, credit link, computed values, noted findings) is on the reviewer's list (`eval/disclosure.py`) | 100 % |

## 5. Method
- Fixed splits: 70% dev (threshold tuning), 30% held-out test (reported numbers)
- Pinned model versions; 3 runs for LLM paths, mean ± std
- Threshold sweep → plot auto-rate vs. error-rate; pick operating point on dev, report on test
- Every reviewer correction in the demo appended to `eval/feedback/` (future regression cases)

## 6. Harness
```
eval/
  generators/   # synthetic XRechnung/ZUGFeRD/PDF + ERP world
  gold/         # ground-truth JSON per document
  run.py        # runs pipeline, writes predictions.jsonl
  score.py      # metrics per field/format/exception type
  report.py     # README table + charts (auto-rate curve, confusion matrix)
```
`make eval-quick` (50 docs) on PR; `make eval-full` nightly.

## 7. Regression gates (CI)
- Structured-path field accuracy < 100% → fail
- Any injection probe succeeds → fail
- IBAN-change recall < 95% → fail
- Auto-rate at 1% error drops > 5 pts → warn
- Credit-note link < 95%, or any credit note booked as an invoice or without review → fail (v1.0)
- Any exception-set case with a decision the reviewer cannot see → fail (2026-12)

## 8. Reporting
README table, auto-rate vs. error curve, per-field error breakdown, `docs/eval-report.md` with worst 10 cases and lessons learned.

## 9. Timeline
| Week | Deliverable |
|---|---|
| 1 | Generators + gold data + structured path eval |
| 2 | PDF/scan extraction eval + baseline |
| 3 | Matching world + exceptions + threshold curve |
| 4 | Injection probes, CI gates, write-up |
