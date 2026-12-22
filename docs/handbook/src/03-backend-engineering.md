# 3. Backend Engineering

> **Chapter status.** Written for Phase 2 and current through Phase 10. Everything here is
> **Implemented · Tested**: the foundation (Phase 2), the service layer (§3.14), the ToolExecutor and
> the workflow, approval and direct-action endpoints (Phase 3), and the read endpoints the dashboard
> uses (Phase 8, Chapter 15). Test names refer to Appendix D.

## 3.1 Code map

```text
backend/
  app/
    main.py                 create_app(): the application factory                 Implemented · Tested
    api/
      deps.py               dependencies: settings, clock, session, user, permission  Implemented · Tested
      errors.py             exceptions -> RFC 9457 problem+json                   Implemented · Tested
      routes/health.py      /healthz, /readyz                                     Implemented · Tested
      routes/auth.py        /api/v1/auth/dev-token, /api/v1/me                    Implemented · Tested
    core/
      config.py             Settings (pydantic-settings), database URLs           Implemented · Tested
      errors.py             domain error hierarchy with codes and HTTP statuses   Implemented · Tested
      security.py           Role, Permission, ROLE_PERMISSIONS, JWT encode/decode Implemented · Tested
      money.py              Decimal helpers (paise rounding, percentages, rates)  Implemented · Tested
      clock.py              Clock protocol, SystemClock, FrozenClock              Implemented · Tested
      text.py               company-name normalization for dedup              Implemented · Tested
    database/
      base.py               declarative Base, naming convention, column helpers  Implemented · Tested
      session.py            engine and session factories, session_scope()         Implemented · Tested
    models/                 29 ORM models in 6 files + enums.py                   Implemented · Tested
    schemas/auth.py         Pydantic request/response models                      Implemented · Tested
    policies/catalog.py     policy keys and their typed parameter schemas         Implemented · Tested
    seed/loader.py          idempotent seed loader (python -m app.seed)           Implemented · Tested
    observability/logging.py  structlog JSON pipeline with redaction            Implemented · Tested
    services/ tools/ approvals/ audit/ outbox/ workflows/ agents/ llm/ retrieval/ evaluation/
                            (Phases 3-6; see Chapters 9-13)                       Implemented · Tested
  migrations/
    env.py                  Alembic environment (owner role; test DB via -x test=1)
    versions/0001_initial_schema.py   the whole schema                            Implemented · Tested
  tests/                    172 test cases against real PostgreSQL                Tested
```

The layout follows a rule: **lower layers never import higher ones.** `core` imports nothing
from the application. `database` and `models` import `core`. `api` imports everything below it.
Nothing below `api` imports FastAPI, so business code can run in a worker, a test or the
benchmark without an HTTP stack. This is why domain errors live in `core/errors.py` and are
translated to HTTP in exactly one place (`api/errors.py`).

## 3.2 FastAPI and the application factory

**What it is.** FastAPI is a Python web framework built on Starlette (the ASGI toolkit that
handles HTTP) and Pydantic (validation). You declare a route as a typed Python function. FastAPI
reads the type hints to parse and validate the request, inject dependencies, serialize the
response, and generate an OpenAPI schema with interactive documentation.

**Why it is needed here.** The backend needs typed request validation (every write starts as
untrusted input), dependency injection (sessions, the current user, the clock), and a
machine-readable API contract (the frontend's TypeScript types will be generated from it).
FastAPI gives all three with little code. Alternatives are discussed in Chapter 16.

**How it works internally.** uvicorn, the ASGI server, accepts the TCP connection, parses HTTP,
and calls the application as an async callable `app(scope, receive, send)`. Starlette's router
matches the path. FastAPI then:

1. resolves the route's dependency graph (each `Depends(...)` parameter, recursively),
   caching each dependency once per request;
2. validates path, query, header and body parameters with Pydantic. A failure raises
   `RequestValidationError` before the route body runs;
3. calls the route function. Plain `def` routes run in a thread pool, so blocking database calls
   do not block the event loop; `async def` routes run on the loop;
4. validates the return value against `response_model` and serializes it to JSON;
5. runs the cleanup part of generator dependencies (code after `yield`) after the response is
   produced.

**How FlowOps implements it** (`backend/app/main.py`):

```python
API_PREFIX = "/api/v1"

def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()
    app = FastAPI(
        title="FlowOps AI",
        version="0.1.0",
        ...
        # Interactive docs are a development convenience; they are not served in production.
        docs_url=None if settings.env == "prod" else "/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.dependency_overrides[get_settings] = lambda: settings
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router, prefix=API_PREFIX)
    return app
```

Points worth understanding:

- **A factory, not a module-level `app = FastAPI()`.** Each call builds an independent app with
  the settings passed in. The test `test_dev_token_does_not_exist_in_prod` builds an app with
  `env="prod"` and asserts that `/auth/dev-token` and `/docs` return 404, while every other test
  uses `env="test"`. With a global app, the tests would have to mutate shared state. uvicorn
  runs the factory with `uvicorn app.main:create_app --factory` (`make run-api`).
- **`app.dependency_overrides[get_settings]`** makes every route that depends on `get_settings`
  receive *these* settings, not the cached global ones.
- **Health routes have no prefix; business routes live under `/api/v1`.** Infrastructure probes
  are not part of the versioned business API.

**Interactions.** `create_app` is the only place that knows which routers and handlers exist.
Routers depend on `api/deps.py`; error handlers depend on `core/errors.py`.

**Common failures.** Forgetting `--factory` (uvicorn then tries to treat the function as the
app). Importing the app at module level in tests, which freezes settings before the test
environment variable is set (`conftest.py` sets `FLOWOPS_ENV=test` before any application
import, for exactly this reason).

## 3.3 REST API design

**REST** here means resources identified by URLs, standard HTTP methods with their standard
meaning, standard status codes, and stateless requests that carry their own authentication.
The full contract is `04` (Appendix A). Its conventions:

| Convention | Choice | Why |
|---|---|---|
| Base path | `/api/v1` | Breaking changes can live under `/api/v2` while v1 keeps working |
| Format | JSON; **money as strings** (`"12500.00"`) | JavaScript parses JSON numbers as IEEE-754 doubles; a string keeps the exact decimal |
| Auth | `Authorization: Bearer <JWT>` | Stateless; the user is re-loaded from the database each request (§3.11) |
| Errors | RFC 9457 `application/problem+json` with a stable `code` | One error shape for every failure; clients branch on `code`, not on English text |
| Idempotency | `Idempotency-Key` header on every POST that can cause a business write | Retries and double-clicks must not duplicate business effects |
| Pagination | Keyset: `?limit=50&before_id=<id>` | Offset pagination skips or repeats rows when new rows arrive between pages |

**Implemented endpoints** (**Implemented · Tested**, `test_api.py`):

| Method and path | Auth | Returns | Notes |
|---|---|---|---|
| `GET /healthz` | none | `{"status": "ok"}` | Liveness: touches nothing, so a database outage does not look like a dead process |
| `GET /readyz` | none | `{"status": "ready", "revision": "0001"}` or `503 DEPENDENCY_UNAVAILABLE` | Readiness: database reachable **and** at the Alembic revision this code expects |
| `POST /api/v1/auth/login` | none (rate-limited per IP) | `{access_token, token_type, expires_in, user}` | Production sign-in: email + password, lockout, audited (Chapter 14 §14.9; added 2026-11-22) |
| `POST /api/v1/auth/dev-token` | none | `{access_token, token_type, user}` | Development sign-in without a password; 404 when `FLOWOPS_ENV=prod` |
| `GET /api/v1/me` | Bearer | user, role, sorted permission list | Role read from the database |
| `GET /docs` | none | Swagger UI | Not served in prod |

**Endpoints added after Phase 2** (`04` §2; every one classified and checked by
`test_route_security.py`): workflow runs (submit, list, detail with steps, tool executions,
approvals and escalations), direct actions through the ToolExecutor, approvals (queue, detail,
decision), domain reads (leads, opportunities, quotes, orders, tickets, invoices, refunds, credit
notes), escalations, the audit log with chain verification, benchmark reports, and
`/metrics/summary`. Not built: policy management endpoints and per-item domain reads.

**Request-level idempotency semantics** (Implemented · Tested, `04` §3):

```text
POST with Idempotency-Key K, body B, actor U:
  no run for (U, K)                    -> create run, execute, return 201
  run exists, hash(B) == stored hash
      run terminal or awaiting approval -> return stored representation, 200, Idempotent-Replayed: true
      run still running                 -> 409 RUN_IN_PROGRESS (client retries later)
  run exists, hash(B) != stored hash   -> 422 IDEMPOTENCY_KEY_REUSED
```

The database already enforces the core of this: `workflow_runs` has a unique constraint on
`(actor_user_id, idempotency_key)` and a `request_hash` column that must be a SHA-256 hex digest
(**Tested** in `test_constraints.py`). Keys are scoped per actor, so two users who pick the same
UUID cannot collide.

## 3.4 One request, step by step: `GET /api/v1/me`

1. uvicorn receives `GET /api/v1/me` with `Authorization: Bearer eyJ...` and calls the app.
2. The router matches `auth.me`, whose signature is `def me(user: CurrentUser) -> UserRead`.
3. FastAPI resolves `CurrentUser = Annotated[User, Depends(get_current_user)]`. That
   dependency itself needs `SessionDep`, `SettingsDep` and the bearer credentials:
   - `get_settings` returns the app's settings (overridden in `create_app`);
   - `get_session` opens a session and **begins a transaction**, then yields;
   - `HTTPBearer(auto_error=False)` extracts the token, or `None` if the header is missing.
4. `get_current_user` runs. No credentials → `UnauthenticatedError`. Otherwise
   `decode_access_token` verifies signature, algorithm, issuer, expiry and required claims and
   returns the user id. Then `session.get(User, user_id)` loads the row, and an unknown or
   inactive user → `UnauthenticatedError`.
5. `me(user)` builds `UserRead` with the permission list computed from the **database** role.
6. FastAPI validates the result against `response_model=UserRead` and serializes it.
7. `get_session`'s context manager exits: no exception, so the transaction **commits** and the
   session closes. (On an exception it would roll back.)
8. If anything raised a `FlowOpsError`, the handler in `api/errors.py` produced a problem+json
   response with the right status, e.g. `401` with `WWW-Authenticate: Bearer`.

## 3.5 Pydantic schemas and validation

**What it is.** Pydantic turns type-annotated classes into validators. `Model.model_validate(data)`
checks types, coerces where allowed, applies constraints (`min_length`, `ge`, `le`), and raises a
`ValidationError` listing every problem. FastAPI uses it for request bodies, query parameters and
responses.

**Why it is needed.** Every input crossing a trust boundary (HTTP bodies today; tool arguments and
LLM output from Phases 3–4) must be checked *before* any logic touches it. A schema states the
contract once and enforces it everywhere.

**How FlowOps uses it** (`backend/app/schemas/auth.py`):

```python
class DevTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    display_name: str
    role: Role
    permissions: list[str]
```

- **`extra="forbid"`** rejects unknown fields. A misspelled `{"mail": ...}` is an error, not
  silently ignored. For tool arguments and LLM output (Phases 3–4) this matters more: an LLM that
  adds an `"approved": true` field gets a validation error, not a quietly accepted field.
- **`from_attributes=True`** lets a response model be built from an ORM object.
- **Length bounds** protect against oversized input (254 is the maximum length of an email
  address).

The same discipline appears in three other places:

- **Settings** (`core/config.py`), a `pydantic-settings` model (§3.6).
- **Policy parameters** (`policies/catalog.py`): each of the 14 policy keys has a parameter model
  (`PercentParam`, `AmountParam`, `DaysParam`…) with `extra="forbid", frozen=True` and bounds such
  as `value: Decimal = Field(ge=0, le=100)`. A malformed policy fails at load time, not at
  decision time. `validate_policy_set` also checks a rule *between* policies: the discount
  auto-approve maximum must not exceed the hard cap (**Tested**:
  `test_auto_approve_above_hard_cap_is_rejected`).
- **Validation errors never echo input.** The handler returns only each error's location and
  message. The test `test_validation_error_shape` sends a sentinel value and asserts it does not
  appear in the response. Echoing input invites reflected-content problems and leaks data into
  logs.

**Common mistakes.** Relying on `extra="ignore"` (the default) for security-relevant models.
Validating money as `float`. Returning ORM objects directly without a response model, which can
leak columns.

## 3.6 Configuration

`backend/app/core/config.py` defines one `Settings` class:

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FLOWOPS_", env_file=REPO_ROOT / ".env", env_file_encoding="utf-8",
        extra="ignore")

    env: Environment = "dev"                      # Literal["dev", "test", "prod"]
    db_host: str = "localhost"
    db_port: int = 5433
    ...
    db_owner_password: SecretStr = SecretStr("")
    db_app_password: SecretStr = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")
    jwt_ttl_minutes: int = Field(default=480, gt=0, le=24 * 60)
    jwt_algorithm: Literal["HS256"] = "HS256"
    ...
    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_strength(cls, value: SecretStr) -> SecretStr:
        # HS256 keys shorter than 32 bytes are brute-forceable; refuse to start with one.
        if len(value.get_secret_value()) < 32:
            raise ValueError("FLOWOPS_JWT_SECRET must be at least 32 characters")
        return value

    def database_url(self, *, role: DbRole = "app", test: bool = False) -> URL:
        ...
        return URL.create("postgresql+psycopg", username=user,
                          password=password.get_secret_value(), host=self.db_host,
                          port=self.db_port, database=self.db_test_name if test else self.db_name)
```

- Values come from environment variables prefixed `FLOWOPS_`, falling back to the git-ignored
  `.env` file. `.env.example` lists the names with placeholder values only.
- **`SecretStr`** hides values in `repr()` and logs (**Tested**:
  `test_secrets_do_not_appear_in_repr`). You must call `.get_secret_value()` deliberately.
- **Fail fast:** a JWT secret shorter than 32 characters stops the application at startup
  (**Tested**: `test_short_jwt_secret_refuses_to_start`). A misconfiguration found at startup is
  much cheaper than one found in an incident.
- **`URL.create`** builds the connection URL from parts, so a password containing `@` or `/` is
  escaped correctly. String formatting would break, or worse, connect somewhere unexpected.
- **`get_settings()` is cached** with `lru_cache(maxsize=1)`: environment parsing happens once.
  Tests that need different settings pass a modified copy (`settings.model_copy(update=...)`)
  to `create_app`.
- The LLM settings (`llm_provider`, `llm_model`, timeout, retries) already exist with defaults
  (`llm_provider="none"`), but nothing reads them yet (Phase 4).

## 3.7 Dependency injection

**What it is.** Instead of a function creating its collaborators (a database session, the
current time, the user), the caller *passes them in*. FastAPI's `Depends` does this
declaratively: a parameter typed `Annotated[Session, Depends(get_session)]` tells FastAPI to call
`get_session` and pass the result.

**Why.** Testability and control. A route that calls `datetime.now()` directly cannot be tested
for "the 30-day return window ends today". A route that creates its own session cannot be made to
share a test's rolled-back transaction. With injection, tests swap collaborators through
`app.dependency_overrides` without patching any module.

**FlowOps' dependencies** (`backend/app/api/deps.py`):

```python
def get_session(request: Request) -> Iterator[Session]:
    """One session and one transaction per request: commit on success, roll back on error."""
    settings: Settings = request.app.state.settings
    session = make_session_factory(get_engine("app", test=settings.env == "test"))()
    try:
        with session.begin():
            yield session
    finally:
        session.close()

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session)]
ClockDep = Annotated[Clock, Depends(get_clock)]
CurrentUser = Annotated[User, Depends(get_current_user)]

def require_permission(permission: Permission) -> Callable[[User], User]:
    def _check(user: CurrentUser) -> User:
        if not has_permission(user.role, permission):
            raise ForbiddenError(f"role '{user.role.value}' lacks permission '{permission.value}'")
        return user
    return _check
```

- **Generator dependencies** (`yield`) give setup and teardown around the request. Here, the
  `with session.begin()` block commits if the route returns normally and rolls back if it raises.
- **`Annotated` aliases** (`SessionDep`, `CurrentUser`) keep route signatures short and make the
  dependency part of the type.
- **`require_permission`** is a dependency *factory*: `require_permission(Permission.AUDIT_READ)`
  returns a dependency that first resolves `CurrentUser` (so authentication runs first) and then
  checks the permission.
- **The application role**: the session is bound to `get_engine("app", ...)`, the restricted
  database role. The API process never connects as the owner.

**Test overrides** (`backend/tests/conftest.py`):

```python
@pytest.fixture
def client(db: Session, settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
```

Every request in the test then uses the test's session, which lives inside an outer transaction
that is rolled back at the end (§3.17).

## 3.8 SQLAlchemy: engine, session, models

**What it is.** SQLAlchemy has two layers. **Core** builds SQL from Python expressions and manages
connections. The **ORM** maps classes to tables and tracks changes to objects.

**Engine and pool** (`backend/app/database/session.py`):

```python
@lru_cache(maxsize=4)
def get_engine(role: DbRole = "app", test: bool = False) -> Engine:
    settings = get_settings()
    return create_engine(settings.database_url(role=role, test=test),
                         pool_pre_ping=True, pool_size=5, max_overflow=5)

def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    # expire_on_commit=False: objects stay readable after commit (e.g. to build a response)
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
```

- An **Engine** owns a **connection pool**. Opening a PostgreSQL connection costs a TCP handshake,
  authentication and a backend process, so connections are reused. `pool_size=5, max_overflow=5`
  allows up to 10 concurrent connections per engine.
- **`pool_pre_ping=True`** tests each connection with a cheap round trip before handing it out.
  After a database restart, the pool reconnects instead of failing the first query.
- One engine per **(role, database)** pair, cached: app/dev, app/test, owner/dev, owner/test.

**The Session as a unit of work.** A `Session` tracks every object loaded or added through it
(the *identity map*: one Python object per database row per session). On `flush()` it emits the
pending INSERT/UPDATE statements in dependency order; on `commit()` it flushes and commits the
transaction.

- **`autoflush=False`**: SQLAlchemy does not flush automatically before every query. Flushes
  happen at commit, or when code calls `flush()` explicitly. This makes the moment SQL is sent
  predictable, which matters when a constraint violation must be attributed to a specific step.
- **`expire_on_commit=False`**: after commit, loaded attributes stay readable without a new query.
  The trade-off is that they may be stale if another transaction changes the row. That is
  acceptable because a request ends right after its commit.

**Declarative models with typed mappings** (`backend/app/database/base.py`):

```python
class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        Decimal: Money,                       # Numeric(14, 2)
        dt.datetime: DateTime(timezone=True),  # TIMESTAMPTZ
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        uuid.UUID: UUID(as_uuid=True),
    }
```

With SQLAlchemy 2.0 style, `amount: Mapped[Decimal]` is enough to declare a `NUMERIC(14,2) NOT
NULL` column, and `Mapped[Decimal | None]` makes it nullable. `mypy --strict` then checks model
usage. The `type_annotation_map` guarantees that **every** `Decimal` column is money-precise and
**every** datetime is timezone-aware, with no column able to forget.

**Mixins** compose common columns: `IdPk` (`BIGINT GENERATED ALWAYS AS IDENTITY`), `UuidPk`
(UUID with a server-side `gen_random_uuid()` default), `CreatedAt`, `Timestamps` (adds
`updated_at` with `onupdate=func.now()`), and `Versioned`.

**Optimistic locking with `Versioned`:**

```python
class Versioned:
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.__table__.c.version}
```

With `version_id_col`, every ORM UPDATE becomes
`UPDATE quotes SET ..., version = 4 WHERE id = 17 AND version = 3`. If another transaction already
changed the row, zero rows match, and SQLAlchemy raises `StaleDataError` instead of silently
overwriting the other change (the *lost update* problem). Leads, opportunities, quotes,
customers, orders, tickets, invoices, payments, refund requests, approval requests and workflow
runs are versioned. Phase 3 will add the retry and error mapping (`VersionConflictError`, HTTP 409).

**The N+1 problem** (relevant from Phase 3). Loading 50 orders and then touching
`order.customer` in a loop issues 1 + 50 queries. Remedies are eager loading
(`selectinload`/`joinedload`) or explicit joins in the read endpoints. The Phase 2 models declare
foreign keys but deliberately no ORM `relationship()` attributes yet, so no lazy loading can
happen by accident; joins will be explicit where they are needed.

## 3.9 Database transactions in the backend

**Rule: the code that starts a unit of work owns its transaction. Services never commit.**

- In the API, the owner is the request (`get_session`): one transaction per request.
- From Phase 3, the owner is the **ToolExecutor**: one transaction per tool execution. The
  business write, its `tool_executions` row, its audit row and any outbox events commit together
  or not at all (`01` §8.2). A workflow run spans several such transactions and is **not**
  atomic. Consistency across steps comes from persisted run state, idempotent steps and
  compensation (`03` §4).
- Scripts use `session_scope(engine)`, a context manager with the same commit/rollback behaviour.

**Isolation.** PostgreSQL's default `READ COMMITTED`: each statement sees data committed before
it began. That allows *non-repeatable reads*: two SELECTs in one transaction can see different
values. The plan (Phase 3) is explicit locking where it matters. `SELECT … FOR UPDATE` will be
taken on invoice and payment rows before any money movement, optimistic versions will protect
the other rows, and serialization failures (`40001`) and deadlocks (`40P01`) will be retried at
most three times with exponential backoff and jitter, under the same operation idempotency key.
None of that retry code exists yet; Chapter 13 will cover it.

## 3.10 Alembic migrations

**What it is.** Alembic versions the database schema. Each migration is a Python file with
`upgrade()` and `downgrade()`, linked to its predecessor by `down_revision`. The table
`alembic_version` records which revision a database is at.

**How FlowOps uses it.** There is one migration, `0001_initial_schema.py` (≈2,160 lines). It was
**autogenerated from the models and then reviewed and extended by hand** with what autogenerate
cannot express:

```python
def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for seq in BUSINESS_NUMBER_SEQUENCES:
        op.execute(f"CREATE SEQUENCE {seq} START WITH 1001")
    # ### commands auto generated by Alembic (reviewed) ###
    op.create_table(...)        # 29 tables
    ...
    for name, table, referred, column in CYCLE_FOREIGN_KEYS:
        op.create_foreign_key(name, table, referred, [column], ["id"])
    op.execute("CREATE VIEW invoice_balances AS ...")
    op.execute("CREATE FUNCTION audit_logs_reject_mutation() ...")    # + two triggers
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE ON audit_logs FROM {APP_ROLE}")
    ...
```

**Two bugs the review caught** (DEVLOG, Appendix E). Both are lessons in why autogenerated
migrations are drafts:

1. The generated file referenced the pgvector column type without importing
   `pgvector.sqlalchemy`. The migration would have crashed with `NameError` on its first run.
2. Three foreign keys close reference cycles (`orders ↔ support_tickets`,
   `tool_executions ↔ approval_requests`, and
   `workflow_runs → domain_events → tool_executions → workflow_runs`). The models mark them
   `use_alter=True`. Autogenerate nevertheless left them inline inside `create_table`, where
   `use_alter` constraints are not emitted, so they would have been **silently missing**. The fix
   creates them with `op.create_foreign_key` after every table exists. It was verified by querying
   `pg_constraint`.

**Why `use_alter`?** In a cycle, no creation order works: `orders` needs `support_tickets` to
exist for its FK, and `support_tickets` needs `orders`. Creating both tables first and adding the
closing FK with `ALTER TABLE` afterwards breaks the cycle. (This is one of the Phase 2
"explain-it" questions in `08`.)

**The environment** (`backend/migrations/env.py`) always migrates as the **owner** role. It accepts
a connection passed in by tests (`config.attributes["connection"]`), and `-x test=1` targets the
test database. It excludes LangGraph's checkpoint tables (`checkpoints`, `checkpoint_blobs`, …),
which that library will create and own itself. Offline SQL-script mode is disabled on purpose.

**Tests** (`test_migrations.py`, **Tested**):

- `test_upgrade_downgrade_upgrade` creates a scratch database, upgrades to head, downgrades to
  base, checks that **nothing is left behind** (no tables, sequences, views or functions apart from
  extension-owned ones), and upgrades again. A downgrade that forgets an object makes the second
  upgrade fail.
- `test_models_and_migrations_do_not_drift` runs Alembic's autogenerate comparison between the
  migrated schema and the models and requires an empty diff. If someone edits a model without a
  migration, this test fails.
- `test_test_database_is_at_head` checks the test database is at the latest revision.

**Common failures.** Editing an already-applied migration (databases that ran the old version
never see the change; write a new revision instead). Trusting autogenerate for constraints,
cycles, extensions, triggers, views and grants. Running migrations as the application role (it
has no DDL rights, by design).

## 3.11 Authentication: development JWTs

**Status: Implemented · Tested. This section covers the token and the *development* sign-in**;
production signs people in with a password and two-step sign-in (Chapter 14 §14.9, §14.11), and has
no single sign-on. `POST /api/v1/auth/dev-token` issues a token for any seeded,
active user by email. It returns 404 in production mode, as if it did not exist. It exists so the
dashboard, tests and benchmark can act as different roles. Chapter 14 lists it as a risk (T14; `07`
R14).

**What a JWT is.** A JSON Web Token is three base64url parts, `header.payload.signature`. The
header names the algorithm. The payload holds *claims* (`sub`, `exp`…). The signature is
`HMAC-SHA256(secret, header + "." + payload)` for HS256. Anyone can read the payload. Only a holder
of the secret can produce a valid signature, so the server can trust claims it signed itself.

**Issuing** (`core/security.py`):

```python
def create_access_token(*, user_id: int, email: str, role: Role, settings: Settings,
                        clock: Clock) -> str:
    now = clock.now()
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role.value,          # informational; authorization uses the DB role
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_ttl_minutes)).timestamp()),
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(),
                      algorithm=settings.jwt_algorithm)
```

**Verifying:**

```python
def decode_access_token(token: str, *, settings: Settings) -> int:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],   # explicit list: blocks "alg: none" attacks
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "exp", "iat", "iss"]},
        )
        return int(claims["sub"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise UnauthenticatedError("invalid or expired token") from exc
```

Security details and the tests that prove them:

| Property | Mechanism | Test |
|---|---|---|
| Unsigned tokens rejected | `algorithms=["HS256"]` explicitly; a token with `alg: none` fails | `test_unsigned_alg_none_token_is_rejected` |
| Forged tokens rejected | Signature check with the server's secret | `test_token_signed_with_another_key_is_rejected`, `test_invalid_token` (3 malformed tokens) |
| Expiry enforced | `exp` required and checked; tokens are created with an injectable clock | `test_expired_token`, `test_token_round_trip_and_expiry` |
| Weak secrets impossible | ≥ 32-character secret enforced at startup | `test_short_jwt_secret_refuses_to_start` |
| Deactivation is immediate | The user row is loaded on every request; inactive → 401 | `test_deactivated_user_is_rejected_immediately` |
| Role changes are immediate | Permissions come from the DB role, not the token's `role` claim | `test_role_comes_from_database_not_token` |
| 401 responses are standard | `WWW-Authenticate: Bearer` header | `test_missing_token` |
| Dev auth absent in prod | 404 when `env == "prod"`; `/docs` also absent | `test_dev_token_does_not_exist_in_prod` |

**Why the database, not the token, is the authority.** A JWT is valid until it expires (8 hours
here). If authorization trusted the `role` claim, a demoted or deactivated user would keep their
old powers until expiry. Loading the user costs one primary-key lookup per request, which is
cheap. Revocation is the standard weakness of stateless tokens, and this design closes it.

## 3.12 Authorization: role-based access control

`core/security.py` defines 7 roles and 30 permissions, and `ROLE_PERMISSIONS` maps each role to a
frozen set of permissions. It is the code form of the matrix in `05` §2 (reproduced in Chapter 14).

```python
def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
```

Routes declare what they need with `require_permission(Permission.X)` (§3.7). **Documentation
and code cannot drift apart:** `test_rbac_parity.py` parses the Markdown table in `05` §2 and
fails if any role or permission differs from `ROLE_PERMISSIONS`. `test_separations_of_duty`
asserts the two deliberate separations: admins cannot approve money movements, and support agents
can process refunds but cannot approve them.

RBAC answers only *who may attempt this kind of action*. *Under what conditions* is the policy
engine's job, and *has an authorized human agreed to this instance* is the approval system's
(both Phase 3). Keeping the three separate keeps each simple enough to test exhaustively.

## 3.13 Error handling

**One hierarchy** (`core/errors.py`): every intentional error is a `FlowOpsError` subclass with a
stable machine-readable `code`, an HTTP status and a title.

| Class | Code | HTTP | Used for |
|---|---|---|---|
| `ValidationFailedError` | `VALIDATION_ERROR` | 400 | Domain-level validation (request schema failures use the same code) |
| `UnauthenticatedError` | `UNAUTHENTICATED` | 401 | Missing, invalid or expired token; unknown or inactive user |
| `ForbiddenError` | `FORBIDDEN` | 403 | Role lacks a permission |
| `SelfApprovalForbiddenError` | `SELF_APPROVAL_FORBIDDEN` | 403 | Requester tries to approve their own request (Phase 3) |
| `NotFoundError` | `NOT_FOUND` | 404 | Unknown resource; dev-token in prod |
| `ConflictError` / `VersionConflictError` / `InvalidStateTransitionError` | `CONFLICT` / `VERSION_CONFLICT` / `INVALID_STATE_TRANSITION` | 409 | Concurrency and state machine violations (Phase 3) |
| `ApprovalExpiredError` | `APPROVAL_EXPIRED` | 410 | Deciding or using an expired approval (Phase 3) |
| `PolicyDeniedError` | `POLICY_DENIED` | 422 | Business policy forbids the action (Phase 3) |
| `IdempotencyKeyReusedError` | `IDEMPOTENCY_KEY_REUSED` | 422 | Same key, different body (Phase 3) |
| `DependencyUnavailableError` | `DEPENDENCY_UNAVAILABLE` | 503 | Database unreachable or at the wrong revision |

**One translation point** (`api/errors.py`) registers four handlers:

```python
@app.exception_handler(FlowOpsError)
async def _domain_error(_request: Request, exc: FlowOpsError) -> JSONResponse:
    return problem(status=exc.http_status, code=exc.code, title=exc.title,
                   detail=exc.detail, extra=exc.extra)
...
@app.exception_handler(Exception)
async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled_exception", path=request.url.path, exc_info=exc)
    return problem(status=500, code="INTERNAL_ERROR", title="Internal error",
                   detail="an unexpected error occurred")
```

The other two map Pydantic's `RequestValidationError` (to 400 without echoing input) and
Starlette's `HTTPException` (unknown routes → `404 NOT_FOUND`, wrong method → `405`). Every
response carries `type`, `title`, `status`, `detail` and `code`, with `Content-Type:
application/problem+json`.

**Why hide internals.** A stack trace or SQL error in a response tells an attacker your table
names, library versions and code paths, and helps no legitimate user. The full exception goes to
the structured log instead (`exc_info`), where the redaction processor also runs.
`test_unhandled_error_hides_internals` raises `RuntimeError("secret internal detail:
password=hunter2")` and asserts that neither `hunter2` nor `RuntimeError` reaches the client.

**Why business code never imports FastAPI.** Services will raise `PolicyDeniedError` whether
they are called from an HTTP request, the outbox worker or the benchmark runner. Only the HTTP
edge knows what a status code is.

## 3.14 Service and repository layers (Implemented · Tested, Phase 3)

The service layer is implemented in `backend/app/services/` (Chapter 11 walks through each domain). Its rules (`01` §3, `03`):

- `services/<domain>/` (sales, support, finance) holds domain operations: `create_lead`,
  `generate_invoice`, `process_refund`, and so on. Each runs **inside a transaction owned by the
  caller** (the ToolExecutor) and never commits.
- Each entity has **one transition table** (`services/<domain>/states.py`), e.g.
  `REFUND_TRANSITIONS[RefundStatus.APPROVED] == {RefundStatus.PROCESSING}`, and a single
  `transition(entity, new_status)` function that raises `InvalidStateTransitionError` for an
  illegal move. A CHECK constraint can validate a status *value*, but not a *move*:
  `processed → requested` writes a perfectly legal value. `test_state_machines.py` walks every
  (from, to) pair of every machine and parses the diagrams in `03` so code and document cannot drift.
- Services take row locks (`FOR UPDATE`) on money rows, always with `populate_existing=True`:
  re-reading a row after another transaction changed it otherwise leaves SQLAlchemy's stale copy
  in the identity map (a real bug found by the concurrency tests). Versioned optimistic locking
  covers the rest.
- Services never import `llm`, `agents` or `workflows`.

**No separate repository layer is planned.** A *repository* abstracts persistence behind an
interface (`InvoiceRepository.get(id)`), which helps when the storage might change or when tests
cannot use a real database. Here, SQLAlchemy's `Session` already is a unit of work with an
identity map, the database is fixed (PostgreSQL features such as partial indexes, `FOR UPDATE
SKIP LOCKED` and pgvector are used deliberately), and tests run against real PostgreSQL. A
repository layer would mostly add pass-through code. Services will use the session directly
with explicit queries. If a query is reused in several services, it becomes a function in the
domain module. This decision is recorded here and will be revisited if services start duplicating
query logic.

## 3.15 Structured logging

`backend/app/observability/logging.py` configures structlog so that every log line is one JSON
object:

```python
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,   # run_id / trace_id bound per request
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _redact_processor,
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ], ...)
```

**Redaction runs inside the pipeline**, not at call sites. Values under keys matching
`password|passwd|secret|token|api_key|authorization|email|phone` are replaced with
`[REDACTED]`. Email addresses, phone numbers (since 2026-12-21, with UPI ids and similar
identifiers) and `Bearer …` tokens are masked wherever they appear, even inside
a message under an innocent key. The redactor recurses into dicts and lists. The reasoning,
from the module docstring: *safety that depends on every caller remembering is not safety.*
**Tested** by `test_redact_masks_sensitive_keys_and_values` and
`test_logging_pipeline_redacts_and_emits_json`, which capture real output and parse it as JSON.

Since Phase 7, uvicorn's own access log is replaced by one structured `http_request` line, and
every line of a run carries its `run_id` (`test_observability.py`).

## 3.16 Core utilities: money, clock, text

**Money** (`core/money.py`, ADR-0011):

```python
CENT = Decimal("0.01")

def money(value: Decimal | int | str) -> Decimal:
    """Convert to a Decimal rounded to paise (2 dp, half-up). Rejects floats and bools."""
    if isinstance(value, bool | float):
        raise TypeError(f"money() does not accept {type(value).__name__}; use Decimal or str")
    ...
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)

def percentage_of(amount: Decimal, percent: Decimal) -> Decimal:
    return money(amount * percent / Decimal(100))     # percentage_of(67500, 5) == 3375.00

def apply_rate(amount: Decimal, rate: Decimal) -> Decimal:
    return money(amount * rate)                        # apply_rate(64125, 0.18) == 11542.50
```

Binary floating point cannot represent most decimal fractions: `0.1 + 0.2 == 0.30000000000000004`.
Summed over thousands of invoice lines, such errors become visible paise discrepancies, and
equality checks such as "outstanding == 0" fail. `Decimal` is exact for base-10 values, and
rounding happens explicitly, **half-up to paise**, at defined points. Passing a float is a
programming error and raises immediately (**Tested** by `test_money_rejects_floats_and_bools`).
`bool` is rejected because in Python `True` is the integer `1`. The examples in the docstrings
are the seed quote's real arithmetic (15 × ₹4,500 = ₹67,500; 5 % discount = ₹3,375; GST on
₹64,125 = ₹11,542.50), and `test_percentage_and_rate_examples_from_the_docs` checks them.

**Clock** (`core/clock.py`): a `Clock` protocol with `SystemClock` (real UTC time) and
`FrozenClock` (fixed, advanceable; requires a timezone-aware datetime and normalizes to UTC).
Every time-dependent rule (return windows, approval expiry, token expiry) takes a clock, so tests
and benchmark scenarios are deterministic. Ruff's `DTZ` rules forbid naive datetimes anywhere in
the code.

**Text** (`core/text.py`): `normalize_company_name("ABC Technologies Pvt. Ltd.") == "abc
technologies"`. The function lowercases, turns `&` into "and", strips punctuation, collapses
spaces and removes only *trailing* legal suffixes (`pvt`, `ltd`, `llp`, `inc`…). It is the key
of the unique `companies.normalized_name` constraint, which catches exact duplicates. Near
duplicates ("ABC Tech" vs "ABC Technologies") are a separate fuzzy check using a trigram index
(Phase 3), and they are escalated rather than merged.

## 3.17 Testing approach

All tests (172 at the end of Phase 2; 1,856 on 2026-12-22) run against **real PostgreSQL**, not SQLite or mocks. The constraints, partial
indexes, triggers and privileges *are* the behaviour under test, and SQLite has none of them.

- **Once per session** (`conftest._database`): drop and recreate the test schema, run the real
  Alembic migration, seed the base world. Tests exercise the same DDL as production.
- **Per test** (`_transactional_session`): open a connection, begin an outer transaction, and
  bind a session with `join_transaction_mode="create_savepoint"`. Code under test can "commit";
  those commits become savepoint releases inside the outer transaction, and everything rolls back
  when the test ends. Tests cannot see each other's data and need no cleanup. That matters
  because the application role cannot `DELETE` anything.
- **Tests connect as the application role** by default (`db` fixture), so privilege boundaries
  are tested as a side effect. `owner_db` exists for tests of what even the owner cannot do.
- **`violates(session, "ck_invoices_status_matches_amounts")`** asserts that a write is rejected
  by *exactly* the named constraint, read from `IntegrityError.orig.diag.constraint_name`. Without
  the name check, a test could pass because an unrelated constraint fired.
- **The API is tested in-process** with Starlette's `TestClient`, through the real error handlers
  and dependencies, with only the session overridden.

Lessons recorded in the DEVLOG (Appendix E) are worth knowing for interviews. A test that
updates zero rows cannot fail, because an UPDATE matching nothing never evaluates a CHECK. A
too-long test value fails on column length before reaching the constraint under test.
Sequences are not transactional, so rolled-back tests still consume business numbers.

`make check` runs ruff, `mypy --strict` (35 files) and the full suite.

## 3.18 Common failures and how to debug them

| Symptom | Likely cause | How to check |
|---|---|---|
| App refuses to start: `FLOWOPS_JWT_SECRET must be at least 32 characters` | `.env` missing or secret too short | `.env` against `.env.example` |
| `/readyz` → 503, `current_revision` ≠ `expected_revision` | Migration not applied (or code is older than the DB) | `make migrate`; `alembic current` |
| `/readyz` → 503 without revisions | Database down or wrong port | `scripts/db.sh status`; `$PGDATA/server.log`; port 5433 |
| Every request → 401 | Token from another secret (secret rotated) or expired | Decode the payload (base64) and check `exp`, `iss` |
| `permission denied for table …` | Code path connected as the app role tried DDL/DELETE, or a new table lacks grants | Default privileges in the migration; `\dp table` in psql |
| `IntegrityError` naming a `ck_…` constraint | A write violated a business invariant | The constraint name says which; see Appendix C |
| `StaleDataError` | Concurrent update of a versioned row | Expected under concurrency; Phase 3 maps it to 409 / retry |
| Tests fail at import with odd plugin errors | ROS `PYTHONPATH` leaking Python 3.10 packages | Run through `make` or `source scripts/env.sh` (it unsets `PYTHONPATH`) |
| New column works in dev but drift test fails | Model edited without a migration | Write a new Alembic revision |

## 3.19 Interview questions for this chapter

1. *Why an application factory?* Each test (and each environment) can build an independent app
   with its own settings. The prod-mode test builds an app with `env="prod"` and checks
   development endpoints vanish, without touching global state.
2. *Walk me through what happens when `/api/v1/me` is called with an expired token.*
   `get_session` opens a transaction. `HTTPBearer` extracts the token. `jwt.decode` raises
   `ExpiredSignatureError`, which becomes `UnauthenticatedError`. The domain handler returns
   `401` problem+json with `WWW-Authenticate: Bearer`, and the session rolls back and closes.
3. *Why read the role from the database if it's in the token?* Tokens cannot be revoked before
   expiry. Reading the user row on each request makes deactivation and demotion immediate for the
   cost of one primary-key lookup. Two tests prove it.
4. *What does `algorithms=["HS256"]` protect against?* The `alg: none` attack, and algorithm
   confusion in general: the server accepts only the algorithm it expects, not whatever the
   token's header claims.
5. *Explain `expire_on_commit=False` and its trade-off.* Objects stay readable after commit
   without re-querying, which is convenient for building responses. The cost is possible
   staleness, which is acceptable because the request ends right after commit.
6. *What is optimistic locking, and when is it the wrong choice?* A version column checked in the
   UPDATE's WHERE clause. A concurrent writer gets zero rows and `StaleDataError` instead of a
   lost update. It suits low-contention rows. For hot rows with money movement (invoice
   balances), pessimistic `SELECT … FOR UPDATE` is planned, because retrying a failed optimistic
   update means redoing work and may starve under contention.
7. *Why are autogenerated migrations not trusted?* In this project, review caught a missing
   import (crash) and three cycle-closing FKs that would have been silently absent. Autogenerate
   also cannot express extensions, sequences, triggers, views or grants.
8. *Why test against real PostgreSQL?* The constraints, partial unique indexes, triggers and
   privileges are the behaviour. A mock or SQLite would test something else. Savepoint-based
   isolation keeps it fast (the full suite of ~1,850 tests runs in about two minutes) and leak-free.
9. *Debugging: a test asserting a CHECK violation passes, but you suspect the constraint doesn't
   exist. How do you make the test trustworthy?* Assert the specific constraint name from
   `diag.constraint_name`, make sure the statement actually touches a row, and use a value that
   reaches the CHECK instead of failing an earlier length check. All three were real bugs in this
   project.
10. *Why doesn't the 500 handler include the exception message?* Messages can contain secrets,
    SQL or internal paths. The full exception is logged (with redaction), and the client gets a
    generic message and a stable code.
