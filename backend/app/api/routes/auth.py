"""Development authentication and identity.

``POST /auth/dev-token`` issues a token for a seeded user **without a password**. It exists so the
dashboard and tests can act as different roles. It is not production authentication and returns
404 when ``FLOWOPS_ENV=prod``, as if it did not exist.
"""

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.core.clock import SystemClock
from app.core.errors import NotFoundError
from app.core.security import ROLE_PERMISSIONS, create_access_token
from app.models import User
from app.schemas.auth import DevTokenRequest, TokenResponse, UserRead

router = APIRouter(tags=["auth"])


def _user_read(user: User) -> UserRead:
    return UserRead(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                    permissions=sorted(p.value for p in ROLE_PERMISSIONS[user.role]))


@router.post("/auth/dev-token", response_model=TokenResponse)
def issue_dev_token(body: DevTokenRequest, session: SessionDep, settings: SettingsDep
                    ) -> TokenResponse:
    if settings.env == "prod":
        raise NotFoundError("not found")
    user = session.scalars(select(User).where(User.email == body.email.lower())).one_or_none()
    if user is None or not user.is_active:
        raise NotFoundError("no active user with that email")
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                # Token lifetimes are security time: always the real clock, even
                                # when the business clock is frozen (FLOWOPS_FROZEN_NOW), because
                                # the JWT library checks expiry against real time.
                                settings=settings, clock=SystemClock())
    return TokenResponse(access_token=token, user=_user_read(user))


@router.get("/me", response_model=UserRead)
def me(user: CurrentUser) -> UserRead:
    return _user_read(user)
