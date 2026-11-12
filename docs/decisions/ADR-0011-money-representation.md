# ADR-0011 — Money as NUMERIC/Decimal, single currency, immutable financial records

- **Status:** Accepted · **Date:** 2026-11-12

## Decision
`NUMERIC(14,2)` columns, Python `Decimal` with explicit `ROUND_HALF_UP` at defined points (line
totals, tax, discounts), INR only (`CHECK (currency = 'INR')`), amounts serialized as strings in
JSON. Financial rows are never updated in place for amounts and never deleted; corrections are
new rows (credit notes, refunds, void status). Key balance invariants are CHECK constraints on
`invoices` and `payments`.

## Consequences
- ➕ No float rounding errors; the database rejects over-allocation and over-refunding even if
  application code is wrong.
- ➖ No multi-currency, FX or tax-jurisdiction logic. GST is a single simulated rate. This is a
  documented limitation, not a future feature presented as done.

## Revisit when
Multi-currency is required: add a currency per row, minor-unit integers or per-currency
precision, and FX rate snapshots.
