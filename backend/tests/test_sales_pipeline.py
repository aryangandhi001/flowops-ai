"""Sales pipeline: lead → qualify → opportunity → quote → issue (discount approval) → accept →
order → invoice. Prices come from the catalog, GST from policy; nobody supplies a total."""

import datetime as dt
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.approvals.service import decide
from app.core.clock import FrozenClock
from app.models import ApprovalRequest, Invoice, Lead, Order, Quote, User
from app.models.enums import LeadStatus, QuoteStatus, ToolExecutionStatus
from app.outbox.dispatcher import OutboxDispatcher
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

S = ToolExecutionStatus
D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


class Sales:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.clock = FrozenClock(NOW)
        self.executor = ToolExecutor(default_registry(), clock=self.clock)
        self.rep = self.user("sales.rep1@flowops.local")

    def user(self, email: str) -> User:
        found = self.db.scalar(select(User).where(User.email == email))
        assert found is not None
        return found

    def call(self, tool: str, **args: Any) -> Any:
        run = f.make_run(self.db, actor_user_id=self.rep.id)
        self.db.commit()
        return self.executor.execute(self.db, tool=tool, args=args, actor=self.rep, run_id=run.id,
                                     policies=load_active_policies(self.db))

    def quote(self, number: str) -> Quote:
        found = self.db.scalar(select(Quote).where(Quote.quote_number == number)
                               .execution_options(populate_existing=True))
        assert found is not None
        return found

    def opportunity_for_new_lead(self, name: str = "Zenith Analytics") -> int:
        lead = self.call("create_lead", company_name=name, product_sku="FS-STD", quantity=10,
                         budget_amount="40000.00", contact_email=f"buyer@{name.split()[0]}.example")
        assert lead.succeeded, lead
        qualified = self.call("qualify_lead", lead_id=lead.result["lead_id"])
        assert qualified.result == {"lead_id": lead.result["lead_id"], "score": 100,
                                    "status": "qualified"}
        opp = self.call("create_opportunity", lead_id=lead.result["lead_id"])
        assert opp.succeeded, opp
        return int(opp.result["opportunity_id"])


@pytest.fixture
def sales(db: Session) -> Sales:
    return Sales(db)


def test_full_pipeline_to_invoice(sales: Sales) -> None:
    opp = sales.opportunity_for_new_lead()
    quote = sales.call("create_quote", opportunity_id=opp, discount_pct="5",
                       lines=[{"product_sku": "FS-STD", "quantity": 10}])
    assert quote.succeeded, quote
    # 10 x 4,500 = 45,000; 5 % = 2,250; GST 18 % of 42,750 = 7,695; total 50,445
    assert quote.result["total"] == "50445.00"
    number = quote.result["quote_number"]
    assert sales.call("issue_quote", quote_number=number).succeeded          # 5 % <= 10 %
    accepted = sales.call("accept_quote", quote_number=number)
    assert accepted.succeeded, accepted
    OutboxDispatcher(sales.executor, clock=sales.clock).dispatch_once(sales.db)
    order = sales.db.scalar(select(Order).where(Order.order_number
                                                == accepted.result["order_number"]))
    assert order is not None and order.total_amount == D("50445.00")
    invoice = sales.db.scalar(select(Invoice).where(Invoice.order_id == order.id))
    assert invoice is not None and invoice.total_amount == D("50445.00")


def test_discount_above_limit_needs_a_sales_manager(sales: Sales) -> None:
    opp = sales.opportunity_for_new_lead("Kestrel Retail")
    number = sales.call("create_quote", opportunity_id=opp, discount_pct="15",
                        lines=[{"product_sku": "FS-STD", "quantity": 10}]).result["quote_number"]
    gated = sales.call("issue_quote", quote_number=number)
    assert gated.status == S.APPROVAL_REQUIRED
    assert sales.quote(number).status == QuoteStatus.PENDING_APPROVAL
    approval = sales.db.get(ApprovalRequest, gated.approval_request_id)
    assert approval is not None and approval.required_role == "sales_manager"

    decide(sales.db, approval_id=approval.id, decider=sales.user("sales.manager1@flowops.local"),
           decision="approve", note=None, clock=sales.clock)
    sales.db.commit()
    issued = sales.call("issue_quote", quote_number=number)
    assert issued.succeeded, issued
    quote = sales.quote(number)
    assert quote.status == QuoteStatus.APPROVED and quote.approval_request_id == approval.id


def test_discount_above_the_hard_cap_creates_nothing(sales: Sales) -> None:
    opp = sales.opportunity_for_new_lead("Osprey Foods")
    out = sales.call("create_quote", opportunity_id=opp, discount_pct="30",
                     lines=[{"product_sku": "FS-STD", "quantity": 10}])
    assert out.status == S.POLICY_DENIED and "hard cap" in (out.detail or "")
    assert sales.db.scalar(select(Quote).where(Quote.opportunity_id == opp)) is None


def test_weak_lead_is_disqualified_and_cannot_convert(sales: Sales) -> None:
    lead = sales.call("create_lead", company_name="Heron Media", product_sku="FS-ENT")
    out = sales.call("qualify_lead", lead_id=lead.result["lead_id"])
    assert out.result["score"] == 40 and out.result["status"] == "disqualified"
    stored = sales.db.get(Lead, lead.result["lead_id"])
    assert stored is not None and stored.status == LeadStatus.DISQUALIFIED
    convert = sales.call("create_opportunity", lead_id=lead.result["lead_id"])
    assert convert.status == S.FAILED and convert.error_code == "INVALID_STATE_TRANSITION"


def test_new_revision_supersedes_the_draft(sales: Sales) -> None:
    opp = sales.opportunity_for_new_lead("Ibis Software")
    lines = [{"product_sku": "FS-STD", "quantity": 10}]
    first = sales.call("create_quote", opportunity_id=opp, lines=lines).result
    second = sales.call("create_quote", opportunity_id=opp, discount_pct="2", lines=lines).result
    assert second["revision"] == first["revision"] + 1
    assert sales.quote(first["quote_number"]).status == QuoteStatus.SUPERSEDED
