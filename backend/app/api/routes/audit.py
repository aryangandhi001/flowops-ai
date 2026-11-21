"""Audit log verification (docs/architecture/04-api-contracts.md §2.5)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import SessionDep, require_permission
from app.audit.chain import verify_chain
from app.core.security import Permission
from app.models import User
from app.schemas.views import ChainReport

router = APIRouter(tags=["audit"])
Auditor = Annotated[User, Depends(require_permission(Permission.AUDIT_READ))]


@router.get("/audit-logs/verify", response_model=ChainReport)
def verify(session: SessionDep, _user: Auditor) -> dict[str, Any]:
    report = verify_chain(session)
    return {"valid": report.ok, "rows_checked": report.rows_checked,
            "first_bad_id": report.first_broken_id, "reason": report.reason}
