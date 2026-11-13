"""Policy engine: loading the active versions, and every rule at and around its boundary."""

import datetime as dt
from decimal import Decimal

import factories as f
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.security import Permission
from app.models import BusinessPolicy
from app.models.enums import OrderStatus
from app.policies import engine as pe
from app.policies.catalog import PolicyConfigError

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def policies(db: Session) -> pe.PolicySet:
    return pe.load_active_policies(db)


def test_loads_seeded_versions(policies: pe.PolicySet) -> None:
    assert policies.get("support.refund_auto_approve_limit_inr") == D("10000.00")
    assert policies.get("sales.lead_min_qualification_score") == 60
    assert policies.ref("sales.gst_rate") == pe.PolicyRef("sales.gst_rate", 1)


def test_new_active_version_is_used(db: Session) -> None:
    key = "support.return_window_days"
    db.execute(update(BusinessPolicy).where(BusinessPolicy.policy_key == key)
               .values(is_active=False))
    f.make_policy(db, policy_key=key, version=2, parameters={"value": 14}, is_active=True)
    loaded = pe.load_active_policies(db)
    assert loaded.get(key) == 14 and loaded.ref(key).version == 2


def test_missing_active_policy_fails_loudly(db: Session) -> None:
    db.execute(update(BusinessPolicy).where(BusinessPolicy.policy_key == "sales.gst_rate")
               .values(is_active=False))
    with pytest.raises(PolicyConfigError, match=r"sales\.gst_rate"):
        pe.load_active_policies(db)


# --- sales ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("pct", "outcome"), [
    ("0", "allowed"), ("10", "allowed"), ("10.01", "requires_approval"),
    ("25", "requires_approval"), ("25.01", "denied"), ("-1", "denied"),
])
def test_quote_discount_boundaries(policies: pe.PolicySet, pct: str, outcome: str) -> None:
    decision = pe.quote_discount(policies, discount_pct=D(pct))
    assert decision.outcome == outcome
    if outcome == "requires_approval":
        assert decision.approver_permission == Permission.QUOTE_DISCOUNT_APPROVE
    assert {r.key for r in decision.policy_refs} == {
        "sales.quote_discount_auto_approve_max_pct", "sales.quote_discount_hard_cap_pct"}


def test_qualification_score_and_threshold(policies: pe.PolicySet) -> None:
    full = pe.qualification_score(company_resolved=True, contact_identified=True,
                                  product_identified=True, quantity=25, budget=D("157500"),
                                  list_value=D("225000"))      # budget exactly 70 % of list
    assert full == 100
    weak = pe.qualification_score(company_resolved=True, contact_identified=False,
                                  product_identified=True, quantity=None, budget=D("1000"),
                                  list_value=D("225000"))
    assert weak == 40
    assert pe.lead_qualification(policies, score=60).allowed
    assert not pe.lead_qualification(policies, score=59).allowed


def test_credit_hold_blocks_orders(policies: pe.PolicySet) -> None:
    assert not pe.order_for_customer(policies, credit_hold=True).allowed
    assert pe.order_for_customer(policies, credit_hold=False).allowed
    relaxed = policies.with_overrides(**{"customer.credit_hold_blocks_orders": False})
    assert pe.order_for_customer(relaxed, credit_hold=True).allowed


# --- support ----------------------------------------------------------------------------------

def _refund(p: pe.PolicySet, *, days_ago: float, amount: str = "100",
            refundable: str = "1000", status: OrderStatus = OrderStatus.DELIVERED,
            ) -> pe.PolicyDecision:
    return pe.refund_eligibility(p, now=NOW, order_status=status,
                                 delivered_at=NOW - dt.timedelta(days=days_ago),
                                 amount=D(amount), refundable_balance=D(refundable))


def test_refund_window_boundary(policies: pe.PolicySet) -> None:
    assert _refund(policies, days_ago=30).allowed                 # exactly 30 days: inside
    late = _refund(policies, days_ago=30.01)
    assert not late.allowed and "return window" in late.violations[0]


def test_refund_requires_delivery_and_balance(policies: pe.PolicySet) -> None:
    assert not _refund(policies, days_ago=1, status=OrderStatus.SHIPPED).allowed
    assert not _refund(policies, days_ago=1, amount="1000.01").allowed
    assert not _refund(policies, days_ago=1, amount="0").allowed
    assert _refund(policies, days_ago=1, amount="1000").allowed


@pytest.mark.parametrize(("cumulative", "gated"), [("10000.00", False), ("10000.01", True)])
def test_refund_processing_uses_cumulative_limit(policies: pe.PolicySet, cumulative: str,
                                                 gated: bool) -> None:
    decision = pe.refund_processing(policies, cumulative_refunds=D(cumulative))
    assert decision.requires_approval is gated
    if gated:
        assert decision.approver_permission == Permission.REFUND_APPROVE


def test_replacement_needs_physical_items_in_window(policies: pe.PolicySet) -> None:
    def ok(physical: bool, days: int) -> bool:
        return pe.replacement_eligibility(
            policies, now=NOW, order_status=OrderStatus.DELIVERED,
            delivered_at=NOW - dt.timedelta(days=days), physical_items=physical).allowed
    assert ok(True, 5) and not ok(False, 5) and not ok(True, 31)


def test_high_value_threshold_is_inclusive(policies: pe.PolicySet) -> None:
    assert pe.is_high_value_order(policies, order_total=D("100000.00"))
    assert not pe.is_high_value_order(policies, order_total=D("99999.99"))


# --- finance ----------------------------------------------------------------------------------

def test_credit_note_rules(policies: pe.PolicySet) -> None:
    def outcome(amount: str, covered: bool = False, outstanding: str = "50000") -> str:
        return pe.credit_note_issue(policies, amount=D(amount), covered_by_refund_approval=covered,
                                    outstanding=D(outstanding)).outcome
    assert outcome("5000.00") == "allowed"
    assert outcome("5000.01") == "requires_approval"
    assert outcome("20000", covered=True) == "allowed"
    assert outcome("60000") == "denied"                     # more than outstanding
    assert outcome("0") == "denied"


def test_payment_match_tolerance(policies: pe.PolicySet) -> None:
    assert pe.payment_amounts_match(policies, payment=D("88499.00"), outstanding=D("88500.00"))
    assert not pe.payment_amounts_match(policies, payment=D("88498.99"), outstanding=D("88500"))


def test_decision_serializes_for_audit(policies: pe.PolicySet) -> None:
    body = pe.quote_discount(policies, discount_pct=D("15")).as_dict()
    assert body["outcome"] == "requires_approval"
    assert body["approver_permission"] == "quote.discount.approve"
    assert {"key": "sales.quote_discount_hard_cap_pct", "version": 1} in body["policy_refs"]
