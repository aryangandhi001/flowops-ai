"""The product catalog: the only source of prices (Phase 11, gap P1).

A production install starts with an empty catalog (``seed --policies-only``). Before this module
the catalog could only be filled by the demo seed, so no quote, order or invoice was possible.

Rules:

* The SKU is the business key: unique, immutable once created (quote and order lines refer to the
  product row, and people refer to the SKU), format ``core.text.SKU_PATTERN``.
* A price change affects **new** quotes only: quote and order lines snapshot ``unit_price``.
* Products are deactivated, never deleted: old quotes, orders and leads keep pointing at them, and
  ``leads.product_by_sku`` refuses inactive products for new work.
* An import is all-or-nothing: :func:`plan_import` checks every row first (the preview), and the
  import tool creates the rows only if every one is valid.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import DuplicateRecordError, NotFoundError, ValidationFailedError
from app.core.money import money
from app.core.text import SKU_PATTERN
from app.models import Product

_SKU = re.compile(SKU_PATTERN)
MAX_IMPORT_ROWS = 2000


def get_by_sku(session: Session, sku: str, *, for_update: bool = False) -> Product:
    query = select(Product).where(Product.sku == sku)
    if for_update:
        query = query.with_for_update()
    product = session.scalar(query)
    if product is None:
        raise NotFoundError(f"no product with SKU {sku}")
    return product


def create(session: Session, *, sku: str, name: str, unit_price: Decimal,
           is_physical: bool) -> Product:
    existing = session.scalar(select(Product.id).where(Product.sku == sku))
    if existing is not None:
        raise DuplicateRecordError(f"a product with SKU {sku} already exists",
                                   extra={"product_id": existing})
    product = Product(sku=sku, name=name.strip(), unit_price=money(unit_price),
                      is_physical=is_physical, is_active=True)
    session.add(product)
    session.flush()
    return product


def update(session: Session, *, sku: str, changes: dict[str, Any]
           ) -> tuple[Product, dict[str, Any]]:
    """Apply ``changes`` (name, unit_price, is_physical, is_active); return the product and a
    ``{field: [before, after]}`` record of what actually changed."""
    product = get_by_sku(session, sku, for_update=True)
    changed: dict[str, Any] = {}
    for key, value in changes.items():
        if key == "unit_price":
            value = money(value)
        elif key == "name":
            value = value.strip()
        before = getattr(product, key)
        if before != value:
            setattr(product, key, value)
            changed[key] = [_jsonable(before), _jsonable(value)]
    if not changed:
        raise ValidationFailedError("nothing to change: every value is already as requested")
    session.flush()
    return product, changed


def _jsonable(value: Any) -> Any:
    return f"{value:.2f}" if isinstance(value, Decimal) else value


# --- import -------------------------------------------------------------------------------------

@dataclass
class RowVerdict:
    row: int                       # 1-based data row (the header is row 0)
    key: str                       # the SKU, for the person reading the preview
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def plan_import(session: Session, rows: list[dict[str, Any]]) -> list[RowVerdict]:
    """Check every row without writing: format, duplicates inside the file and in the catalog."""
    verdicts: list[RowVerdict] = []
    seen: dict[str, int] = {}
    skus = [str(r.get("sku") or "").strip().upper() for r in rows]
    existing = set(session.scalars(select(Product.sku).where(Product.sku.in_(skus))))
    for i, (raw, sku) in enumerate(zip(rows, skus, strict=True), start=1):
        v = RowVerdict(row=i, key=sku or "(no SKU)")
        if not _SKU.match(sku):
            v.errors.append("SKU must be 2-40 characters: A-Z, 0-9, '.', '_' or '-'")
        elif sku in seen:
            v.errors.append(f"SKU repeats row {seen[sku]}")
        elif sku in existing:
            v.errors.append("a product with this SKU already exists (edit it instead)")
        seen.setdefault(sku, i)
        name = str(raw.get("name") or "").strip()
        if not 2 <= len(name) <= 200:
            v.errors.append("name must be 2-200 characters")
        price = raw.get("unit_price")
        try:
            if price is None or money(str(price)) <= 0:
                v.errors.append("unit_price must be a positive amount")
        except (ValueError, TypeError):
            v.errors.append(f"unit_price is not an amount: {price!r}")
        if _flag(raw.get("is_physical")) is None:
            v.errors.append("is_physical must be yes or no")
        verdicts.append(v)
    return verdicts


def import_rows(session: Session, rows: list[dict[str, Any]]) -> list[Product]:
    verdicts = plan_import(session, rows)
    bad = [v for v in verdicts if not v.ok]
    if bad:
        raise ValidationFailedError(
            f"{len(bad)} of {len(rows)} rows have problems; nothing was imported",
            extra={"errors": [{"row": v.row, "key": v.key, "errors": v.errors} for v in bad]})
    return [create(session, sku=str(r["sku"]).strip().upper(), name=str(r["name"]),
                   unit_price=money(str(r["unit_price"])),
                   is_physical=bool(_flag(r.get("is_physical")))) for r in rows]


def _flag(value: Any) -> bool | None:
    """A spreadsheet yes/no cell; empty means no. None if it is neither."""
    text = str(value).strip().lower() if value is not None else ""
    if text in {"yes", "y", "true", "1"}:
        return True
    return False if text in {"no", "n", "false", "0", ""} else None
