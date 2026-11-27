"""The payout gateway the API and the worker use, from ``FLOWOPS_PAYOUT_MODE``. The benchmark
harness builds ``SimulatedGateway`` itself (``evaluation/runner.py``) and never comes here."""

from sqlalchemy import Engine

from app.core.config import Settings
from app.gateway.base import PayoutGateway
from app.gateway.manual import ManualPayoutGateway
from app.gateway.simulated import SimulatedGateway


def build_gateway(settings: Settings, engine: Engine) -> PayoutGateway:
    if settings.payout_mode == "manual":
        return ManualPayoutGateway(engine)
    return SimulatedGateway(engine)
