"""Simulated payout gateway (ADR-0007): an *external* system we cannot share a transaction with.

It writes to ``sim_gateway_payouts`` on its **own connection and transaction**, and the table has
no foreign keys to our data, so it behaves like a real provider: once it has paid, rolling back
our transaction does not undo the payout. Every call carries an idempotency key; a repeated key
returns the original payout instead of paying again. That is what makes "retry after a crash"
safe.

Fault switches let tests reproduce the hard cases: a definitive failure, and "paid, but the
response was lost" (the caller sees a timeout although the payout was committed).
"""

import secrets
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import SimGatewayPayout
from app.models.enums import GatewayPayoutStatus


class GatewayTimeoutError(Exception):
    """No response. The payout may or may not have happened; retry with the same key."""


class GatewayRejectedError(Exception):
    """The provider definitively refused the payout."""


@dataclass(frozen=True)
class PayoutResult:
    gateway_reference: str
    status: GatewayPayoutStatus
    amount: Decimal
    replayed: bool


class SimulatedGateway:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.reject_next = False
        self.lose_response_next = False   # commit the payout, then raise a timeout
        self.calls = 0

    def payout(self, *, idempotency_key: str, refund_number: str, amount: Decimal) -> PayoutResult:
        self.calls += 1
        with Session(self.engine) as session, session.begin():
            existing = session.scalar(select(SimGatewayPayout).where(
                SimGatewayPayout.idempotency_key == idempotency_key))
            if existing is not None:
                if existing.amount != amount:
                    raise GatewayRejectedError("idempotency key reused with a different amount")
                return PayoutResult(existing.gateway_reference, existing.status, existing.amount,
                                    replayed=True)
            if self.reject_next:
                self.reject_next = False
                raise GatewayRejectedError("payout rejected by provider")
            payout = SimGatewayPayout(
                idempotency_key=idempotency_key, refund_number=refund_number, amount=amount,
                status=GatewayPayoutStatus.SUCCEEDED,
                gateway_reference=f"SIMPAY-{secrets.token_hex(6).upper()}")
            session.add(payout)
            try:
                session.flush()
            except IntegrityError:          # a concurrent call with the same key won the race
                session.rollback()
                return self.payout(idempotency_key=idempotency_key, refund_number=refund_number,
                                   amount=amount)
            result = PayoutResult(payout.gateway_reference, payout.status, amount, replayed=False)
        if self.lose_response_next:
            self.lose_response_next = False
            raise GatewayTimeoutError("no response from gateway (payout was committed)")
        return result
