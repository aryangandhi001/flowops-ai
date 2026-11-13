"""Lead intake (Phase 3 required test #1): exact and fuzzy duplicates create no duplicate record."""

import datetime as dt
from typing import Any

import factories as f
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.models import Company, Lead, User
from app.models.enums import ToolExecutionStatus
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

S = ToolExecutionStatus


@pytest.fixture
def call(db: Session) -> Any:
    executor = ToolExecutor(default_registry(),
                            clock=FrozenClock(dt.datetime(2026, 10, 20, tzinfo=dt.UTC)))
    rep = db.scalar(select(User).where(User.email == "sales.rep1@flowops.local"))
    assert rep is not None
    policies = load_active_policies(db)

    def _call(**args: Any) -> Any:
        run = f.make_run(db, actor_user_id=rep.id)
        db.commit()
        return executor.execute(db, tool="create_lead", args=args, actor=rep, run_id=run.id,
                                policies=policies)
    return _call


def _counts(db: Session) -> tuple[int, int]:
    return (db.scalar(select(func.count()).select_from(Company)) or 0,
            db.scalar(select(func.count()).select_from(Lead)) or 0)


def test_new_company_and_lead(call: Any, db: Session) -> None:
    out = call(company_name="Zenith Analytics Pvt. Ltd.", company_domain="Zenith.example",
               product_sku="FS-ENT", quantity=10, contact_email="Ravi@zenith.example")
    assert out.succeeded and out.result["company_created"] is True
    company = db.get_one(Company, out.result["company_id"])
    assert company.normalized_name == "zenith analytics" and company.domain == "zenith.example"


def test_exact_duplicate_open_lead_is_refused(call: Any, db: Session) -> None:
    before = _counts(db)
    out = call(company_name="Tarang Media LLP", product_sku="FS-ENT", quantity=25)  # seeded lead
    assert out.status == S.FAILED and out.error_code == "DUPLICATE_RECORD"
    assert _counts(db) == before


def test_same_company_spelled_differently_is_reused(call: Any, db: Session) -> None:
    companies_before, leads_before = _counts(db)
    out = call(company_name="ABC TECHNOLOGIES PRIVATE LIMITED", product_sku="FS-STD")
    assert out.succeeded and out.result["company_created"] is False
    assert _counts(db) == (companies_before, leads_before + 1)


def test_look_alike_company_is_held_for_a_human(call: Any, db: Session) -> None:
    before = _counts(db)
    out = call(company_name="ABC Tech", product_sku="FS-STD")
    assert out.status == S.FAILED and out.error_code == "POSSIBLE_DUPLICATE"
    assert _counts(db) == before                      # nothing created


def test_confirmed_new_company_is_created(call: Any, db: Session) -> None:
    out = call(company_name="ABC Tech", product_sku="FS-STD", confirm_new_company=True)
    assert out.succeeded and out.result["company_created"] is True


def test_unrelated_similar_word_is_not_a_duplicate(call: Any) -> None:
    # A name with no similar company passes straight through.
    out = call(company_name="Qwerty Systems", product_sku="FS-STD")
    assert out.succeeded
