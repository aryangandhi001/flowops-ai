"""Catalog of known business policies and their parameter schemas.

Every policy key the system understands is declared here with a typed parameter model. Policy
rows in the database are validated against these models when loaded, so a malformed or unknown
policy fails loudly at startup instead of being misread at decision time. The *values* live in the
database (versioned, append-only); this module defines only their *shape*.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.models.enums import PolicyDomain


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScoreParam(_Params):
    value: int = Field(ge=0, le=100)


class PercentParam(_Params):
    value: Decimal = Field(ge=0, le=100)


class RateParam(_Params):
    value: Decimal = Field(ge=0, le=1)


class DaysParam(_Params):
    value: int = Field(ge=0, le=365)


class HoursParam(_Params):
    value: int = Field(ge=1, le=24 * 30)


class AmountParam(_Params):
    value: Decimal = Field(ge=0, decimal_places=2)


class FlagParam(_Params):
    value: bool


@dataclass(frozen=True)
class PolicySpec:
    domain: PolicyDomain
    description: str
    params: type[_Params]


D = PolicyDomain

POLICY_CATALOG: dict[str, PolicySpec] = {
    "sales.lead_min_qualification_score": PolicySpec(
        D.SALES, "Minimum deterministic score for a lead to qualify", ScoreParam),
    "sales.quote_discount_auto_approve_max_pct": PolicySpec(
        D.SALES, "Discounts above this percentage need sales_manager approval", PercentParam),
    "sales.quote_discount_hard_cap_pct": PolicySpec(
        D.SALES, "Discounts above this percentage are denied outright", PercentParam),
    "sales.quote_validity_days": PolicySpec(
        D.SALES, "Days a quote remains valid after issue", DaysParam),
    "sales.gst_rate": PolicySpec(
        D.SALES, "Simulated GST rate applied to taxable amounts", RateParam),
    "customer.credit_hold_blocks_orders": PolicySpec(
        D.CUSTOMER, "Orders cannot be created for customers on credit hold", FlagParam),
    "support.return_window_days": PolicySpec(
        D.SUPPORT, "Refund/replacement eligibility window, counted from delivery", DaysParam),
    "support.refund_auto_approve_limit_inr": PolicySpec(
        D.SUPPORT, "Cumulative refunds per invoice above this need finance_manager approval",
        AmountParam),
    "support.high_value_order_threshold_inr": PolicySpec(
        D.SUPPORT, "Orders at or above this value raise ticket priority", AmountParam),
    "finance.credit_note_auto_approve_limit_inr": PolicySpec(
        D.FINANCE, "Standalone credit notes above this need finance_manager approval",
        AmountParam),
    "finance.duplicate_payment_window_days": PolicySpec(
        D.FINANCE, "Window for suspected-duplicate payment detection", DaysParam),
    "finance.payment_match_tolerance_inr": PolicySpec(
        D.FINANCE, "Absolute tolerance when matching payment amounts (rounding)", AmountParam),
    "finance.default_payment_terms_days": PolicySpec(
        D.FINANCE, "Default invoice payment terms", DaysParam),
    "approvals.expiry_hours": PolicySpec(
        D.APPROVALS, "Pending approvals expire after this many hours", HoursParam),
}


class PolicyConfigError(ValueError):
    pass


def validate_parameters(policy_key: str, parameters: dict[str, Any]) -> _Params:
    spec = POLICY_CATALOG.get(policy_key)
    if spec is None:
        raise PolicyConfigError(f"unknown policy key: {policy_key}")
    try:
        return spec.params.model_validate(parameters)
    except ValidationError as exc:
        raise PolicyConfigError(f"invalid parameters for {policy_key}: {exc}") from exc


def validate_policy_set(policies: dict[str, dict[str, Any]]) -> None:
    """Validate a complete policy set, including rules that relate policies to each other."""
    missing = POLICY_CATALOG.keys() - policies.keys()
    if missing:
        raise PolicyConfigError(f"missing policies: {sorted(missing)}")
    parsed = {key: validate_parameters(key, params) for key, params in policies.items()}
    auto = parsed["sales.quote_discount_auto_approve_max_pct"]
    cap = parsed["sales.quote_discount_hard_cap_pct"]
    if auto.value > cap.value:  # type: ignore[attr-defined]
        raise PolicyConfigError("discount auto-approve maximum exceeds the hard cap")
