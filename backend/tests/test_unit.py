"""Pure unit tests: money, clock, text normalization, policy catalog, tokens, log redaction.

None of these touch the database.
"""

import datetime as dt
import json
import logging
from decimal import Decimal

import pytest
import structlog

from app.core.clock import FrozenClock, SystemClock
from app.core.config import Settings
from app.core.errors import UnauthenticatedError
from app.core.money import apply_rate, money, percentage_of
from app.core.security import Role, create_access_token, decode_access_token
from app.core.text import normalize_company_name
from app.observability.logging import REDACTED, configure_logging, redact
from app.policies.catalog import (
    POLICY_CATALOG,
    PolicyConfigError,
    validate_parameters,
    validate_policy_set,
)

T0 = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


# --- money -------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [0.1, 1.0, True, False])
def test_money_rejects_floats_and_bools(bad: object) -> None:
    with pytest.raises(TypeError):
        money(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["abc", "", "NaN", "Infinity"])
def test_money_rejects_non_numbers_and_non_finite(bad: str) -> None:
    with pytest.raises(ValueError, match="amount"):
        money(bad)


@pytest.mark.parametrize(("raw", "expected"), [
    ("1.005", "1.01"),     # half-up, not banker's rounding (which would give 1.00)
    ("2.675", "2.68"),     # the classic float trap: float(2.675) rounds to 2.67
    ("-1.005", "-1.01"),   # half-up rounds away from zero
    ("10", "10.00"),
    (7, "7.00"),
    (Decimal("0.004"), "0.00"),
])
def test_money_rounds_half_up_to_paise(raw: object, expected: str) -> None:
    assert money(raw) == Decimal(expected)  # type: ignore[arg-type]
    assert str(money(raw)) == expected  # type: ignore[arg-type]


def test_percentage_and_rate_examples_from_the_docs() -> None:
    assert percentage_of(Decimal("67500"), Decimal("5")) == Decimal("3375.00")
    assert apply_rate(Decimal("64125"), Decimal("0.18")) == Decimal("11542.50")


# --- clock -------------------------------------------------------------------------------------

def test_frozen_clock_requires_timezone_and_advances() -> None:
    with pytest.raises(ValueError, match="timezone"):
        FrozenClock(dt.datetime(2026, 1, 1))  # noqa: DTZ001 (deliberately naive)
    clock = FrozenClock(T0)
    assert clock.now() == T0
    clock.advance(dt.timedelta(hours=72))
    assert clock.now() == T0 + dt.timedelta(hours=72)


def test_frozen_clock_normalizes_to_utc() -> None:
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    clock = FrozenClock(dt.datetime(2026, 10, 20, 15, 30, tzinfo=ist))
    assert clock.now() == T0
    assert clock.now().utcoffset() == dt.timedelta(0)


def test_system_clock_is_timezone_aware() -> None:
    assert SystemClock().now().tzinfo is not None


# --- company-name normalization ----------------------------------------------------------------

@pytest.mark.parametrize(("name", "key"), [
    ("ABC Technologies Pvt. Ltd.", "abc technologies"),
    ("ABC Technologies Private Limited", "abc technologies"),
    ("abc   technologies", "abc technologies"),
    ("ABC Foods Pvt Ltd", "abc foods"),        # distinguishing word kept
    ("Smith & Sons LLP", "smith and sons"),
    ("Co-operative Bank", "co operative bank"),  # leading "co" is not a trailing suffix
    ("Ltd", "ltd"),                              # never reduced to an empty key
])
def test_normalize_company_name(name: str, key: str) -> None:
    assert normalize_company_name(name) == key


# --- policy catalog ----------------------------------------------------------------------------

def _valid_policies() -> dict[str, dict[str, object]]:
    import yaml

    from app.seed.loader import DEFAULT_POLICIES_PATH
    return yaml.safe_load(DEFAULT_POLICIES_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_shipped_policy_file_is_valid_and_complete() -> None:
    policies = _valid_policies()
    validate_policy_set(policies)
    assert policies.keys() == POLICY_CATALOG.keys()


def test_unknown_policy_key_is_rejected() -> None:
    with pytest.raises(PolicyConfigError, match="unknown policy key"):
        validate_parameters("sales.free_money", {"value": 1})


@pytest.mark.parametrize(("key", "params"), [
    ("sales.lead_min_qualification_score", {"value": 101}),
    ("sales.gst_rate", {"value": "1.5"}),
    ("support.return_window_days", {"value": -1}),
    ("support.refund_auto_approve_limit_inr", {"value": "10.001"}),   # sub-paise
    ("approvals.expiry_hours", {"value": 0}),
    ("customer.credit_hold_blocks_orders", {"value": True, "extra": 1}),  # extra key
])
def test_bad_policy_value_is_rejected(key: str, params: dict[str, object]) -> None:
    with pytest.raises(PolicyConfigError, match="invalid parameters"):
        validate_parameters(key, params)


def test_auto_approve_above_hard_cap_is_rejected() -> None:
    policies = _valid_policies()
    policies["sales.quote_discount_auto_approve_max_pct"] = {"value": "30"}
    with pytest.raises(PolicyConfigError, match="hard cap"):
        validate_policy_set(policies)


def test_missing_policy_is_rejected() -> None:
    policies = _valid_policies()
    del policies["approvals.expiry_hours"]
    with pytest.raises(PolicyConfigError, match="missing"):
        validate_policy_set(policies)


# --- settings and tokens -----------------------------------------------------------------------

def test_short_jwt_secret_refuses_to_start() -> None:
    with pytest.raises(ValueError, match="at least 32"):
        Settings(jwt_secret="too-short")  # type: ignore[arg-type]


def test_secrets_do_not_appear_in_repr(settings: Settings) -> None:
    secret = settings.jwt_secret.get_secret_value()
    assert secret not in repr(settings)


def test_token_round_trip_and_expiry(settings: Settings) -> None:
    clock = FrozenClock(dt.datetime.now(dt.UTC))
    token = create_access_token(user_id=42, email="a@b.local", role=Role.ADMIN,
                                settings=settings, clock=clock)
    assert decode_access_token(token, settings=settings) == (42, 0)

    old = FrozenClock(dt.datetime.now(dt.UTC) - dt.timedelta(minutes=settings.jwt_ttl_minutes + 1))
    expired = create_access_token(user_id=42, email="a@b.local", role=Role.ADMIN,
                                  settings=settings, clock=old)
    with pytest.raises(UnauthenticatedError):
        decode_access_token(expired, settings=settings)


def test_token_signed_with_another_key_is_rejected(settings: Settings) -> None:
    other = settings.model_copy(update={"jwt_secret": type(settings.jwt_secret)("x" * 40)})
    token = create_access_token(user_id=1, email="a@b.local", role=Role.ADMIN, settings=other,
                                clock=SystemClock())
    with pytest.raises(UnauthenticatedError):
        decode_access_token(token, settings=settings)


def test_unsigned_alg_none_token_is_rejected(settings: Settings) -> None:
    import jwt
    now = int(dt.datetime.now(dt.UTC).timestamp())
    token = jwt.encode({"sub": "1", "iat": now, "exp": now + 600, "iss": settings.jwt_issuer},
                       key=None, algorithm="none")
    with pytest.raises(UnauthenticatedError):
        decode_access_token(token, settings=settings)


# --- log redaction -----------------------------------------------------------------------------

def test_redact_masks_sensitive_keys_and_values() -> None:
    event = {
        "event": "user alice@example.com logged in with Bearer abc.def.ghi",
        "password": "hunter2", "api_key": "sk-123", "phone": "+91 98765 43210",
        "nested": {"Authorization": "Bearer xyz", "note": "contact bob@corp.in"},
        "items": ["carol@x.org", 5],
        "invoice": "INV-1001", "amount": 1180,
    }
    out = redact(event)
    flat = json.dumps(out)
    for leaked in ("alice@", "abc.def.ghi", "hunter2", "sk-123", "98765", "xyz", "bob@", "carol@"):
        assert leaked not in flat, leaked
    assert out["invoice"] == "INV-1001" and out["amount"] == 1180   # ordinary data untouched
    assert out["password"] == REDACTED


def test_redact_keeps_none_under_a_sensitive_key() -> None:
    # An llm_calls row for a request without an email must not claim one was present.
    assert redact({"contact_email": None, "password": "x"}) == {"contact_email": None,
                                                                "password": REDACTED}


def test_logging_pipeline_redacts_and_emits_json(capsys: pytest.CaptureFixture[str]) -> None:
    structlog.reset_defaults()
    configure_logging(level=logging.INFO)
    try:
        structlog.get_logger("t").info("login", email="dave@example.com", token="t0k3n",
                                       run_id="r-1")
        line = capsys.readouterr().out.strip().splitlines()[-1]
    finally:
        structlog.reset_defaults()
        configure_logging()
    record = json.loads(line)
    assert record["email"] == REDACTED and record["token"] == REDACTED
    assert record["run_id"] == "r-1" and record["level"] == "info"
    assert "dave@" not in line and "t0k3n" not in line
