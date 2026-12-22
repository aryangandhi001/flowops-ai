"""Application factory.

``create_app(settings)`` builds a fresh FastAPI instance. A factory (instead of a module-level
global) lets tests create apps with different settings, e.g. ``env="prod"`` to verify that
development-only endpoints disappear.
"""

from fastapi import FastAPI

from app import __version__
from app.api.errors import register_error_handlers
from app.api.overload import ConcurrencyGuard, install_concurrency_guard
from app.api.public_boundary import PublicBoundary
from app.api.ratelimit import PostgresStore, RateLimiter, install_rate_limiting
from app.api.routes import (
    actions,
    approvals,
    audit,
    auth,
    health,
    master_data,
    metrics,
    public,
    reads,
    system,
    users,
    workflow_runs,
)
from app.core.config import Settings, get_settings
from app.database.session import get_engine
from app.gateway.factory import build_gateway
from app.observability.http import install_request_context
from app.observability.logging import configure_logging
from app.tools.catalog import default_registry, direct_action_registry, intake_registry

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()
    app = FastAPI(
        title="FlowOps AI",
        version=__version__,
        description="AI-assisted business workflow orchestration (Sales, Support, Finance).",
        # Interactive docs are a development convenience; they are not served in production.
        docs_url=None if settings.env == "prod" else "/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.dependency_overrides[get_settings] = lambda: settings
    register_error_handlers(app)
    if settings.rate_limit_enabled or settings.demo_mode:
        # A public demo's own limits (new guests, the AI cap) are checked by their routes and
        # need the counters even where request limiting is off (development).
        app.state.rate_limiter = RateLimiter(
            PostgresStore(get_engine("app", test=settings.env == "test")), settings)
    if settings.rate_limit_enabled:
        # Added before the request context, so it runs inside it (429s are logged with an id).
        install_rate_limiting(app, app.state.rate_limiter)
    if settings.max_concurrent_requests:
        # Outside the rate limiter (which writes to the database), inside the request context.
        app.state.concurrency_guard = ConcurrencyGuard(settings.max_concurrent_requests,
                                                       settings.overload_queue_seconds)
        install_concurrency_guard(app, app.state.concurrency_guard, settings.retry_after_seconds)
    install_request_context(app)
    if settings.public_enquiries_enabled:
        # Outermost, so even a refused public request is answered with its CORS headers.
        app.add_middleware(PublicBoundary, origins=settings.cors_origins)
    app.include_router(health.router)
    app.include_router(auth.router, prefix=API_PREFIX)
    for router in (actions.router, approvals.router, audit.router, master_data.router,
                   metrics.router, public.router, reads.router, system.router, users.router,
                   workflow_runs.router):
        app.include_router(router, prefix=API_PREFIX)
    app.state.registry = default_registry()               # workflows (Configs A, B, C)
    app.state.direct_registry = direct_action_registry()  # + human-only tools, direct actions
    app.state.intake_registry = intake_registry()         # the public form: one tool
    app.state.gateway = build_gateway(settings, get_engine("app", test=settings.env == "test"))
    return app
