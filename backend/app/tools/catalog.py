"""The default tool registry. Tools are added here as their domains are implemented."""

from app.tools.common_tools import ESCALATE_CASE
from app.tools.credit_note_tools import ISSUE_CREDIT_NOTE
from app.tools.lead_tools import CREATE_LEAD
from app.tools.logistics_tools import CANCEL_ORDER, MARK_ORDER_DELIVERED, MARK_ORDER_SHIPPED
from app.tools.order_tools import ACCEPT_QUOTE, GENERATE_INVOICE
from app.tools.payment_tools import ALLOCATE_PAYMENT, FLAG_PAYMENT, RECORD_PAYMENT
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
