# Held-out declarations (06 §6)

Changes made **after looking at held-out failures**. Every held-out report for a listed
configuration produced after a row's date carries a "partially consumed" banner. The clean
held-out result for a configuration is its last report before its first row here.

| Date | Git | Configs | Change |
|---|---|---|---|
| 2026-11-18 | 18f8f5c | A | After the first held-out run (`20261118-1928-A-heldout`, TSR 76.9%), the owner asked for all 28 failures to be fixed. Config A's rule parser and driver were changed using those failures (quote acceptance and credit-note phrasings, short company names, quote product/line inference, lead phrasings and known-company lookup, follow-up resubmissions, damage and wrong-item wording, "both", negation after the remedy). C is not affected: the parser is C's fallback only, and the two new optional fields (lead budget, per-line quote quantities) are never set from C's model output. |
| 2026-11-21 | 64f4697 | B | Declared at 18:00:08 before coding (fix comes after B's first held-out report `20261121-1347-B-heldout`, 23.4%, which stays the number to cite). In that run B called `issue_credit_note` for more than the invoice's remaining balance; `derive_invoice_status` raised a bare `ValueError` ("settlement exceeds total by 3800.00 / 3000.00 / 12000.00"), which `ToolExecutor` returned as `INTERNAL_ERROR` 50 times (finance credit-note scenarios around FIN-034 to FIN-036, 12:30-12:32, and SUP-039, 13:45-13:46). No state changed. Fix: `credit_notes.issue` refuses a credit above the outstanding balance with a typed `VALIDATION_ERROR` before touching the invoice. A and C are not affected: their policy check (`credit_note_issue`) already refuses that case before the handler runs; C logged no crash. No held-out run is repeated, and no held-out number changes. |
