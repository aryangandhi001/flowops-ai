"""Users: human actors and the single ``system`` principal used by event handlers."""

from sqlalchemy import CheckConstraint, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import Role
from app.database.base import Base, IdPk, Timestamps, enum_column


class User(IdPk, Timestamps, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[Role] = enum_column(Role, "role")
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())

    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)
