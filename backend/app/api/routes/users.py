"""Admin user management (permission ``user.manage``; admins only).

Accounts are created with a temporary password that the user must change at first sign-in.
Deactivation and password resets revoke the user's tokens at once. Every change is written to the
audit chain by ``app/services/identity/accounts.py``. Passwords are never returned.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import SessionDep, SettingsDep, require_permission
from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.security import STAFF_ROLES, Permission
from app.models import User
from app.schemas.auth import (
    AdminUserRow,
    CreateUserRequest,
    ResetPasswordRequest,
    UpdateUserRequest,
)
from app.services.identity import accounts, mfa

router = APIRouter(tags=["admin: users"], prefix="/admin/users")
Admin = Annotated[User, Depends(require_permission(Permission.USER_MANAGE))]


def _row(user: User, settings: Settings) -> AdminUserRow:
    return AdminUserRow(
        id=user.id, email=user.email, display_name=user.display_name, role=user.role,
        is_active=user.is_active, has_password=user.password_hash is not None,
        must_change_password=user.must_change_password, locked_until=user.locked_until,
        last_login_at=user.last_login_at, password_changed_at=user.password_changed_at,
        created_at=user.created_at, mfa_enabled=mfa.is_enabled(user),
        mfa_required=mfa.is_required(user, settings))


@router.get("", response_model=list[AdminUserRow])
def list_users(session: SessionDep, settings: SettingsDep,
               admin: Admin) -> list[AdminUserRow]:
    users = session.scalars(select(User).where(User.role.in_(STAFF_ROLES)).order_by(User.email))
    return [_row(u, settings) for u in users]


@router.post("", response_model=AdminUserRow, status_code=201)
def create_user(body: CreateUserRequest, session: SessionDep, settings: SettingsDep,
                admin: Admin) -> AdminUserRow:
    user = accounts.create_user(session, actor=admin, email=body.email,
                                display_name=body.display_name, role=body.role,
                                password=body.temporary_password, clock=SystemClock())
    return _row(user, settings)


@router.patch("/{user_id}", response_model=AdminUserRow)
def update_user(user_id: int, body: UpdateUserRequest, session: SessionDep,
                settings: SettingsDep, admin: Admin) -> AdminUserRow:
    user = accounts.update_user(session, actor=admin, user_id=user_id,
                                clock=SystemClock(), role=body.role, is_active=body.is_active,
                                display_name=body.display_name)
    return _row(user, settings)


@router.post("/{user_id}/reset-password", response_model=AdminUserRow)
def reset_password(user_id: int, body: ResetPasswordRequest, session: SessionDep,
                   settings: SettingsDep, admin: Admin) -> AdminUserRow:
    user = accounts.reset_password(session, actor=admin, user_id=user_id,
                                   new_password=body.temporary_password, clock=SystemClock())
    return _row(user, settings)


@router.post("/{user_id}/unlock", response_model=AdminUserRow)
def unlock_user(user_id: int, session: SessionDep, settings: SettingsDep,
                admin: Admin) -> AdminUserRow:
    return _row(accounts.unlock(session, actor=admin, user_id=user_id,
                                clock=SystemClock()), settings)


@router.post("/{user_id}/reset-mfa", response_model=AdminUserRow)
def reset_mfa(user_id: int, session: SessionDep, settings: SettingsDep,
              admin: Admin) -> AdminUserRow:
    """Lost phone: clear the user's two-step sign-in. They are signed out everywhere and set it
    up again at next sign-in if their role requires it."""
    return _row(mfa.admin_reset(session, actor=admin, user_id=user_id, clock=SystemClock()),
                settings)
