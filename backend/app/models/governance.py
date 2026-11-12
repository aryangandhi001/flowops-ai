"""Policies, policy documents (RAG), approvals and escalations.
Specification: docs/architecture/02-data-model.md §3.5."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import Role
from app.database.base import Base, CreatedAt, IdPk, Timestamps, UuidPk, Versioned, enum_column
from app.models.enums import (
    ApprovalActionType,
    ApprovalStatus,
    EscalationReason,
    EscalationStatus,
    PolicyDomain,
    TrustLevel,
)

EMBEDDING_DIM = 384


class BusinessPolicy(IdPk, CreatedAt, Base):
    """Versioned, machine-evaluated rule. Append-only: a change inserts a new version."""

    __tablename__ = "business_policies"

    policy_key: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer)
    domain: Mapped[PolicyDomain] = enum_column(PolicyDomain, "domain")
    description: Mapped[str] = mapped_column(Text)
    parameters: Mapped[dict[str, Any]]
    is_active: Mapped[bool]
    effective_from: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        UniqueConstraint("policy_key", "version"),
        # Exactly one active version per key.
        Index("uq_business_policies_active_key", "policy_key", unique=True,
              postgresql_where=text("is_active")),
    )


class PolicyDocument(IdPk, CreatedAt, Base):
    __tablename__ = "policy_documents"

    slug: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    domain: Mapped[PolicyDomain] = enum_column(PolicyDomain, "domain")
    trust_level: Mapped[TrustLevel] = enum_column(TrustLevel, "trust_level")
    content_hash: Mapped[str] = mapped_column(String(64))
    source_path: Mapped[str] = mapped_column(String(300))
    ingested_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    __table_args__ = (UniqueConstraint("slug", "version"),)


class PolicyChunk(IdPk, Base):
    __tablename__ = "policy_chunks"

    document_id: Mapped[int] = mapped_column(ForeignKey("policy_documents.id"))
    chunk_index: Mapped[int] = mapped_column(Integer)
    heading_path: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    # Full-text vector maintained by PostgreSQL itself (generated column), so it can never be
    # stale relative to `text`.
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', text)", persisted=True))
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIM))
    token_count: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index"),
        Index("ix_policy_chunks_tsv", "tsv", postgresql_using="gin"),
        # No ANN (HNSW) index: exact search over a few hundred chunks is fast and exact.
    )


class ApprovalRequest(UuidPk, Timestamps, Versioned, Base):
    """A human authorization bound to one exact action (payload hash), single-use, four-eyes."""

    __tablename__ = "approval_requests"

    action_type: Mapped[ApprovalActionType] = enum_column(ApprovalActionType, "action_type")
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[dict[str, Any]]
    payload_hash: Mapped[str] = mapped_column(String(64))
    amount: Mapped[Decimal | None]
    reason: Mapped[str] = mapped_column(Text)
    policy_refs: Mapped[list[Any]]
    required_role: Mapped[Role] = enum_column(Role, "required_role")
    status: Mapped[ApprovalStatus] = enum_column(ApprovalStatus, "status",
                                                 default=ApprovalStatus.PENDING)
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    requested_by_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id"), index=True)
    decided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[dt.datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[dt.datetime]
    executed_at: Mapped[dt.datetime | None]
    executed_tool_execution_id: Mapped[int | None] = mapped_column(
        ForeignKey("tool_executions.id"))

    __table_args__ = (
        CheckConstraint("payload_hash ~ '^[0-9a-f]{64}$'", name="payload_hash_sha256"),
        # Four-eyes rule at the database level. NULL decider (undecided) passes, as intended.
        CheckConstraint("decided_by_user_id <> requested_by_user_id", name="not_self_approved"),
        CheckConstraint(
            "status NOT IN ('approved', 'rejected', 'executed') "
            "OR (decided_by_user_id IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_has_decider"),
        CheckConstraint("status <> 'executed' OR executed_at IS NOT NULL",
                        name="executed_has_timestamp"),
        CheckConstraint("amount IS NULL OR amount > 0", name="amount_positive"),
        # Retries reuse the pending request instead of creating duplicates for approvers.
        Index("uq_approval_requests_pending_action", "action_type", "entity_type", "entity_id",
              "payload_hash", unique=True, postgresql_where=text("status = 'pending'")),
        Index("ix_approval_requests_status_role", "status", "required_role"),
        Index("ix_approval_requests_entity", "entity_type", "entity_id"),
    )


class Escalation(IdPk, Timestamps, Base):
    """Hand-off of a decision the system declined to make. A measurable state, not a sentence."""

    __tablename__ = "escalations"

    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id"), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))   # int ids or UUIDs, as text
    reason_code: Mapped[EscalationReason] = enum_column(EscalationReason, "reason_code")
    details: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    assigned_role: Mapped[Role] = enum_column(Role, "assigned_role")
    status: Mapped[EscalationStatus] = enum_column(EscalationStatus, "status",
                                                   default=EscalationStatus.OPEN)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[dt.datetime | None]
    resolution_note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("status <> 'resolved' OR (resolved_by IS NOT NULL "
                        "AND resolved_at IS NOT NULL)", name="resolved_has_resolver"),
        Index("uq_escalations_open_issue", "entity_type", "entity_id", "reason_code",
              unique=True, postgresql_where=text("status = 'open'")),
    )
