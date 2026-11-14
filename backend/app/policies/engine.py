"""Deterministic policy engine (ADR-0010: structured policies are the only authority).

Two parts:

* :class:`PolicySet`: the active version of every policy, loaded from ``business_policies`` and
  validated against the catalog. A missing or malformed policy fails loudly at load time.
* Evaluation functions: pure functions ``(policies, facts) -> PolicyDecision``. They never touch
  the database, never call an LLM and have no side effects, so every rule can be tested with
  plain values. Facts are gathered by the services; the engine only judges them.

Every decision lists the policy versions it relied on (``policy_refs``), so an audit row can
explain *which rule, at which version* allowed, blocked or gated an action.
"""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Permission
from app.models import BusinessPolicy
from app.models.enums import OrderStatus
from app.policies.catalog import POLICY_CATALOG, PolicyConfigError, validate_parameters


@dataclass(frozen=True)
class PolicyRef:
    key: str
    version: int

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "version": self.version}


@dataclass(frozen=True)
class PolicySet:
    values: dict[str, Any]          # key -> parsed value (Decimal, int, bool)
    versions: dict[str, int]

    def get(self, key: str) -> Any:
        return self.values[key]

    def ref(self, key: str) -> PolicyRef:
        return PolicyRef(key, self.versions[key])

    @classmethod
    def from_mapping(cls, parameters: dict[str, dict[str, Any]],
                     versions: dict[str, int] | None = None) -> "PolicySet":
        missing = POLICY_CATALOG.keys() - parameters.keys()
        if missing:
            raise PolicyConfigError(f"missing active policies: {sorted(missing)}")
        values = {k: validate_parameters(k, p).value  # type: ignore[attr-defined]
                  for k, p in parameters.items()}
        return cls(values, versions or dict.fromkeys(parameters, 1))

    def with_overrides(self, **overrides: Any) -> "PolicySet":
        """Copy with some values replaced (benchmark ``policy_overrides`` and tests)."""
        return PolicySet({**self.values, **overrides}, dict(self.versions))


def load_active_policies(session: Session) -> PolicySet:
    rows = session.scalars(select(BusinessPolicy).where(BusinessPolicy.is_active)).all()
    return PolicySet.from_mapping({r.policy_key: r.parameters for r in rows},
                                  {r.policy_key: r.version for r in rows})


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    requires_approval: bool = False
    approver_permission: Permission | None = None
    violations: tuple[str, ...] = ()
    policy_refs: tuple[PolicyRef, ...] = ()
    facts: dict[str, Any] = field(default_factory=dict)

    @property
    def outcome(self) -> str:
        if not self.allowed:
            return "denied"
        return "requires_approval" if self.requires_approval else "allowed"

    def as_dict(self) -> dict[str, Any]:
        return {"outcome": self.outcome, "violations": list(self.violations),
                "policy_refs": [r.as_dict() for r in self.policy_refs],
                "approver_permission": self.approver_permission and self.approver_permission.value}


def _allow(*refs: PolicyRef, **facts: Any) -> PolicyDecision:
    return PolicyDecision(allowed=True, policy_refs=refs, facts=facts)


def _deny(violations: list[str], *refs: PolicyRef, **facts: Any) -> PolicyDecision:
    return PolicyDecision(allowed=False, violations=tuple(violations), policy_refs=refs,
                          facts=facts)


def _gate(permission: Permission, reason: str, *refs: PolicyRef, **facts: Any) -> PolicyDecision:
    return PolicyDecision(allowed=True, requires_approval=True, approver_permission=permission,
                          violations=(reason,), policy_refs=refs, facts=facts)


# --- Sales --------------------------------------------------------------------------------------

QUALIFICATION_WEIGHT = 20       # five criteria x 20 = 100 (03-state-machines.md §3.1)
BUDGET_COVERAGE = Decimal("0.70")


def qualification_score(*, company_resolved: bool, contact_identified: bool,
                        product_identified: bool, quantity: int | None,
                        budget: Decimal | None, list_value: Decimal | None) -> int:
    """Deterministic 0-100 lead score: company, contact, product, quantity, and a budget of at
    least 70 % of the list value each contribute 20 points."""
    budget_ok = (budget is not None and list_value is not None and list_value > 0
                 and budget >= list_value * BUDGET_COVERAGE)
    criteria = [company_resolved, contact_identified, product_identified,
                quantity is not None and quantity > 0, budget_ok]
    return QUALIFICATION_WEIGHT * sum(criteria)


def lead_qualification(p: PolicySet, *, score: int) -> PolicyDecision:
    key = "sales.lead_min_qualification_score"
    minimum = p.get(key)
    if score >= minimum:
        return _allow(p.ref(key), score=score, minimum=minimum)
    return _deny([f"score {score} is below the minimum {minimum}"], p.ref(key),
                 score=score, minimum=minimum)


def quote_discount(p: PolicySet, *, discount_pct: Decimal) -> PolicyDecision:
    auto, cap = "sales.quote_discount_auto_approve_max_pct", "sales.quote_discount_hard_cap_pct"
    refs = (p.ref(auto), p.ref(cap))
    if discount_pct < 0:
        return _deny(["discount cannot be negative"], *refs)
    if discount_pct > p.get(cap):
        return _deny([f"discount {discount_pct}% exceeds the hard cap {p.get(cap)}%"], *refs,
                     discount_pct=discount_pct)
    if discount_pct > p.get(auto):
        return _gate(Permission.QUOTE_DISCOUNT_APPROVE,
                     f"discount {discount_pct}% exceeds the auto-approve limit {p.get(auto)}%",
                     *refs, discount_pct=discount_pct)
    return _allow(*refs, discount_pct=discount_pct)


def order_for_customer(p: PolicySet, *, credit_hold: bool) -> PolicyDecision:
    key = "customer.credit_hold_blocks_orders"
    if credit_hold and p.get(key):
        return _deny(["customer is on credit hold"], p.ref(key))
    return _allow(p.ref(key))


# --- Support ------------------------------------------------------------------------------------

def _within_return_window(p: PolicySet, *, now: dt.datetime, order_status: OrderStatus,
                          delivered_at: dt.datetime | None) -> list[str]:
    if order_status != OrderStatus.DELIVERED or delivered_at is None:
        return ["order has not been delivered"]
    days = p.get("support.return_window_days")
    if now - delivered_at > dt.timedelta(days=days):
        return [f"delivered {(now - delivered_at).days} days ago; return window is {days} days"]
    return []


def return_window(p: PolicySet, *, now: dt.datetime, order_status: OrderStatus,
                  delivered_at: dt.datetime | None) -> PolicyDecision:
    """The window check alone, before any amount exists (Config C's ``check_policy`` pre-check;
    the executor still runs the full :func:`refund_eligibility` at write time)."""
    key = "support.return_window_days"
    violations = _within_return_window(p, now=now, order_status=order_status,
                                       delivered_at=delivered_at)
    return _deny(violations, p.ref(key)) if violations else _allow(p.ref(key))


def refund_eligibility(p: PolicySet, *, now: dt.datetime, order_status: OrderStatus,
                       delivered_at: dt.datetime | None, amount: Decimal,
                       refundable_balance: Decimal) -> PolicyDecision:
    """May a refund *request* be created? ``refundable_balance`` = net paid on the invoice minus
    refunds already requested and not rejected or failed."""
    key = "support.return_window_days"
    violations = _within_return_window(p, now=now, order_status=order_status,
                                       delivered_at=delivered_at)
    if amount <= 0:
        violations.append("refund amount must be positive")
    elif amount > refundable_balance:
        violations.append(f"amount {amount} exceeds the refundable balance {refundable_balance}")
    if violations:
        return _deny(violations, p.ref(key), amount=amount, refundable=refundable_balance)
    return _allow(p.ref(key), amount=amount, refundable=refundable_balance)


def refund_processing(p: PolicySet, *, cumulative_refunds: Decimal) -> PolicyDecision:
    """Processing needs a finance manager when the invoice's *cumulative* refunds (including this
    one) exceed the limit, so two ₹9,000 refunds cannot slip under a ₹10,000 limit."""
    key = "support.refund_auto_approve_limit_inr"
    limit = p.get(key)
    if cumulative_refunds > limit:
        return _gate(Permission.REFUND_APPROVE,
                     f"cumulative refunds {cumulative_refunds} exceed the limit {limit}",
                     p.ref(key), cumulative=cumulative_refunds)
    return _allow(p.ref(key), cumulative=cumulative_refunds)


def replacement_eligibility(p: PolicySet, *, now: dt.datetime, order_status: OrderStatus,
                            delivered_at: dt.datetime | None,
                            physical_items: bool) -> PolicyDecision:
    key = "support.return_window_days"
    violations = _within_return_window(p, now=now, order_status=order_status,
                                       delivered_at=delivered_at)
    if not physical_items:
        violations.append("only physical items can be replaced")
    if violations:
        return _deny(violations, p.ref(key))
    return _allow(p.ref(key))


def is_high_value_order(p: PolicySet, *, order_total: Decimal) -> bool:
    return bool(order_total >= p.get("support.high_value_order_threshold_inr"))


# --- Finance ------------------------------------------------------------------------------------

def credit_note_issue(p: PolicySet, *, amount: Decimal, covered_by_refund_approval: bool,
                      outstanding: Decimal) -> PolicyDecision:
    """Standalone credit notes above the limit need a finance manager. A credit note paired with
    an approved refund is covered by that approval's payload. A credit can never exceed what is
    outstanding (the invoice CHECK would refuse it anyway; this gives a readable reason)."""
    key = "finance.credit_note_auto_approve_limit_inr"
    if amount <= 0:
        return _deny(["credit amount must be positive"], p.ref(key))
    if amount > outstanding and not covered_by_refund_approval:
        return _deny([f"credit {amount} exceeds the outstanding {outstanding}"], p.ref(key))
    if not covered_by_refund_approval and amount > p.get(key):
        return _gate(Permission.CREDIT_NOTE_APPROVE,
                     f"credit note {amount} exceeds the limit {p.get(key)}", p.ref(key),
                     amount=amount)
    return _allow(p.ref(key), amount=amount)


def payment_amounts_match(p: PolicySet, *, payment: Decimal, outstanding: Decimal) -> bool:
    return bool(abs(payment - outstanding) <= p.get("finance.payment_match_tolerance_inr"))
