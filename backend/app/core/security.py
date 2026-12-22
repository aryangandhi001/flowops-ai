"""Roles, permissions and access tokens.

The role → permission table is the code form of the matrix in
``docs/architecture/05-security-approvals.md §2``. A test parses that document and fails if the
two disagree, so documentation and enforcement cannot drift apart silently.

Authorization reads the user's role from the **database** on every request. The role claim in a
token is informational only, so a demoted user loses permissions immediately, without waiting
for their token to expire.
"""

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Any

import jwt

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import UnauthenticatedError


class Role(StrEnum):
    SALES_REP = "sales_rep"
    SALES_MANAGER = "sales_manager"
    SUPPORT_AGENT = "support_agent"
    FINANCE_ANALYST = "finance_analyst"
    FINANCE_MANAGER = "finance_manager"
    ADMIN = "admin"
    SYSTEM = "system"
    GUEST = "guest"            # a visitor of a public demo (app/demo); never assignable


# People who work here: an account can be given one of these, and a case can be routed to one.
STAFF_ROLES = frozenset({Role.SALES_REP, Role.SALES_MANAGER, Role.SUPPORT_AGENT,
                         Role.FINANCE_ANALYST, Role.FINANCE_MANAGER, Role.ADMIN})


class Permission(StrEnum):
    SALES_READ = "sales.read"
    LEAD_CREATE = "lead.create"
    LEAD_QUALIFY = "lead.qualify"
    OPPORTUNITY_CREATE = "opportunity.create"
    QUOTE_CREATE = "quote.create"
    QUOTE_ACCEPT = "quote.accept"
    QUOTE_DISCOUNT_APPROVE = "quote.discount.approve"
    ORDERS_READ = "orders.read"
    ORDER_CANCEL = "order.cancel"
    SUPPORT_READ = "support.read"
    TICKET_CREATE = "ticket.create"
    TICKET_UPDATE = "ticket.update"
    TICKET_RESOLVE = "ticket.resolve"
    REPLACEMENT_CREATE = "replacement.create"
    REFUND_REQUEST = "refund.request"
    REFUND_PROCESS = "refund.process"
    REFUND_APPROVE = "refund.approve"
    FINANCE_READ = "finance.read"
    INVOICE_GENERATE = "invoice.generate"
    PAYMENT_RECORD = "payment.record"
    PAYMENT_ALLOCATE = "payment.allocate"
    PAYMENT_FLAG = "payment.flag"
    INVOICE_RECONCILE = "invoice.reconcile"
    CREDIT_NOTE_ISSUE = "credit_note.issue"
    CREDIT_NOTE_APPROVE = "credit_note.approve"
    LOGISTICS_SIMULATE = "logistics.simulate"
    ORDER_FULFIL = "order.fulfil"            # record shipped / delivered (Phase 12)
    ESCALATION_CREATE = "escalation.create"
    ESCALATION_ACKNOWLEDGE = "escalation.acknowledge"
    ESCALATION_RESOLVE = "escalation.resolve"
    CATALOG_MANAGE = "catalog.manage"
    CUSTOMER_MANAGE = "customer.manage"
    CUSTOMER_CREDIT = "customer.credit"
    ENQUIRY_CAPTURE = "enquiry.capture"      # store a website enquiry, draft its quote (system)
    ENQUIRY_READ = "enquiry.read"
    ENQUIRY_DECIDE = "enquiry.decide"        # settle an enquiry the system held for a person
    AUDIT_READ = "audit.read"
    POLICY_MANAGE = "policy.manage"
    USER_MANAGE = "user.manage"


P = Permission

_SALES_REP = {
    P.SALES_READ, P.LEAD_CREATE, P.LEAD_QUALIFY, P.OPPORTUNITY_CREATE, P.QUOTE_CREATE,
    P.QUOTE_ACCEPT, P.ORDERS_READ, P.SUPPORT_READ, P.ESCALATION_CREATE, P.ESCALATION_ACKNOWLEDGE,
    P.CUSTOMER_MANAGE, P.ENQUIRY_READ, P.ENQUIRY_DECIDE,
}
_FINANCE_ANALYST = {
    P.SALES_READ, P.ORDERS_READ, P.SUPPORT_READ, P.REFUND_REQUEST, P.REFUND_PROCESS,
    P.FINANCE_READ, P.INVOICE_GENERATE, P.PAYMENT_RECORD, P.PAYMENT_ALLOCATE, P.PAYMENT_FLAG,
    P.INVOICE_RECONCILE, P.CREDIT_NOTE_ISSUE, P.ESCALATION_CREATE, P.ESCALATION_ACKNOWLEDGE,
    P.CUSTOMER_MANAGE,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.SALES_REP: frozenset(_SALES_REP),
    Role.SALES_MANAGER: frozenset(
        _SALES_REP
        | {P.QUOTE_DISCOUNT_APPROVE, P.ORDER_CANCEL, P.FINANCE_READ, P.ESCALATION_RESOLVE,
           P.AUDIT_READ, P.CATALOG_MANAGE, P.ORDER_FULFIL}
    ),
    Role.SUPPORT_AGENT: frozenset({
        P.SALES_READ, P.ORDERS_READ, P.SUPPORT_READ, P.TICKET_CREATE, P.TICKET_UPDATE,
        P.TICKET_RESOLVE, P.REPLACEMENT_CREATE, P.REFUND_REQUEST, P.REFUND_PROCESS,
        P.FINANCE_READ, P.CREDIT_NOTE_ISSUE, P.ESCALATION_CREATE, P.ESCALATION_ACKNOWLEDGE,
        P.ORDER_FULFIL,
    }),
    Role.FINANCE_ANALYST: frozenset(_FINANCE_ANALYST),
    Role.FINANCE_MANAGER: frozenset(
        _FINANCE_ANALYST
        | {P.ORDER_CANCEL, P.REFUND_APPROVE, P.CREDIT_NOTE_APPROVE, P.ESCALATION_RESOLVE,
           P.AUDIT_READ, P.CUSTOMER_CREDIT}
    ),
    Role.ADMIN: frozenset({
        P.SALES_READ, P.ORDERS_READ, P.SUPPORT_READ, P.FINANCE_READ, P.LOGISTICS_SIMULATE,
        P.ESCALATION_ACKNOWLEDGE, P.ESCALATION_RESOLVE, P.AUDIT_READ, P.POLICY_MANAGE,
        P.USER_MANAGE, P.CATALOG_MANAGE, P.CUSTOMER_MANAGE, P.CUSTOMER_CREDIT, P.ORDER_FULFIL,
        P.ENQUIRY_READ,
    }),
    # Deliberately without lead.create or quote.create: quote.create also allows *issuing* a
    # quote, which stays a human decision. enquiry.capture reaches only the two intake tools.
    Role.SYSTEM: frozenset({
        P.ORDERS_READ, P.ORDER_CANCEL, P.REFUND_PROCESS, P.FINANCE_READ, P.INVOICE_GENERATE,
        P.PAYMENT_ALLOCATE, P.PAYMENT_FLAG, P.LOGISTICS_SIMULATE, P.ESCALATION_CREATE,
        P.ENQUIRY_CAPTURE,
    }),
    # A visitor can start work in every department but never finishes anything that needs a second
    # person or moves money: no approvals, payments, credit notes, fulfilment or master data.
    # A second wall limits guests to listed routes and tools (app/demo/access.py, sandbox.py).
    Role.GUEST: frozenset({
        P.SALES_READ, P.LEAD_CREATE, P.LEAD_QUALIFY, P.OPPORTUNITY_CREATE, P.QUOTE_CREATE,
        P.QUOTE_ACCEPT, P.ORDERS_READ, P.SUPPORT_READ, P.TICKET_CREATE, P.TICKET_UPDATE,
        P.TICKET_RESOLVE, P.REPLACEMENT_CREATE, P.REFUND_REQUEST, P.REFUND_PROCESS,
        P.FINANCE_READ, P.ESCALATION_CREATE,
    }),
}


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]


# --- Access tokens (JWT, HS256) ---------------------------------------------------------------

def create_access_token(*, user_id: int, email: str, role: Role, settings: Settings,
                        clock: Clock, token_version: int = 0,
                        ttl: timedelta | None = None) -> str:
    """Sign an access token. ``tv`` must equal the user's ``token_version`` when the token is used;
    bumping that column (password change or reset, sign-out, deactivation) revokes every older
    token at once. ``ttl`` shortens the configured lifetime (demo guests)."""
    now = clock.now()
    lifetime = timedelta(minutes=settings.jwt_ttl_minutes)
    if ttl is not None:
        lifetime = min(lifetime, ttl)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role.value,          # informational; authorization uses the DB role
        "tv": token_version,
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(),
                      algorithm=settings.jwt_algorithm)


@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    token_version: int
    role: str          # as signed when the token was issued; see ``create_access_token``


def decode_access_token(token: str, *, settings: Settings) -> tuple[int, int]:
    """Return ``(user id, token version)`` from a valid token; raise ``UnauthenticatedError``
    otherwise."""
    claims = read_access_token(token, settings=settings)
    return claims.user_id, claims.token_version


def read_access_token(token: str, *, settings: Settings) -> TokenClaims:
    """Every claim we use. ``role`` is for the rate limiter only; it never authorizes anything."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],   # explicit list: blocks "alg: none" attacks
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "exp", "iat", "iss", "tv"]},
        )
        if claims.get("typ") == MFA_TICKET_TYPE:     # a sign-in ticket is not a session
            raise UnauthenticatedError("invalid or expired token")
        return TokenClaims(int(claims["sub"]), int(claims["tv"]), str(claims.get("role", "")))
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise UnauthenticatedError("invalid or expired token") from exc


# --- Two-step sign-in tickets (Phase 13) -------------------------------------------------------
# After a correct password, an account with MFA gets a ticket instead of a session: proof that the
# password was right, valid for a few minutes, bound to ``token_version``. Only
# ``POST /auth/mfa/verify`` accepts it; ``decode_access_token`` refuses it (its own ``typ`` and
# audience).

MFA_TICKET_TYPE = "mfa_ticket"
MFA_TICKET_AUDIENCE = "flowops-mfa"
MFA_TICKET_TTL = timedelta(minutes=5)


def create_mfa_ticket(*, user_id: int, token_version: int, settings: Settings,
                      clock: Clock) -> str:
    now = clock.now()
    claims: dict[str, Any] = {
        "sub": str(user_id), "tv": token_version, "typ": MFA_TICKET_TYPE,
        "aud": MFA_TICKET_AUDIENCE, "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()), "exp": int((now + MFA_TICKET_TTL).timestamp()),
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(),
                      algorithm=settings.jwt_algorithm)


def decode_mfa_ticket(ticket: str, *, settings: Settings) -> tuple[int, int]:
    """Return ``(user id, token version)`` from a valid, unexpired ticket."""
    try:
        claims = jwt.decode(
            ticket, settings.jwt_secret.get_secret_value(), algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer, audience=MFA_TICKET_AUDIENCE,
            options={"require": ["sub", "exp", "iat", "iss", "tv", "aud", "typ"]})
        if claims["typ"] != MFA_TICKET_TYPE:
            raise UnauthenticatedError("this sign-in step expired; sign in again")
        return int(claims["sub"]), int(claims["tv"])
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise UnauthenticatedError("this sign-in step expired; sign in again") from exc
