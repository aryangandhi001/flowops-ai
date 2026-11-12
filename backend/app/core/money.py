"""Money arithmetic with ``Decimal``.

Why not ``float``: binary floating point cannot represent most decimal fractions exactly
(``0.1 + 0.2 != 0.3``), so repeated money arithmetic drifts. ``Decimal`` is exact for base-10
values, and we round explicitly, with a stated rule, at defined points (line totals, tax,
discounts). Passing a float into these helpers is a programming error and raises immediately.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
CURRENCY = "INR"  # single-currency MVP (ADR-0011)


def money(value: Decimal | int | str) -> Decimal:
    """Convert to a Decimal rounded to paise (2 dp, half-up). Rejects floats and bools."""
    if isinstance(value, bool | float):
        raise TypeError(f"money() does not accept {type(value).__name__}; use Decimal or str")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"not a valid amount: {value!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"amount must be finite: {value!r}")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def percentage_of(amount: Decimal, percent: Decimal) -> Decimal:
    """``percent`` % of ``amount``, rounded to paise. ``percentage_of(67500, 5) == 3375.00``."""
    return money(amount * percent / Decimal(100))


def apply_rate(amount: Decimal, rate: Decimal) -> Decimal:
    """``amount * rate`` rounded to paise. Used for tax: ``apply_rate(64125, 0.18) == 11542.50``."""
    return money(amount * rate)
