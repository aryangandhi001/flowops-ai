"""What every payout gateway offers, and the outcomes it can report (ADR-0007, gap P2).

``settle_refund`` calls ``payout()`` with an idempotency key; the same key must never pay twice.
Two implementations:

* ``SimulatedGateway`` (development, tests, the benchmark): pays instantly into its own table.
* ``ManualPayoutGateway`` (production): FlowOps moves no money. Finance pays the customer from
  the bank and records the bank reference (UTR) with ``record_refund_payout``; until then
  ``payout()`` reports that the refund is waiting for that.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from app.models.enums import GatewayPayoutStatus


class GatewayTimeoutError(Exception):
    """No response. The payout may or may not have happened; retry with the same key."""


class GatewayRejectedError(Exception):
    """The provider definitively refused the payout."""


class PayoutAwaitingManualError(Exception):
    """Manual mode: nobody has recorded paying this refund from the bank yet. Not a failure."""


@dataclass(frozen=True)
class PayoutResult:
    gateway_reference: str
    status: GatewayPayoutStatus
    amount: Decimal
    replayed: bool


class PayoutGateway(Protocol):
    def payout(self, *, idempotency_key: str, refund_number: str,
               amount: Decimal) -> PayoutResult: ...
