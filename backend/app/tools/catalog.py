"""Tool registries.

* ``default_registry``: the workflow tools. Configs A, B and C, the worker and the benchmark use
  it; Config B's prompt lists every tool in it, so it changes only with a benchmark-aware decision.
* ``direct_action_registry``: the workflow tools plus human-only tools (the escalation queue and
  master data: products, companies, contacts, customers, imports; recording refund payouts made
  from the bank; shipping and delivering orders), for the API's direct actions. Same
  ToolExecutor guarantees, never visible to a model.
* ``intake_registry``: only ``record_enquiry``, for the public website form.
* ``worker_registry``: the workflow tools plus ``prepare_enquiry``, for the outbox handlers.
"""

from app.tools.common_tools import ESCALATE_CASE
from app.tools.credit_note_tools import ISSUE_CREDIT_NOTE
from app.tools.enquiry_tools import (
    DECIDE_ENQUIRY,
    ERASE_ENQUIRY,
    PREPARE_ENQUIRY,
    RECORD_ENQUIRY,
)
from app.tools.escalation_tools import ACKNOWLEDGE_ESCALATION, RESOLVE_ESCALATION
from app.tools.fulfilment_tools import FULFILMENT_TOOLS
from app.tools.lead_tools import CREATE_LEAD
from app.tools.logistics_tools import CANCEL_ORDER, MARK_ORDER_DELIVERED, MARK_ORDER_SHIPPED
from app.tools.master_data_tools import MASTER_DATA_TOOLS
from app.tools.order_tools import ACCEPT_QUOTE, GENERATE_INVOICE
from app.tools.payment_tools import ALLOCATE_PAYMENT, FLAG_PAYMENT, RECORD_PAYMENT
from app.tools.payout_tools import PAYOUT_TOOLS
from app.tools.quote_tools import CREATE_OPPORTUNITY, CREATE_QUOTE, ISSUE_QUOTE, QUALIFY_LEAD
from app.tools.reconciliation_tools import RECONCILE_INVOICE
from app.tools.refund_tools import (
    PROCESS_REFUND,
    REJECT_REFUND,
    REQUEST_REFUND,
    SETTLE_REFUND,
)
from app.tools.registry import ToolRegistry
from app.tools.ticket_tools import (
    CLASSIFY_TICKET,
    CREATE_REPLACEMENT_ORDER,
    CREATE_TICKET,
    RESOLVE_TICKET,
)


def default_registry() -> ToolRegistry:
    return ToolRegistry.of([
        ESCALATE_CASE, CREATE_LEAD, QUALIFY_LEAD, CREATE_OPPORTUNITY, CREATE_QUOTE,
        ISSUE_QUOTE, ACCEPT_QUOTE, GENERATE_INVOICE, REQUEST_REFUND, PROCESS_REFUND,
        SETTLE_REFUND, RECORD_PAYMENT, ALLOCATE_PAYMENT, FLAG_PAYMENT, CREATE_TICKET,
        CLASSIFY_TICKET, CREATE_REPLACEMENT_ORDER, RESOLVE_TICKET, MARK_ORDER_SHIPPED,
        MARK_ORDER_DELIVERED, CANCEL_ORDER, ISSUE_CREDIT_NOTE, REJECT_REFUND,
        RECONCILE_INVOICE,
    ])


HUMAN_ONLY_TOOLS = (ACKNOWLEDGE_ESCALATION, RESOLVE_ESCALATION, *MASTER_DATA_TOOLS, *PAYOUT_TOOLS,
                    *FULFILMENT_TOOLS, DECIDE_ENQUIRY, ERASE_ENQUIRY)


def direct_action_registry() -> ToolRegistry:
    registry = default_registry()
    for spec in HUMAN_ONLY_TOOLS:
        registry.register(spec)
    return registry


def intake_registry() -> ToolRegistry:
    return ToolRegistry.of([RECORD_ENQUIRY])


def worker_registry() -> ToolRegistry:
    registry = default_registry()
    registry.register(PREPARE_ENQUIRY)
    return registry
