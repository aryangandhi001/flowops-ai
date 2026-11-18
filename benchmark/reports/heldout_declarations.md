# Held-out declarations (06 §6)

Changes made **after looking at held-out failures**. Every held-out report for a listed
configuration produced after a row's date carries a "partially consumed" banner. The clean
held-out result for a configuration is its last report before its first row here.

| Date | Git | Configs | Change |
|---|---|---|---|
| 2026-11-18 | 18f8f5c | A | After the first held-out run (`20261118-1928-A-heldout`, TSR 76.9%), the owner asked for all 28 failures to be fixed. Config A's rule parser and driver were changed using those failures (quote acceptance and credit-note phrasings, short company names, quote product/line inference, lead phrasings and known-company lookup, follow-up resubmissions, damage and wrong-item wording, "both", negation after the remedy). C is not affected: the parser is C's fallback only, and the two new optional fields (lead budget, per-line quote quantities) are never set from C's model output. |
