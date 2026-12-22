"""Every database constraint rejects what it is supposed to reject.

Why test the database and not just the services? Constraints are the last line of defence: they
hold when service code has a bug, when two requests race, and when an LLM proposes something
invalid. A constraint that was never observed to fire might be misspelled, too weak, or missing.

Each case names the *exact* constraint expected to fire. PostgreSQL evaluates CHECK constraints
in alphabetical order by name, so each case is built to violate only its target (or to violate
it first). ``test_every_check_and_partial_unique_has_a_case`` fails if a constraint exists in the
database without a case here.
"""

import datetime as dt
from collections.abc import Callable
from decimal import Decimal as D
from typing import Any

import factories as f
import pytest
from conftest import violates
from sqlalchemy import Enum as SAEnum
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import Role
from app.database.base import Base
from app.models import RateLimitBucket
from app.models.enums import (
    ApprovalStatus,
    EnquiryStatus,
    EscalationStatus,
    EventStatus,
    InvoiceStatus,
    LeadStatus,
    OrderStatus,
    OrderType,
    PaymentStatus,
    QuoteStatus,
    RefundStatus,
    RunStatus,
    TicketStatus,
    ToolExecutionStatus,
)

Case = tuple[str, Callable[[Session], Any]]
HOUR = dt.timedelta(hours=1)


def _fm(s: Session) -> int:
    return f.user_id(s, "finance.manager1@flowops.local")


# --- CHECK constraints -------------------------------------------------------------------------

CHECK_CASES: list[Case] = [
    # identity / sales
    ("ck_users_email_lowercase", lambda s: f.make_user(s, email="Mixed@Test.local")),
    ("ck_users_failed_logins_nonnegative", lambda s: f.make_user(s, failed_logins=-1)),
    ("ck_users_token_version_nonnegative", lambda s: f.make_user(s, token_version=-1)),
    ("ck_rate_limit_buckets_count_positive",
     lambda s: s.add(RateLimitBucket(key=f"k{f.unique()}", window_start=dt.datetime.now(dt.UTC),
                                     count=0))),
    ("ck_users_system_has_no_password",
     lambda s: f.make_user(s, role=Role.SYSTEM, password_hash="scrypt$x")),
    ("ck_users_guest_has_no_password",
     lambda s: f.make_user(s, role=Role.GUEST, password_hash="scrypt$x")),
    ("ck_invoices_kind_matches_order",
     lambda s: f.make_invoice(s, kind="opening_balance")),      # an opening balance with an order
    ("ck_users_mfa_enabled_has_nonce",
     lambda s: f.make_user(s, mfa_enabled_at=dt.datetime.now(dt.UTC), mfa_nonce=None)),
    ("ck_companies_domain_lowercase", lambda s: f.make_company(s, domain="UPPER.example")),
    ("ck_contacts_email_lowercase", lambda s: f.make_contact(s, email="Mixed@company.example")),
    ("ck_products_unit_price_positive", lambda s: f.make_product(s, unit_price=D("0"))),
    ("ck_enquiries_email_lowercase", lambda s: f.make_enquiry(s, email="Mixed@Test.example")),
    ("ck_enquiries_quantity_positive", lambda s: f.make_enquiry(s, quantity=0)),
    ("ck_enquiries_review_has_reason",
     lambda s: f.make_enquiry(s, status=EnquiryStatus.NEEDS_REVIEW)),
    ("ck_leads_quantity_positive", lambda s: f.make_lead(s, quantity=0)),
    ("ck_leads_budget_nonnegative", lambda s: f.make_lead(s, budget_amount=D("-1"))),
    ("ck_leads_score_range", lambda s: f.make_lead(s, qualification_score=101)),
    ("ck_opportunities_expected_value_nonnegative",
     lambda s: f.make_opportunity(s, expected_value=D("-1"))),
    ("ck_quotes_currency_inr", lambda s: f.make_quote(s, currency="USD")),
    ("ck_quotes_revision_positive", lambda s: f.make_quote(s, revision=0)),
    ("ck_quotes_discount_pct_range", lambda s: f.make_quote(s, discount_pct=D("150"))),
    ("ck_quotes_tax_rate_range", lambda s: f.make_quote(s, tax_rate=D("1.5"))),
    ("ck_quotes_amounts_nonnegative",
     lambda s: f.make_quote(s, tax_amount=D("-10"), total=D("990"))),
    # discount 200 on subtotal 100; tax chosen so every amount stays >= 0 and the sum still holds
    ("ck_quotes_discount_le_subtotal",
     lambda s: f.make_quote(s, subtotal=D("100"), discount_amount=D("200"), tax_amount=D("100"),
                            total=D("0"))),
    ("ck_quotes_total_arithmetic", lambda s: f.make_quote(s, total=D("1200"))),
    ("ck_quote_lines_quantity_positive",
     lambda s: f.make_quote_line(s, quantity=0, line_total=D("0"))),
    ("ck_quote_lines_unit_price_positive",
     lambda s: f.make_quote_line(s, unit_price=D("0"), line_total=D("0"))),
    ("ck_quote_lines_line_total_arithmetic", lambda s: f.make_quote_line(s, line_total=D("999"))),
    ("ck_customers_payment_terms_set", lambda s: f.make_customer(s, payment_terms_days=7)),
    # orders
    ("ck_orders_currency_inr", lambda s: f.make_order(s, currency="USD")),
    ("ck_orders_amounts_nonnegative",
     lambda s: f.make_order(s, subtotal=D("-100"), tax_amount=D("0"), total_amount=D("-100"))),
    ("ck_orders_total_arithmetic", lambda s: f.make_order(s, total_amount=D("1200"))),
    ("ck_orders_replacement_shape",   # a replacement with no parent order / ticket
     lambda s: f.make_order(s, order_type=OrderType.REPLACEMENT, subtotal=D("0"),
                            tax_amount=D("0"), total_amount=D("0"))),
    ("ck_orders_standard_shape",      # a standard order worth nothing
     lambda s: f.make_order(s, subtotal=D("0"), tax_amount=D("0"), total_amount=D("0"))),
    ("ck_orders_delivered_has_timestamp", lambda s: f.make_order(s, status=OrderStatus.DELIVERED)),
    ("ck_order_lines_quantity_positive",
     lambda s: f.make_order_line(s, quantity=0, line_total=D("0"))),
    ("ck_order_lines_unit_price_nonnegative",
     lambda s: f.make_order_line(s, unit_price=D("-1"), line_total=D("-2"))),
    ("ck_order_lines_line_total_arithmetic", lambda s: f.make_order_line(s, line_total=D("999"))),
    # support
    ("ck_support_tickets_description_length", lambda s: f.make_ticket(s, description="x" * 5001)),
    ("ck_support_tickets_resolved_has_resolution",
     lambda s: f.make_ticket(s, status=TicketStatus.RESOLVED)),
    # invoices: the money invariants
    ("ck_invoices_currency_inr", lambda s: f.make_invoice(s, currency="USD")),
    ("ck_invoices_total_arithmetic", lambda s: f.make_invoice(s, total_amount=D("1200"))),
    ("ck_invoices_total_positive",    # 'paid' keeps the status rule satisfied at zero outstanding
     lambda s: f.make_invoice(s, subtotal=D("0"), tax_amount=D("0"), total_amount=D("0"),
                              status=InvoiceStatus.PAID)),
    ("ck_invoices_amounts_nonnegative", lambda s: f.make_invoice(s, amount_credited=D("-1"))),
    ("ck_invoices_refunded_le_paid",  # refunding money that was never received
     lambda s: f.make_invoice(s, amount_refunded=D("100"))),
    ("ck_invoices_settlement_le_total",   # paid more than was billed
     lambda s: f.make_invoice(s, amount_paid=D("1280"), status=InvoiceStatus.PAID)),
    ("ck_invoices_due_after_issue", lambda s: f.make_invoice(s, due_date=dt.date(2026, 9, 1))),
    ("ck_invoices_status_matches_amounts",   # marked paid with nothing paid
     lambda s: f.make_invoice(s, status=InvoiceStatus.PAID)),
    # payments, allocations, credit notes, refunds, gateway
    ("ck_payments_currency_inr", lambda s: f.make_payment(s, currency="USD")),
    ("ck_payments_amount_positive", lambda s: f.make_payment(s, amount=D("0"))),
    ("ck_payments_allocated_within_amount",
     lambda s: f.make_payment(s, allocated_amount=D("2000"), status=PaymentStatus.NEEDS_REVIEW)),
    ("ck_payments_status_matches_allocation",   # 'allocated' with nothing allocated
     lambda s: f.make_payment(s, status=PaymentStatus.ALLOCATED)),
    ("ck_payment_allocations_amount_positive", lambda s: f.make_allocation(s, amount=D("0"))),
    ("ck_credit_notes_currency_inr", lambda s: f.make_credit_note(s, currency="USD")),
    ("ck_credit_notes_amount_positive", lambda s: f.make_credit_note(s, amount=D("0"))),
    ("ck_refund_requests_currency_inr", lambda s: f.make_refund(s, currency="USD")),
    ("ck_refund_requests_amount_positive", lambda s: f.make_refund(s, amount=D("0"))),
    ("ck_refund_requests_processed_has_gateway_ref",   # "issued" without proof of payout
     lambda s: f.make_refund(s, status=RefundStatus.PROCESSED)),
    ("ck_sim_gateway_payouts_amount_positive", lambda s: f.make_payout(s, amount=D("0"))),
    ("ck_refund_payouts_amount_positive", lambda s: f.make_refund_payout(s, amount=D("0"))),
    ("ck_notifications_attempts_nonnegative", lambda s: f.make_notification(s, attempts=-1)),
    ("ck_notifications_sent_has_timestamp", lambda s: f.make_notification(s, status="sent")),
    # governance
    ("ck_business_policies_version_positive", lambda s: f.make_policy(s, version=0)),
    ("ck_approval_requests_payload_hash_sha256", lambda s: f.make_approval(s, payload_hash="xyz")),
    ("ck_approval_requests_not_self_approved",   # the four-eyes rule
     lambda s: f.make_approval(s, status=ApprovalStatus.APPROVED,
                               decided_by_user_id=f.user_id(s), decided_at=f.NOW)),
    ("ck_approval_requests_decided_has_decider",
     lambda s: f.make_approval(s, status=ApprovalStatus.APPROVED)),
    ("ck_approval_requests_executed_has_timestamp",
     lambda s: f.make_approval(s, status=ApprovalStatus.EXECUTED, decided_by_user_id=_fm(s),
                               decided_at=f.NOW)),
    ("ck_approval_requests_amount_positive", lambda s: f.make_approval(s, amount=D("0"))),
    ("ck_escalations_resolved_has_resolver",
     lambda s: f.make_escalation(s, status=EscalationStatus.RESOLVED)),
    # execution trace
    ("ck_workflow_runs_request_hash_sha256", lambda s: f.make_run(s, request_hash="not-a-hash")),
    ("ck_workflow_runs_request_text_length", lambda s: f.make_run(s, request_text="x" * 4001)),
    ("ck_workflow_runs_finished_after_started",
     lambda s: f.make_run(s, started_at=f.NOW, finished_at=f.NOW - HOUR)),
    ("ck_workflow_runs_terminal_has_finished_at",
     lambda s: f.make_run(s, status=RunStatus.COMPLETED)),
    ("ck_workflow_steps_attempt_positive", lambda s: f.make_step(s, attempt=0)),
    ("ck_tool_executions_args_hash_sha256", lambda s: f.make_tool_execution(s, args_hash="bad")),
    ("ck_tool_executions_attempt_positive", lambda s: f.make_tool_execution(s, attempt=0)),
    ("ck_llm_calls_tokens_nonnegative", lambda s: f.make_llm_call(s, input_tokens=-1)),
    ("ck_llm_calls_latency_nonnegative", lambda s: f.make_llm_call(s, latency_ms=-1)),
    ("ck_domain_events_attempts_nonnegative", lambda s: f.make_event(s, attempts=-1)),
    ("ck_domain_events_processed_has_timestamp",
     lambda s: f.make_event(s, status=EventStatus.PROCESSED)),
    ("ck_audit_logs_row_hash_sha256", lambda s: f.make_audit(s, row_hash="bad")),
    ("ck_audit_logs_prev_hash_sha256", lambda s: f.make_audit(s, prev_hash="bad")),
]


@pytest.mark.parametrize(("constraint", "action"), CHECK_CASES, ids=[c[0] for c in CHECK_CASES])
def test_check_constraint_rejects_violation(db: Session, constraint: str,
                                            action: Callable[[Session], Any]) -> None:
    with violates(db, constraint):
        action(db)


# --- Partial unique indexes: the duplicate guards ----------------------------------------------
# Each has a negative test (duplicate rejected) and a positive test (allowed once the first
# record leaves the guarded state), because a partial index that is too broad is also a bug.

def test_one_open_lead_per_company_and_product(db: Session) -> None:
    first = f.make_lead(db)
    with violates(db, "uq_leads_open_company_product"):
        f.make_lead(db, company_id=first.company_id, source="duplicate")
    first.status = LeadStatus.DISQUALIFIED
    db.flush()
    f.make_lead(db, company_id=first.company_id, source="new-attempt")   # now allowed


def test_one_live_quote_per_opportunity(db: Session) -> None:
    first = f.make_quote(db)
    with violates(db, "uq_quotes_live_per_opportunity"):
        f.make_quote(db, opportunity_id=first.opportunity_id, revision=2)
    first.status = QuoteStatus.SUPERSEDED
    db.flush()
    f.make_quote(db, opportunity_id=first.opportunity_id, revision=2)


def test_one_replacement_order_per_ticket(db: Session) -> None:
    first = f.make_replacement_order(db)
    with violates(db, "uq_orders_replacement_per_ticket"):
        f.make_replacement_order(db, parent_order_id=first.parent_order_id,
                                 customer_id=first.customer_id,
                                 source_ticket_id=first.source_ticket_id)


def test_one_live_refund_per_ticket(db: Session) -> None:
    ticket = f.make_ticket(db)
    invoice = f.make_invoice(db)
    first = f.make_refund(db, invoice_id=invoice.id, ticket_id=ticket.id)
    with violates(db, "uq_refund_requests_live_per_ticket"):
        f.make_refund(db, invoice_id=invoice.id, ticket_id=ticket.id)
    first.status = RefundStatus.REJECTED
    db.flush()
    f.make_refund(db, invoice_id=invoice.id, ticket_id=ticket.id)   # a rejected refund frees it
    f.make_refund(db, invoice_id=invoice.id)   # refunds without a ticket are not limited by it
    f.make_refund(db, invoice_id=invoice.id)


def test_one_active_version_per_policy_key(db: Session) -> None:
    first = f.make_policy(db)
    with violates(db, "uq_business_policies_active_key"):
        f.make_policy(db, policy_key=first.policy_key, version=2)
    f.make_policy(db, policy_key=first.policy_key, version=2, is_active=False)


def test_one_pending_approval_per_action_and_payload(db: Session) -> None:
    first = f.make_approval(db)
    same = {"entity_id": first.entity_id, "payload_hash": first.payload_hash}
    with violates(db, "uq_approval_requests_pending_action"):
        f.make_approval(db, **same)
    first.status = ApprovalStatus.REJECTED
    first.decided_by_user_id = _fm(db)
    first.decided_at = f.NOW
    db.flush()
    f.make_approval(db, **same)   # may be requested again after a rejection


def test_one_open_escalation_per_issue(db: Session) -> None:
    first = f.make_escalation(db)
    with violates(db, "uq_escalations_open_issue"):
        f.make_escalation(db, entity_id=first.entity_id)


def test_one_successful_tool_execution_per_idempotency_key(db: Session) -> None:
    run = f.make_run(db)
    failed = f.make_tool_execution(db, run_id=run.id, status=ToolExecutionStatus.FAILED)
    key = failed.idempotency_key
    f.make_tool_execution(db, run_id=run.id, idempotency_key=key, attempt=2)   # retry succeeds
    with violates(db, "uq_tool_executions_succeeded_key"):
        f.make_tool_execution(db, run_id=run.id, idempotency_key=key, attempt=3)


def test_an_external_invoice_number_is_imported_once(db: Session) -> None:
    first = f.make_invoice(db, kind="opening_balance", order_id=None, external_number="TLY/1")
    with violates(db, "uq_invoices_external_number"):
        f.make_invoice(db, kind="opening_balance", order_id=None,
                       customer_id=first.customer_id, external_number="TLY/1")
    f.make_invoice(db)              # invoices for orders have no external number: many allowed
    f.make_invoice(db)


PARTIAL_UNIQUE_INDEXES = {
    "uq_leads_open_company_product", "uq_quotes_live_per_opportunity",
    "uq_orders_replacement_per_ticket", "uq_refund_requests_live_per_ticket",
    "uq_business_policies_active_key", "uq_approval_requests_pending_action",
    "uq_escalations_open_issue", "uq_tool_executions_succeeded_key",
    "uq_invoices_external_number",
}


# --- Plain unique and foreign-key constraints with business meaning ----------------------------

def test_one_invoice_per_order(db: Session) -> None:
    first = f.make_invoice(db)
    with violates(db, "uq_invoices_order_id"):
        f.make_invoice(db, order_id=first.order_id)


def test_one_order_per_quote(db: Session) -> None:
    quote = f.make_quote(db)
    f.make_order(db, quote_id=quote.id)
    with violates(db, "uq_orders_quote_id"):
        f.make_order(db, quote_id=quote.id)
    f.make_order(db)   # orders without a quote never collide (NULLs are distinct)
    f.make_order(db)


def test_bank_payment_reference_is_unique(db: Session) -> None:
    first = f.make_payment(db)
    with violates(db, "uq_payments_payment_reference"):
        f.make_payment(db, payment_reference=first.payment_reference)


def test_payment_allocated_to_an_invoice_only_once(db: Session) -> None:
    first = f.make_allocation(db)
    with violates(db, "uq_payment_allocations_payment_id_invoice_id"):
        f.make_allocation(db, payment_id=first.payment_id, invoice_id=first.invoice_id)


def test_one_credit_note_per_refund(db: Session) -> None:
    refund = f.make_refund(db)
    f.make_credit_note(db, invoice_id=refund.invoice_id, refund_request_id=refund.id)
    with violates(db, "uq_credit_notes_refund_request_id"):
        f.make_credit_note(db, invoice_id=refund.invoice_id, refund_request_id=refund.id)


def test_gateway_idempotency_key_is_unique(db: Session) -> None:
    first = f.make_payout(db)
    with violates(db, "uq_sim_gateway_payouts_idempotency_key"):
        f.make_payout(db, idempotency_key=first.idempotency_key)


def test_idempotency_key_is_unique_per_actor(db: Session) -> None:
    f.make_run(db, idempotency_key="key-1")
    with violates(db, "uq_workflow_runs_actor_user_id_idempotency_key"):
        f.make_run(db, idempotency_key="key-1")
    other = f.user_id(db, "support.agent2@flowops.local")
    f.make_run(db, idempotency_key="key-1", actor_user_id=other)   # another user, same key: fine
    f.make_run(db)   # runs without a key never collide
    f.make_run(db)


def test_duplicate_company_name_is_rejected(db: Session) -> None:
    first = f.make_company(db)
    with violates(db, "uq_companies_normalized_name"):
        f.make_company(db, normalized_name=first.normalized_name)


def test_one_opportunity_per_lead_and_one_customer_per_company(db: Session) -> None:
    opportunity = f.make_opportunity(db)
    with violates(db, "uq_opportunities_lead_id"):
        f.make_opportunity(db, lead_id=opportunity.lead_id)
    customer = f.make_customer(db)
    with violates(db, "uq_customers_company_id"):
        f.make_customer(db, company_id=customer.company_id)


def test_step_sequence_and_audit_hash_are_unique(db: Session) -> None:
    step = f.make_step(db)
    with violates(db, "uq_workflow_steps_run_id_seq"):
        f.make_step(db, run_id=step.run_id)
    audit = f.make_audit(db)
    with violates(db, "uq_audit_logs_row_hash"):
        f.make_audit(db, row_hash=audit.row_hash)


def test_foreign_keys_reject_dangling_references(db: Session) -> None:
    with violates(db, "fk_invoices_order_id"):
        f.make_invoice(db, order_id=999_999_999, customer_id=f.make_customer(db).id)
    with violates(db, "fk_orders_source_ticket_id"):   # one of the cycle FKs added by ALTER
        f.make_replacement_order(db, source_ticket_id=999_999_999)


# --- Enumerations ------------------------------------------------------------------------------

def _enum_columns() -> list[tuple[str, str, str, list[str]]]:
    """(table, column, constraint name, allowed values) for every enum-backed column."""
    found = []
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if isinstance(column.type, SAEnum):
                found.append((table.name, column.name, f"ck_{table.name}_{column.type.name}",
                              list(column.type.enums)))
    return found


def test_every_enum_column_has_a_check_listing_exactly_its_values(db: Session) -> None:
    definitions = dict(db.execute(text(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE contype = 'c' AND connamespace = 'public'::regnamespace")).all())
    columns = _enum_columns()
    # Guards against the loop below passing vacuously (e.g. models not imported). 38 at 0001.
    assert len(columns) >= 38
    for _table, _column, constraint, values in columns:
        definition = definitions[constraint]   # KeyError here means the CHECK is missing
        listed = set(definition.split("'")[1::2])
        assert listed == set(values), f"{constraint}: database allows {listed}, code {values}"


@pytest.mark.parametrize(("table", "column", "constraint"), [
    ("users", "role", "ck_users_role"),
    ("invoices", "status", "ck_invoices_status"),
    ("refund_requests", "status", "ck_refund_requests_status"),
])
def test_unknown_enum_value_is_rejected_by_the_database(db: Session, table: str, column: str,
                                                        constraint: str) -> None:
    # The base world seeds no refunds; an UPDATE that matches zero rows would prove nothing.
    if table == "refund_requests":
        f.make_refund(db)
    assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() > 0
    # Raw SQL on purpose: the ORM would refuse the value before it reached the database, and
    # this test is about what the database does when something bypasses the ORM. The value is
    # short so it fits every varchar column and reaches the CHECK (a long value would fail the
    # length check first, with a DataError, and never exercise the constraint under test).
    with pytest.raises(IntegrityError) as caught, db.begin_nested():
        db.execute(text(f"UPDATE {table} SET {column} = 'bogus'"))
    assert caught.value.orig.diag.constraint_name == constraint  # type: ignore[union-attr]


# --- Coverage of this file itself --------------------------------------------------------------

def test_every_check_and_partial_unique_has_a_case(db: Session) -> None:
    enum_checks = {name for _t, _c, name, _v in _enum_columns()}
    in_database = set(db.execute(text(
        "SELECT conname FROM pg_constraint "
        "WHERE contype = 'c' AND connamespace = 'public'::regnamespace")).scalars())
    untested = in_database - enum_checks - {name for name, _ in CHECK_CASES}
    assert not untested, f"CHECK constraints without a violation test: {sorted(untested)}"
    stale = {name for name, _ in CHECK_CASES} - in_database
    assert not stale, f"cases for constraints that no longer exist: {sorted(stale)}"

    partial = set(db.execute(text(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
        "AND indexdef LIKE 'CREATE UNIQUE INDEX%' AND indexdef LIKE '% WHERE %'")).scalars())
    assert partial == PARTIAL_UNIQUE_INDEXES
