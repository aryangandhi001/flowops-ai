"""Spreadsheet (CSV) text -> rows for the import tools (Phase 11).

People export customer lists and catalogs from Excel, Google Sheets, Tally or Zoho. This accepts
what those produce: a UTF-8 byte-order mark, comma, semicolon or tab separators, column names in
any case with spaces, a few common alternative names ("Price" for ``unit_price``), and blank lines.
It refuses, with a message a person can act on, unknown or missing columns, rows with more cells
than columns, and files with more rows than an import allows.
"""

import csv
import io

from app.core.errors import ValidationFailedError

Rows = list[dict[str, str | None]]

PRODUCT_COLUMNS = {"sku", "name", "unit_price", "is_physical"}
PRODUCT_REQUIRED = {"sku", "name", "unit_price"}
COMPANY_COLUMNS = {"company_name", "domain", "industry", "contact_name", "contact_email",
                   "contact_phone", "contact_title", "customer", "payment_terms_days"}
COMPANY_REQUIRED = {"company_name"}
OPENING_COLUMNS = {"external_number", "customer", "issue_date", "due_date", "total",
                   "amount_paid"}
OPENING_REQUIRED = {"external_number", "customer", "issue_date", "total"}

ALIASES = {
    "price": "unit_price", "unit price": "unit_price", "rate": "unit_price", "mrp": "unit_price",
    "product": "name", "product name": "name", "item": "name", "item name": "name",
    "code": "sku", "item code": "sku", "product code": "sku", "physical": "is_physical",
    "company": "company_name", "customer name": "company_name", "account": "company_name",
    "website": "domain", "email": "contact_email", "contact": "contact_name",
    "name of contact": "contact_name", "phone": "contact_phone", "mobile": "contact_phone",
    "title": "contact_title", "designation": "contact_title", "is customer": "customer",
    "payment terms": "payment_terms_days", "terms": "payment_terms_days",
    "credit days": "payment_terms_days",
    # opening balances, as Tally / Zoho export outstanding invoices
    "invoice number": "external_number", "invoice no": "external_number",
    "bill no": "external_number", "voucher no": "external_number", "ref no": "external_number",
    "party": "customer", "party name": "customer", "customer": "customer",
    "invoice date": "issue_date", "date": "issue_date", "bill date": "issue_date",
    "due on": "due_date", "invoice amount": "total", "amount": "total", "bill amount": "total",
    "received": "amount_paid", "paid": "amount_paid", "amount received": "amount_paid",
}


def _column(name: str) -> str:
    plain = " ".join(name.strip().lower().replace("_", " ").replace("-", " ").split())
    return ALIASES.get(plain, plain.replace(" ", "_"))


def parse(text: str, *, allowed: set[str], required: set[str], max_rows: int) -> Rows:
    text = text.lstrip("﻿")
    first_line = text.split("\n", 1)[0]
    delimiter = max((",", ";", "\t"), key=first_line.count)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header = [_column(h) for h in next(reader, [])]
    if not any(header):
        raise ValidationFailedError("the file is empty: the first row must name the columns")
    unknown = [h for h in header if h and h not in allowed]
    if unknown:
        raise ValidationFailedError(
            f"unknown column(s): {', '.join(unknown)}; expected {', '.join(sorted(allowed))}")
    missing = required - set(header)
    if missing:
        raise ValidationFailedError(f"missing column(s): {', '.join(sorted(missing))}")
    if len(set(header)) != len(header):
        raise ValidationFailedError("a column name appears twice")
    rows: Rows = []
    for line_no, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) > len(header):
            raise ValidationFailedError(
                f"line {line_no} has {len(cells)} cells but there are {len(header)} columns "
                "(a value with a comma must be in quotes)")
        rows.append({h: (cells[i].strip() or None) if i < len(cells) else None
                     for i, h in enumerate(header) if h})
        if len(rows) > max_rows:
            raise ValidationFailedError(f"at most {max_rows} rows per import; split the file")
    if not rows:
        raise ValidationFailedError("the file has a header but no rows")
    return rows
