"""Manual payout mode (gap P2, owner's decision 2026-11-22): FlowOps moves no money.

Finance pays the customer from the company's bank account and records the bank reference (UTR)
with ``record_refund_payout``. ``settle_refund`` (from a workflow, the API or the reconciler)
asks this gateway whether that has happened:

* a recorded payout for the refund with the same amount: its UTR is the reference, and the refund
  is completed exactly as with any other provider;
* a recorded payout with a different amount: refused (it must never be "corrected" silently);
* nothing recorded yet: ``PayoutAwaitingManualError``. The refund stays in ``processing`` and
  appears in Finance under "Payouts to make".
"""

from decimal import Decimal

from sqlalchemy import Connection, Engine, select
from sqlalchemy.orm import Session

from app.gateway.base import (
    GatewayRejectedError,
    PayoutAwaitingManualError,
    PayoutResult,
)
from app.models import RefundPayout, RefundRequest
from app.models.enums import GatewayPayoutStatus


class ManualPayoutGateway:
    manual = True

    def __init__(self, engine: Engine | Connection) -> None:
        self.engine = engine        # a Connection in tests, to read the test's own transaction

    def payout(self, *, idempotency_key: str, refund_number: str,
               amount: Decimal) -> PayoutResult:
        with Session(self.engine) as session:
            recorded = session.execute(
                select(RefundPayout.reference, RefundPayout.amount)
                .join(RefundRequest, RefundPayout.refund_request_id == RefundRequest.id)
                .where(RefundRequest.refund_number == refund_number)).first()
        if recorded is None:
            raise PayoutAwaitingManualError(f"refund {refund_number} waits for finance to pay it "
                                            "from the bank and record the bank reference")
        reference, paid = recorded
        if paid != amount:
            raise GatewayRejectedError(f"recorded payout {paid} differs from the refund {amount}")
        return PayoutResult(reference, GatewayPayoutStatus.SUCCEEDED, paid, replayed=True)
