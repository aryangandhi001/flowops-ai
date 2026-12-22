"""Typed application configuration.

Values come from environment variables prefixed ``FLOWOPS_`` (and, for local development, the
repository's ``.env`` file). Secrets are ``SecretStr`` so they never appear in ``repr()`` or logs.
Database URLs are *built* from parts with SQLAlchemy's ``URL.create`` instead of string
formatting, which handles escaping of special characters in passwords.
"""

import datetime as dt
import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

REPO_ROOT = Path(__file__).resolve().parents[3]

Environment = Literal["dev", "test", "prod"]
DbRole = Literal["app", "owner"]
# Role values (core.security.Role) that must use MFA in production unless configured otherwise.
MFA_DEFAULT_ROLES = frozenset({"admin", "finance_manager", "sales_manager"})
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FLOWOPS_",
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,     # a start-up error must not print the secret it refuses
    )

    env: Environment = "dev"

    # Database: two roles (see docs/architecture/05-security-approvals.md)
    db_host: str = "localhost"
    db_port: int = 5433
    db_name: str = "flowops"
    db_test_name: str = "flowops_test"
    db_owner_user: str = "flowops"
    db_owner_password: SecretStr = SecretStr("")
    db_app_user: str = "flowops_app"
    db_app_password: SecretStr = SecretStr("")

    # Authentication: access tokens and password sign-in (app/api/routes/auth.py)
    jwt_secret: SecretStr = SecretStr("")
    jwt_ttl_minutes: int = Field(default=480, gt=0, le=24 * 60)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "flowops-dev"
    login_max_failures: int = Field(default=5, ge=1, le=100)   # wrong passwords before lockout
    login_lockout_minutes: int = Field(default=15, ge=1, le=24 * 60)

    # Rate limiting (app/api/ratelimit.py): fixed one-minute windows, counters in PostgreSQL
    rate_limit_enabled: bool = True
    rate_limit_login_per_minute: int = Field(default=10, ge=1)    # per client IP
    rate_limit_runs_per_minute: int = Field(default=20, ge=1)     # per user: workflow runs
    rate_limit_writes_per_minute: int = Field(default=60, ge=1)   # per user: other writes
    rate_limit_reads_per_minute: int = Field(default=600, ge=1)   # per user: reads

    # Public website enquiries (Phase 14, app/api/routes/public.py): the only write anyone on the
    # internet can make without signing in, so it is off until someone turns it on.
    public_enquiries_enabled: bool = False
    # Other sites whose pages may call /api/v1/public/* from a browser (the landing page), comma-
    # separated origins such as https://example.github.io. Empty: this site only. Never "*".
    public_cors_origins: str = ""
    public_enquiries_per_hour: int = Field(default=5, ge=1, le=1000)      # per client IP
    public_enquiries_per_day: int = Field(default=100, ge=1, le=100_000)  # everyone together

    # Public demo (Phase 14, app/demo, docs/architecture/05-security-approvals.md §8). Visitors
    # enter with one click as a limited guest and the sample data is restored on a schedule,
    # which deletes everything visitors did. It also needs a database that was marked as a demo
    # while it was empty (python -m app.demo sync), so this setting alone can never wipe a real
    # install.
    demo_mode: bool = False
    demo_reset_hours: Literal[1, 2, 3, 4, 6, 8, 12, 24] = 6   # restored at multiples of this, UTC
    demo_guests_per_hour: int = Field(default=200, ge=1)      # new guests, everyone together
    demo_writes_per_hour: int = Field(default=120, ge=1)      # per client IP, on top of the above
    # The AI spending cap: guests' runs that may call the model (basic_llm, flowops). A run's cost
    # is bounded (05 §6: calls and turns per run), so a run count bounds the money. The counters
    # outlive a reset. 0: guests use the rules engine only.
    demo_ai_runs_per_day: int = Field(default=100, ge=0)      # everyone together, UTC day
    demo_ai_runs_per_hour: int = Field(default=10, ge=0)      # per client IP

    # Overload behaviour (Phase 11, P14): answer "busy, retry in N s" fast instead of hanging.
    # Per API worker process. 0 disables the concurrency guard.
    max_concurrent_requests: int = Field(default=32, ge=0)
    overload_queue_seconds: float = Field(default=2.0, ge=0)   # wait this long for a free slot
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)
    db_pool_timeout_seconds: float = Field(default=5.0, gt=0)  # then 503, not a 30 s hang
    db_statement_timeout_ms: int = Field(default=15_000, ge=0) # app role only; 0 = no limit
    retry_after_seconds: int = Field(default=5, ge=1)          # sent with every 503

    # Refund payouts (Phase 12, gap P2). "simulated" pays into a stand-in provider (development,
    # tests, the benchmark); "manual" means finance pays from the bank and records the UTR.
    # Production refuses "simulated": a refund would be marked paid while no money moved.
    payout_mode: Literal["simulated", "manual"] = "simulated"
    payout_overdue_hours: int = Field(default=48, ge=1)        # then one escalation to finance

    # Email (Phase 12, gap P5): approvals, escalations, payouts due, password-reset links and
    # alerts. On when smtp_host is set. Without it, development logs each email instead, and in
    # production the server still starts (it warns in the log and on the System page).
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""                          # e.g. FlowOps <flowops@yourcompany.in>
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    public_url: str = ""                         # https://flowops.yourcompany.in (links in emails)

    # Two-step sign-in (Phase 13, gap P11). Each user's TOTP secret is derived from this key and a
    # random per-enrolment nonce, so the database alone never holds a usable secret. Rotating the
    # key ends every enrolment. Required in production (install.sh generates it).
    mfa_key: SecretStr = SecretStr("")
    # Roles that must use MFA, comma-separated. Unset: admin, finance_manager and sales_manager in
    # production (the people who manage users or approve money), nobody in dev/test.
    mfa_required_roles: str | None = None

    # Alerting (Phase 12, gap P7). Admins are emailed when a check fails; these are optional.
    alert_webhook_url: SecretStr = SecretStr("")     # Slack-compatible incoming webhook ({"text"})
    healthcheck_ping_url: SecretStr = SecretStr("")  # e.g. healthchecks.io: pinged every minute
    backup_ping_url: SecretStr = SecretStr("")       # pinged when a new good backup is seen
    # Off-site copies (Phase 13, gap P13): the bucket/path the offsite service uploads to. Set,
    # the worker checks each backup was copied; unset in production, System health warns.
    offsite_remote: str = ""

    # LLM (Phase 4)
    llm_provider: Literal["none", "scripted", "openai_compatible", "anthropic"] = "none"
    # Dev/test only: pin the API clock, e.g. to the seed world's date (2026-10-20T10:00:00+00:00),
    # so return windows and expiries behave as the fixtures describe. Refused in prod.
    frozen_now: dt.datetime | None = None
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    # A hosted model never sees emails, phone numbers and similar identifiers (app/llm/masking.py);
    # that cannot be switched off. This switches it on for a model on this machine as well, e.g.
    # when the local address is a proxy to a hosted model.
    llm_mask_local: bool = False
    # Embeddings for policy retrieval: an OpenAI-compatible /embeddings endpoint, 384 dimensions
    embedding_base_url: str = "http://localhost:11434/v1"
    embedding_model: str = "all-minilm"

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_strength(cls, value: SecretStr) -> SecretStr:
        # HS256 keys shorter than 32 bytes are brute-forceable; refuse to start with one.
        if len(value.get_secret_value()) < 32:
            raise ValueError("FLOWOPS_JWT_SECRET must be at least 32 characters")
        return value

    @field_validator("llm_base_url", "embedding_base_url", "alert_webhook_url",
                     "healthcheck_ping_url", "backup_ping_url")
    @classmethod
    def _only_web_addresses(cls, value: str | SecretStr) -> str | SecretStr:
        """The server calls these addresses itself with urllib, which also opens ``file:`` and
        ``ftp:``. Refused at start-up, without repeating the value (it can hold a secret)."""
        url = value.get_secret_value() if isinstance(value, SecretStr) else value
        if url and not url.lower().startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value

    @field_validator("demo_reset_hours", mode="before")
    @classmethod
    def _hours_from_env(cls, value: object) -> object:
        # An environment variable is text, and Literal[6] does not accept "6".
        return int(value) if isinstance(value, str) and value.isdigit() else value

    @field_validator("frozen_now", mode="before")
    @classmethod
    def _empty_means_unset(cls, value: object) -> object:
        # docker compose passes an unset ${FLOWOPS_FROZEN_NOW:-} as an empty string
        return None if value == "" else value

    @model_validator(mode="after")
    def _prod_refuses_placeholders(self) -> "Settings":
        """A production start with an example secret is a misconfiguration, not a warning."""
        if self.env == "prod":
            placeholders = [
                name for name, secret in (
                    ("FLOWOPS_JWT_SECRET", self.jwt_secret),
                    ("FLOWOPS_DB_OWNER_PASSWORD", self.db_owner_password),
                    ("FLOWOPS_DB_APP_PASSWORD", self.db_app_password),
                    ("FLOWOPS_MFA_KEY", self.mfa_key))
                if not secret.get_secret_value() or "change-me" in secret.get_secret_value()]
            if placeholders:
                raise ValueError(f"set real values for {', '.join(placeholders)} in production")
            if len(self.mfa_key.get_secret_value()) < 32:
                raise ValueError("FLOWOPS_MFA_KEY must be at least 32 characters")
            if self.llm_provider == "scripted":
                raise ValueError("FLOWOPS_LLM_PROVIDER=scripted is a test double, not for prod")
            if self.payout_mode == "simulated":
                raise ValueError("FLOWOPS_PAYOUT_MODE=simulated is not for prod: refunds would be "
                                 "marked paid while no money moved; set it to manual")
        return self

    @model_validator(mode="after")
    def _public_form_is_guarded(self) -> "Settings":
        for origin in self.cors_origins:
            parts = urlsplit(origin)
            local = parts.hostname in ("localhost", "127.0.0.1")
            if (parts.scheme not in ("https", "http") or not parts.hostname or "*" in origin
                    or f"{parts.scheme}://{parts.netloc}" != origin or parts.username):
                raise ValueError("FLOWOPS_PUBLIC_CORS_ORIGINS takes exact origins like "
                                 f"https://example.github.io, without a path or *: {origin!r}")
            if parts.scheme == "http" and self.env == "prod" and not local:
                raise ValueError(f"FLOWOPS_PUBLIC_CORS_ORIGINS needs https in production: {origin}")
        if self.public_enquiries_enabled and self.env == "prod" and not self.rate_limit_enabled:
            raise ValueError("FLOWOPS_PUBLIC_ENQUIRIES_ENABLED needs FLOWOPS_RATE_LIMIT_ENABLED")
        return self

    @model_validator(mode="after")
    def _demo_is_guarded(self) -> "Settings":
        if not self.demo_mode:
            return self
        if self.frozen_now is not None:
            raise ValueError("FLOWOPS_DEMO_MODE runs on the real clock (the sample data's dates "
                             "are moved to today instead); unset FLOWOPS_FROZEN_NOW")
        if self.env == "prod" and not self.rate_limit_enabled:
            raise ValueError("FLOWOPS_DEMO_MODE needs FLOWOPS_RATE_LIMIT_ENABLED")
        return self

    @property
    def cors_origins(self) -> tuple[str, ...]:
        """Origins allowed to call the public endpoints (see ``public_cors_origins``)."""
        return tuple(dict.fromkeys(o.strip() for o in self.public_cors_origins.split(",")
                                   if o.strip()))

    @property
    def llm_is_local(self) -> bool:
        """Whether prompts stay on this machine: no LLM, the scripted test double, or a model
        server on a loopback address. Everything else counts as hosted, including a server
        elsewhere on the company network. The host is parsed, not searched for in the URL, so
        ``https://localhost.example.com`` is not local; neither is one of Ollama's cloud models
        (``gpt-oss:120b-cloud``), which the local server only forwards to."""
        if self.llm_provider in ("none", "scripted"):
            return True
        if (self.llm_provider != "openai_compatible"
                or self.llm_model.rpartition(":")[2].lower().endswith("cloud")):
            return False
        try:
            return (urlsplit(self.llm_base_url).hostname or "") in LOOPBACK_HOSTS
        except ValueError:                                  # not a URL at all
            return False

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host)

    @property
    def mfa_roles(self) -> frozenset[str]:
        """Role values that must use MFA (see ``mfa_required_roles``)."""
        if self.mfa_required_roles is None:
            return MFA_DEFAULT_ROLES if self.env == "prod" else frozenset()
        return frozenset(r.strip() for r in self.mfa_required_roles.split(",") if r.strip())

    @property
    def mfa_key_bytes(self) -> bytes:
        """The MFA key; outside production an unset key falls back to one derived from the JWT
        secret, so development and tests need no extra setting."""
        key = self.mfa_key.get_secret_value()
        if key:
            return key.encode("utf-8")
        return hashlib.sha256(b"flowops-dev-mfa:" + self.jwt_secret.get_secret_value()
                              .encode("utf-8")).digest()

    @model_validator(mode="after")
    def _email_needs_a_sender(self) -> "Settings":
        if self.smtp_host and not self.smtp_from:
            raise ValueError("set FLOWOPS_SMTP_FROM (the sender address) with FLOWOPS_SMTP_HOST")
        return self

    @model_validator(mode="after")
    def _no_frozen_clock_in_prod(self) -> "Settings":
        if self.frozen_now is not None:
            if self.env == "prod":
                raise ValueError("FLOWOPS_FROZEN_NOW is for dev/test only")
            if self.frozen_now.tzinfo is None:
                raise ValueError("FLOWOPS_FROZEN_NOW needs a timezone offset")
        return self

    def database_url(self, *, role: DbRole = "app", test: bool = False) -> URL:
        user, password = (
            (self.db_app_user, self.db_app_password)
            if role == "app"
            else (self.db_owner_user, self.db_owner_password)
        )
        return URL.create(
            "postgresql+psycopg",
            username=user,
            password=password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_test_name if test else self.db_name,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
