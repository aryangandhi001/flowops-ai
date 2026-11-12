"""Declarative base, naming convention and shared column helpers.

The naming convention gives every constraint and index a predictable name. That matters for:
- Alembic, which needs names to alter or drop constraints in later migrations;
- tests, which assert *which* constraint rejected a write (``diag.constraint_name``), so a
  test cannot pass because some unrelated constraint happened to fire;
- error messages and logs, which become readable.
"""

import datetime as dt
import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Identity,
    Integer,
    MetaData,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}

Money = Numeric(14, 2)           # amounts in INR, 2 dp
Percent = Numeric(5, 2)          # 0.00 to 100.00
Rate = Numeric(5, 4)             # 0.0000 to 1.0000 (e.g. GST 0.1800)
UsdCost = Numeric(12, 6)         # LLM cost estimates, sub-cent precision


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {  # noqa: RUF012 (SQLAlchemy declarative hook, read once)
        Decimal: Money,
        dt.datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        uuid.UUID: UUID(as_uuid=True),
    }


def enum_column(enum_cls: type[StrEnum], name: str, **kwargs: Any) -> Any:
    """A VARCHAR column restricted by a named CHECK constraint to the enum's *values*.

    Native PostgreSQL ENUM types are avoided because values cannot be removed or renamed easily
    in migrations; a CHECK constraint gives the same integrity with simpler evolution (ADR text in
    docs/architecture/02-data-model.md §1).
    """
    return mapped_column(
        SAEnum(
            enum_cls,
            native_enum=False,
            create_constraint=True,
            name=name,
            length=max(len(m.value) for m in enum_cls),
            values_callable=lambda e: [m.value for m in e],
            validate_strings=True,
        ),
        **kwargs,
    )


def business_number(prefix: str, sequence: str) -> Any:
    """Human-readable identifier (e.g. ``INV-1001``) assigned by the database on insert.

    Generated server-side from a per-table sequence (created in the migration, starting at 1001),
    so it cannot be forgotten or collide under concurrency. Seed data may insert explicit values;
    the seed loader then advances the sequence past them.
    """
    return mapped_column(
        String(20),
        unique=True,
        nullable=False,
        server_default=text(f"'{prefix}-' || nextval('{sequence}')"),
    )


class IdPk:
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)


class UuidPk:
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )


class CreatedAt:
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now(), nullable=False)


class Timestamps(CreatedAt):
    updated_at: Mapped[dt.datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Versioned:
    """Optimistic locking: every UPDATE includes ``WHERE version = <loaded version>``.

    If another transaction changed the row first, zero rows match and SQLAlchemy raises
    ``StaleDataError`` instead of silently overwriting the other writer's change (a lost update).
    """

    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.__table__.c.version}  # type: ignore[attr-defined]
