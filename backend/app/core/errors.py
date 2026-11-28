"""Domain error hierarchy.

Every error the application raises on purpose carries a stable machine-readable ``code`` and
the HTTP status the API layer should use. Services raise these; only ``api/errors.py`` turns
them into HTTP responses (RFC 9457 problem+json), so business code never imports FastAPI.
"""

from typing import Any, ClassVar


class FlowOpsError(Exception):
    code: ClassVar[str] = "INTERNAL_ERROR"
    http_status: ClassVar[int] = 500
    title: ClassVar[str] = "Internal error"

    def __init__(self, detail: str, *, extra: dict[str, Any] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extra = extra or {}


class ValidationFailedError(FlowOpsError):
    code = "VALIDATION_ERROR"
    http_status = 400
    title = "Validation failed"


class UnauthenticatedError(FlowOpsError):
    code = "UNAUTHENTICATED"
    http_status = 401
    title = "Authentication required"


class ForbiddenError(FlowOpsError):
    code = "FORBIDDEN"
    http_status = 403
    title = "Forbidden"


class PasswordChangeRequiredError(ForbiddenError):
    code = "PASSWORD_CHANGE_REQUIRED"
    title = "Choose a new password before continuing"


class MfaSetupRequiredError(ForbiddenError):
    code = "MFA_SETUP_REQUIRED"
    title = "Set up two-step sign-in before continuing"


class ForbiddenRoleError(ForbiddenError):
    code = "FORBIDDEN_ROLE"
    title = "Role lacks the permission for this decision"


class SelfApprovalForbiddenError(ForbiddenError):
    code = "SELF_APPROVAL_FORBIDDEN"
    title = "Requester cannot approve their own request"


class NotFoundError(FlowOpsError):
    code = "NOT_FOUND"
    http_status = 404
    title = "Not found"


class ConflictError(FlowOpsError):
    code = "CONFLICT"
    http_status = 409
    title = "Conflict"


class VersionConflictError(ConflictError):
    code = "VERSION_CONFLICT"
    title = "The resource was modified concurrently"


class InvalidStateTransitionError(ConflictError):
    code = "INVALID_STATE_TRANSITION"
    title = "Invalid state transition"


class DuplicateRecordError(ConflictError):
    code = "DUPLICATE_RECORD"
    title = "An equivalent record already exists"


class PossibleDuplicateError(ConflictError):
    code = "POSSIBLE_DUPLICATE"
    title = "A similar record exists; a human must decide"


class ApprovalExpiredError(FlowOpsError):
    code = "APPROVAL_EXPIRED"
    http_status = 410
    title = "Approval request expired"


class PolicyDeniedError(FlowOpsError):
    code = "POLICY_DENIED"
    http_status = 422
    title = "Denied by business policy"


class IdempotencyKeyReusedError(FlowOpsError):
    code = "IDEMPOTENCY_KEY_REUSED"
    http_status = 422
    title = "Idempotency key reused with a different request"


class DependencyUnavailableError(FlowOpsError):
    code = "DEPENDENCY_UNAVAILABLE"
    http_status = 503
    title = "A required dependency is unavailable"
