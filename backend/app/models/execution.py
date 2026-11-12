"""Workflow runs, steps, tool executions, LLM calls, the outbox and the audit log.
Specification: docs/architecture/02-data-model.md §3.6. Together these form the execution trace
that the dashboard renders and the benchmark grades."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import (
    Base,
    CreatedAt,
    IdPk,
    Timestamps,
    UsdCost,
    UuidPk,
    Versioned,
    enum_column,
)
from app.models.enums import (
    ActorType,
    AuditOutcome,
    EventStatus,
    LlmCallStatus,
    LlmPurpose,
    RunChannel,
    RunStatus,
    StepStatus,
    SystemConfig,
    ToolExecutionStatus,
    WorkflowType,
)

_SHA256 = "~ '^[0-9a-f]{64}$'"


class WorkflowRun(UuidPk, Timestamps, Versioned, Base):
    __tablename__ = "workflow_runs"

    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    system_config: Mapped[SystemConfig] = enum_column(SystemConfig, "system_config")
    channel: Mapped[RunChannel] = enum_column(RunChannel, "channel")
    request_text: Mapped[str] = mapped_column(Text)
    request_payload: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    workflow_type: Mapped[WorkflowType | None] = enum_column(WorkflowType, "workflow_type")
    intent: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[RunStatus] = enum_column(RunStatus, "status", default=RunStatus.RECEIVED)
    current_node: Mapped[str | None] = mapped_column(String(60))
    outcome: Mapped[dict[str, Any] | None]
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_detail: Mapped[str | None] = mapped_column(Text)
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id"), index=True)
    # Cycle: workflow_runs → domain_events → tool_executions → workflow_runs (use_alter breaks it)
    trigger_event_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("domain_events.id", use_alter=True))
    started_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[dt.datetime | None]
    llm_input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    llm_output_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    llm_cost_usd: Mapped[Decimal] = mapped_column(UsdCost, server_default=text("0"))

    __table_args__ = (
        CheckConstraint(f"request_hash {_SHA256}", name="request_hash_sha256"),
        CheckConstraint("char_length(request_text) <= 4000", name="request_text_length"),
        CheckConstraint("finished_at IS NULL OR finished_at >= started_at",
                        name="finished_after_started"),
        CheckConstraint(
            "status NOT IN ('completed', 'needs_clarification', 'escalated', 'rejected', "
            "'failed', 'cancelled') OR finished_at IS NOT NULL",
            name="terminal_has_finished_at"),
        # Request-level idempotency, scoped per actor. NULL keys never collide.
        UniqueConstraint("actor_user_id", "idempotency_key"),
        Index("ix_workflow_runs_status", "status"),
        Index("ix_workflow_runs_created_at", "created_at"),
    )


class WorkflowStep(IdPk, Base):
    __tablename__ = "workflow_steps"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_runs.id"))
    seq: Mapped[int] = mapped_column(Integer)
    node: Mapped[str] = mapped_column(String(60))
    status: Mapped[StepStatus] = enum_column(StepStatus, "status")
    attempt: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    # Observable facts only (what was extracted/found/decided), never model reasoning.
    input_summary: Mapped[dict[str, Any] | None]
    output_summary: Mapped[dict[str, Any] | None]
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_detail: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[dt.datetime | None]
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("run_id", "seq"),
        CheckConstraint("attempt >= 1", name="attempt_positive"),
    )


class ToolExecution(IdPk, Base):
    """Every attempted tool call, successful or not: primary benchmark evidence."""

    __tablename__ = "tool_executions"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    step_id: Mapped[int | None] = mapped_column(ForeignKey("workflow_steps.id"))
    tool_name: Mapped[str] = mapped_column(String(60))
    tool_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    args_redacted: Mapped[dict[str, Any]]
    args_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[ToolExecutionStatus] = enum_column(ToolExecutionStatus, "status")
    policy_decision: Mapped[dict[str, Any] | None]
    # Cycle with approval_requests.executed_tool_execution_id (use_alter breaks it)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approval_requests.id", use_alter=True))
    result: Mapped[dict[str, Any] | None]
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_detail: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    started_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[dt.datetime | None]
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint(f"args_hash {_SHA256}", name="args_hash_sha256"),
        CheckConstraint("attempt >= 1", name="attempt_positive"),
        # Operation-level idempotency: one *successful* execution per key; failed attempts
        # remain as separate rows so retries stay visible in the trace.
        Index("uq_tool_executions_succeeded_key", "idempotency_key", unique=True,
              postgresql_where=text("status = 'succeeded'")),
        Index("ix_tool_executions_tool_status", "tool_name", "status"),
    )


class LlmCall(IdPk, CreatedAt, Base):
    """Cost/latency/reliability evidence per model call. Raw prompts are not stored (PII)."""

    __tablename__ = "llm_calls"

    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    step_id: Mapped[int | None] = mapped_column(ForeignKey("workflow_steps.id"))
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(100))
    purpose: Mapped[LlmPurpose] = enum_column(LlmPurpose, "purpose")
    prompt_version: Mapped[str] = mapped_column(String(40))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    latency_ms: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(UsdCost, server_default=text("0"))
    status: Mapped[LlmCallStatus] = enum_column(LlmCallStatus, "status")
    attempt: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    request_hash: Mapped[str] = mapped_column(String(64))
    output_json: Mapped[dict[str, Any] | None]
    error_detail: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0 AND cache_read_tokens >= 0",
                        name="tokens_nonnegative"),
        CheckConstraint("latency_ms >= 0", name="latency_nonnegative"),
    )


class DomainEvent(IdPk, CreatedAt, Base):
    """Transactional outbox row, written in the same transaction as the business change."""

    __tablename__ = "domain_events"

    event_type: Mapped[str] = mapped_column(String(60))
    aggregate_type: Mapped[str] = mapped_column(String(40))
    aggregate_id: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[dict[str, Any]]
    status: Mapped[EventStatus] = enum_column(EventStatus, "status", default=EventStatus.PENDING)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    available_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text)
    causation_tool_execution_id: Mapped[int | None] = mapped_column(
        ForeignKey("tool_executions.id"))
    processed_at: Mapped[dt.datetime | None]

    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_nonnegative"),
        CheckConstraint("status <> 'processed' OR processed_at IS NOT NULL",
                        name="processed_has_timestamp"),
        Index("ix_domain_events_claim", "status", "available_at"),
    )


class AuditLog(Base):
    """Append-only, hash-chained. A trigger rejects UPDATE/DELETE and the application role has
    only SELECT and INSERT privileges on this table (both created in the migration)."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    actor_type: Mapped[ActorType] = enum_column(ActorType, "actor_type")
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    tool_execution_id: Mapped[int | None] = mapped_column(
        ForeignKey("tool_executions.id"), index=True)
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    changes: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    policy_passed: Mapped[bool | None]
    policy_refs: Mapped[list[Any] | None]
    approval_required: Mapped[bool | None]
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approval_requests.id"))
    outcome: Mapped[AuditOutcome] = enum_column(AuditOutcome, "outcome")
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    row_hash: Mapped[str] = mapped_column(String(64), unique=True)

    __table_args__ = (
        CheckConstraint(f"row_hash {_SHA256}", name="row_hash_sha256"),
        CheckConstraint(f"prev_hash IS NULL OR prev_hash {_SHA256}", name="prev_hash_sha256"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_occurred_at", "occurred_at"),
    )
