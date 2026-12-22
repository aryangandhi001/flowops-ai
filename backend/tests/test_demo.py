"""The public demo (Phase 14): one-click guests, the walls around them and the scheduled reset.

Each wall has its own tests: demo mode is off unless switched on; a guest reaches listed routes
only (``app/demo/access.py``); the permission table gives guests nothing that approves, moves
money or changes master data; every text argument a guest can send is classified and the typed
text never reaches a record other visitors read (``app/demo/sandbox.py``); the reset runs only in
a database that was marked while empty (``app/demo/reset.py``); the AI spending cap holds.

API tests run as the database owner (``owner_db``), because only the owner can write the demo
marker; reset tests use a database of their own, since a reset deletes business records.
"""

import datetime as dt
import enum
import types
import typing
from collections.abc import Callable, Iterator
from typing import Any

import factories as f
import jwt
import pytest
from conftest import migrate
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine, create_engine, func, inspect, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from test_route_security import ROUTES

from app import worker
from app.api.deps import get_session, get_unit_session
from app.api.ratelimit import MemoryStore
from app.audit.chain import verify_chain
from app.core.clock import FrozenClock, SystemClock
from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationFailedError
from app.core.security import ROLE_PERMISSIONS, STAFF_ROLES, Permission, Role
from app.demo import guests
from app.demo.access import GUEST_ROUTES, route_template
from app.demo.reset import KEPT, WIPED, DemoRefusedError, is_due, reset, sync
from app.demo.sandbox import _REPLACE, GUEST_FIELDS, HIDDEN, REFERENCE, REPLACED
from app.demo.schedule import last_boundary, next_boundary
from app.main import create_app
from app.models import (
    Company,
    Contact,
    DemoInstall,
    DomainEvent,
    Enquiry,
    Lead,
    Notification,
    Order,
    SupportTicket,
    ToolExecution,
    User,
)
from app.models.enums import EnquiryStatus
from app.services.identity import accounts
from app.tools.catalog import direct_action_registry
from app.tools.common_tools import EscalateArgs

WALL = "this is not part of the public demo"
Factory = Callable[..., TestClient]


@pytest.fixture
def demo_settings(settings: Settings) -> Settings:
    # The demo runs on the real clock (the sample data's dates move to today instead).
    return settings.model_copy(update={"demo_mode": True, "frozen_now": None})


@pytest.fixture
def marked(owner_db: Session) -> DemoInstall:
    now = SystemClock().now()
    marker = DemoInstall(name="demo", marked_at=now, last_reset_at=now, resets=0)
    owner_db.add(marker)
    owner_db.flush()
    return marker


@pytest.fixture
def demo_app(owner_db: Session, demo_settings: Settings) -> Iterator[Factory]:
    """Apps with demo mode on (or ``demo_mode=False``), sharing the test's transaction."""
    clients: list[TestClient] = []

    def make(**changes: Any) -> TestClient:
        app = create_app(demo_settings.model_copy(update=changes))
        if hasattr(app.state, "rate_limiter"):
            app.state.rate_limiter.store = MemoryStore()
        app.dependency_overrides[get_session] = lambda: owner_db
        app.dependency_overrides[get_unit_session] = lambda: owner_db
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def demo(demo_app: Factory, marked: DemoInstall) -> TestClient:
    return demo_app()


def enter(client: TestClient) -> dict[str, str]:
    response = client.post("/api/v1/auth/guest")
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def staff(client: TestClient, who: str) -> dict[str, str]:
    token = client.post("/api/v1/auth/dev-token", json={"email": f"{who}@flowops.local"})
    assert token.status_code == 200, token.text
    return {"Authorization": f"Bearer {token.json()['access_token']}"}


def me(client: TestClient, headers: dict[str, str], session: Session) -> User:
    return session.get_one(User, client.get("/api/v1/me", headers=headers).json()["id"])


# --- the switch ---------------------------------------------------------------------------------

def test_demo_mode_is_off_by_default(client: TestClient) -> None:
    assert Settings.model_fields["demo_mode"].default is False
    assert client.post("/api/v1/auth/guest").status_code == 404
    assert client.get("/api/v1/auth/config").json()["demo"] is None


def test_demo_mode_refuses_a_frozen_clock_and_unlimited_production() -> None:
    with pytest.raises(ValidationError, match="real clock"):
        Settings(_env_file=None, jwt_secret="x" * 32, demo_mode=True,
                 frozen_now=dt.datetime(2026, 10, 20, tzinfo=dt.UTC))
    prod: dict[str, Any] = {
        "_env_file": None, "env": "prod", "jwt_secret": "x" * 32, "mfa_key": "m" * 32,
        "db_owner_password": "p" * 16, "db_app_password": "q" * 16, "payout_mode": "manual",
        "rate_limit_enabled": True}
    Settings(**prod, demo_mode=True)
    with pytest.raises(ValidationError, match="needs FLOWOPS_RATE_LIMIT_ENABLED"):
        Settings(**prod | {"demo_mode": True, "rate_limit_enabled": False})


def test_reset_hours_come_from_the_environment_and_must_divide_a_day(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWOPS_DEMO_RESET_HOURS", "4")
    assert Settings().demo_reset_hours == 4
    monkeypatch.setenv("FLOWOPS_DEMO_RESET_HOURS", "5")
    with pytest.raises(ValidationError):
        Settings()


def test_an_unprepared_database_lets_nobody_in(demo_app: Factory) -> None:
    response = demo_app().post("/api/v1/auth/guest")
    assert response.status_code == 503
    assert "not ready" in response.json()["detail"]


def test_guest_sessions_end_when_demo_mode_is_switched_off(demo: TestClient,
                                                           demo_app: Factory) -> None:
    headers = enter(demo)
    closed = demo_app(demo_mode=False).get("/api/v1/me", headers=headers)
    assert closed.status_code == 401
    assert closed.json()["detail"] == "the public demo is closed"


# --- the schedule -------------------------------------------------------------------------------

@pytest.mark.parametrize(("now", "hours", "last", "following"), [
    ("2026-12-22T05:59:59+00:00", 6, "2026-12-22T00:00:00+00:00", "2026-12-22T06:00:00+00:00"),
    ("2026-12-22T06:00:00+00:00", 6, "2026-12-22T06:00:00+00:00", "2026-12-22T12:00:00+00:00"),
    ("2026-12-22T23:30:00+00:00", 24, "2026-12-22T00:00:00+00:00", "2026-12-23T00:00:00+00:00"),
    ("2026-12-22T09:15:00+05:30", 1, "2026-12-22T03:00:00+00:00", "2026-12-22T04:00:00+00:00"),
])
def test_resets_happen_at_fixed_utc_times(now: str, hours: int, last: str,
                                          following: str) -> None:
    at = dt.datetime.fromisoformat(now)
    assert last_boundary(at, hours) == dt.datetime.fromisoformat(last)
    assert next_boundary(at, hours) == dt.datetime.fromisoformat(following)


# --- entering -----------------------------------------------------------------------------------

def test_one_click_gives_a_throwaway_guest_until_the_next_reset(
        demo: TestClient, demo_settings: Settings, owner_db: Session) -> None:
    response = demo.post("/api/v1/auth/guest")
    assert response.status_code == 201, response.text
    body = response.json()
    resets_at = next_boundary(SystemClock().now(), demo_settings.demo_reset_hours)
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert claims["role"] == "guest"
    assert abs(claims["exp"] - resets_at.timestamp()) <= 2
    assert 0 < body["expires_in"] <= demo_settings.demo_reset_hours * 3600
    user = owner_db.get_one(User, body["user"]["id"])
    assert (user.role, user.password_hash) == (Role.GUEST, None)
    assert user.email.endswith("@demo.invalid")
    assert set(body["user"]["permissions"]) == {p.value for p in ROLE_PERMISSIONS[Role.GUEST]}
    config = demo.get("/api/v1/auth/config").json()["demo"]
    assert dt.datetime.fromisoformat(config["resets_at"]) == resets_at
    second = demo.post("/api/v1/auth/guest").json()["user"]["id"]
    assert second != user.id                 # every visitor has an account of their own


def test_guests_cannot_sign_in_be_managed_or_hold_a_password(demo: TestClient,
                                                             owner_db: Session) -> None:
    guest = me(demo, enter(demo), owner_db)
    login = demo.post("/api/v1/auth/login", json={"email": guest.email, "password": "anything"})
    assert login.status_code == 401
    with pytest.raises(NotFoundError):
        accounts.get_user(owner_db, guest.id)
    with pytest.raises(ValidationFailedError):
        accounts.create_user(owner_db, actor=None, email="g@x.example", display_name="G",
                             role=Role.GUEST, password="a long new passphrase",
                             clock=SystemClock())
    listed = demo.get("/api/v1/admin/users", headers=staff(demo, "admin")).json()
    assert guest.id not in {row["id"] for row in listed}
    with pytest.raises(Exception, match="ck_users_guest_has_no_password"), \
            owner_db.begin_nested():
        guest.password_hash = "scrypt$x"
        owner_db.flush()


def test_new_guests_have_an_hourly_total(demo_app: Factory, marked: DemoInstall) -> None:
    app = demo_app(demo_guests_per_hour=2)
    assert [app.post("/api/v1/auth/guest").status_code for _ in range(3)] == [201, 201, 429]


# --- wall 1: the route list ---------------------------------------------------------------------

def test_the_route_list_names_real_routes_only() -> None:
    assert set(ROUTES) >= GUEST_ROUTES, sorted(GUEST_ROUTES - set(ROUTES))


@pytest.mark.parametrize(("path", "local", "full"), [
    ("/api/v1/orders/ORD-1", "/orders/{order_number}", "/api/v1/orders/{order_number}"),
    ("/api/v1/orders/ORD-1", "/api/v1/orders/{order_number}", "/api/v1/orders/{order_number}"),
    ("/api/v1/sales/leads/3/qualify", "/sales/leads/{lead_id}/qualify",
     "/api/v1/sales/leads/{lead_id}/qualify"),
    ("/api/v1/me", "/me", "/api/v1/me"),
])
def test_the_full_route_template_is_checked(path: str, local: str, full: str) -> None:
    assert route_template(path, local) == full


def test_a_guest_reaches_the_listed_routes_and_nothing_else(demo: TestClient) -> None:
    """Every signed-in route of the API, with a request that is otherwise valid."""
    headers = enter(demo)
    wrong = []
    logout = ("POST", "/api/v1/auth/logout")       # last: it ends the session
    for method, path in [*sorted(set(ROUTES) - {logout}), logout]:
        rule = ROUTES[(method, path)]
        response = demo.request(method, rule.url, headers=headers,
                                json=rule.body if method in ("POST", "PATCH") else None)
        walled = response.status_code == 403 and response.json().get("detail") == WALL
        if walled == ((method, path) in GUEST_ROUTES):
            wrong.append(f"{method} {path}: {response.status_code} {response.text[:120]}")
    assert not wrong, "\n".join(wrong)


# --- wall 2: the permission table ---------------------------------------------------------------

def test_guests_hold_nothing_that_approves_moves_money_or_changes_master_data() -> None:
    granted = ROLE_PERMISSIONS[Role.GUEST]
    risky = {p for p in Permission if p.value.endswith(".approve") or p.value.split(".")[0] in (
        "payment", "invoice", "credit_note", "customer", "catalog", "enquiry", "user", "policy",
        "audit")} | {Permission.ORDER_FULFIL, Permission.ORDER_CANCEL,
                     Permission.LOGISTICS_SIMULATE, Permission.ESCALATION_ACKNOWLEDGE,
                     Permission.ESCALATION_RESOLVE}
    assert not granted & risky, sorted(p.value for p in granted & risky)
    assert Role.GUEST not in STAFF_ROLES and Role.SYSTEM not in STAFF_ROLES


def test_no_case_is_routed_to_guests_and_the_model_prompt_is_unchanged() -> None:
    with pytest.raises(ValidationError):
        EscalateArgs(entity_type="order", entity_id="ORD-1", reason_code="policy_conflict",
                     assigned_role="guest")
    enum_ = EscalateArgs.model_json_schema()["properties"]["assigned_role"]["enum"]
    assert enum_ == [r.value for r in Role if r != Role.GUEST]


# --- wall 3: typed text -------------------------------------------------------------------------

def _text_fields(model: type[BaseModel], prefix: str = "") -> set[str]:
    found: set[str] = set()
    for name, field in model.model_fields.items():
        found |= _walk(field.annotation, prefix + name)
    return found


def _walk(kind: Any, name: str) -> set[str]:
    origin = typing.get_origin(kind)
    if origin is typing.Annotated:
        return _walk(typing.get_args(kind)[0], name)
    if origin in (typing.Union, types.UnionType, list, tuple, set, frozenset):
        return set().union(*(_walk(a, name) for a in typing.get_args(kind) if a is not Ellipsis))
    if origin is typing.Literal or not isinstance(kind, type):
        return set()
    if issubclass(kind, BaseModel):
        return _text_fields(kind, name + ".")
    if issubclass(kind, str) and not issubclass(kind, enum.Enum):
        return {name}
    return set()


def test_every_text_argument_a_guest_can_send_is_classified() -> None:
    registry = direct_action_registry()
    reachable = {n for n in registry.names()
                 if registry.get(n).permission in ROLE_PERMISSIONS[Role.GUEST]}  # type: ignore[union-attr]
    assert set(GUEST_FIELDS) <= reachable
    for tool, fields in GUEST_FIELDS.items():
        spec = registry.get(tool)
        assert spec is not None
        assert set(fields) == _text_fields(spec.input_model), f"classify {tool}'s text fields"
        assert set(fields.values()) <= {REFERENCE, REPLACED}
        assert (REPLACED in fields.values()) == (tool in _REPLACE), tool
    # Reachable but unlisted tools (manual payouts) are refused: see the next test.
    assert reachable - set(GUEST_FIELDS) == {"record_refund_payout"}


def test_an_unlisted_tool_is_refused_for_guests(demo: TestClient, owner_db: Session) -> None:
    from app.demo.sandbox import GuestSafeExecutor
    from app.policies.engine import load_active_policies

    guest = me(demo, enter(demo), owner_db)
    payout = ROUTES[("POST", "/api/v1/finance/refunds/{refund_number}/payout")].body
    out = GuestSafeExecutor(direct_action_registry(), clock=SystemClock()).execute(
        owner_db, tool="record_refund_payout", actor=guest,
        run_id=f.make_run(owner_db, actor_user_id=guest.id).id,
        policies=load_active_policies(owner_db), plan_step="direct",
        args={"refund_number": "RF-1001", **payout})
    assert (out.error_code, out.detail) == ("FORBIDDEN", WALL)


def test_typed_text_never_reaches_records_other_visitors_read(demo: TestClient,
                                                              owner_db: Session) -> None:
    headers = enter(demo)
    lead = demo.post("/api/v1/sales/leads", headers=headers, json={
        "company_name": "Ramesh Secret Traders", "product_sku": "HW-SCN",
        "contact_name": "Ramesh Kumar", "contact_email": "ramesh@private.example",
        "industry": "Spices", "company_domain": "private.example", "source": "friend"})
    assert lead.status_code == 201, lead.text
    row = owner_db.get_one(Lead, lead.json()["result"]["lead_id"])
    company = owner_db.get_one(Company, row.company_id)
    assert company.name.startswith("Demo Company ") and company.domain is None
    assert (company.industry, row.source) == (None, "demo")
    contact = owner_db.get_one(Contact, row.contact_id)
    assert (contact.full_name, contact.email.endswith("@demo.invalid")) == ("Demo Contact", True)
    ticket = demo.post("/api/v1/support/tickets", headers=headers, json={
        "channel": "portal", "subject": "Call me on 98111 22333",
        "description": "My name is Ramesh"})
    assert ticket.status_code == 201, ticket.text
    stored = owner_db.scalars(select(SupportTicket).where(
        SupportTicket.ticket_number == ticket.json()["result"]["ticket_number"])).one()
    assert (stored.subject, stored.description) == ("Ticket from a demo visitor", HIDDEN)
    kept = " ".join(str(t.args_redacted) for t in owner_db.scalars(select(ToolExecution).where(
        ToolExecution.actor_user_id == row.created_by)))
    assert "Ramesh" not in kept and "98111" not in kept


def test_staff_on_a_demo_server_are_not_sandboxed(demo: TestClient, owner_db: Session) -> None:
    lead = demo.post("/api/v1/sales/leads", headers=staff(demo, "sales.rep1"), json={
        "company_name": "Lakshmi Agro Exports", "product_sku": "HW-SCN"})
    assert lead.status_code == 201, lead.text
    row = owner_db.get_one(Lead, lead.json()["result"]["lead_id"])
    assert owner_db.get_one(Company, row.company_id).name == "Lakshmi Agro Exports"


def test_guests_keep_off_each_others_and_the_websites_records(demo: TestClient,
                                                              owner_db: Session) -> None:
    first, second = enter(demo), enter(demo)
    lead = demo.post("/api/v1/sales/leads", headers=first, json={
        "company_name": "First Visitor Co", "product_sku": "HW-SCN"}).json()["result"]["lead_id"]
    other = demo.post(f"/api/v1/sales/leads/{lead}/qualify", headers=second)
    assert other.status_code == 403
    assert other.json()["detail"] == "this record belongs to another visitor of the demo"
    assert demo.post(f"/api/v1/sales/leads/{lead}/qualify", headers=first).status_code == 201
    system = f.user_id(owner_db, "system@flowops.local")
    website = f.make_lead(owner_db, created_by=system)
    held = demo.post(f"/api/v1/sales/leads/{website.id}/qualify", headers=second)
    assert held.status_code == 403
    assert "website enquiry" in held.json()["detail"]


def test_a_demo_servers_enquiries_name_no_one_in_shared_records(demo_app: Factory,
                                                                marked: DemoInstall,
                                                                owner_db: Session) -> None:
    site = demo_app(public_enquiries_enabled=True)
    sent = site.post("/api/v1/public/enquiries", json={
        "name": "Leela Fernandes", "company": "Northwind Foods", "email": "leela@nw.example",
        "product_sku": "HW-SCN", "quantity": 3, "message": "Two shops in March"})
    assert sent.status_code == 202, sent.text
    enquiry = owner_db.scalars(select(Enquiry).where(
        Enquiry.reference == sent.json()["reference"])).one()
    assert enquiry.hide_identity


# --- limits and the AI spending cap -------------------------------------------------------------

def test_one_address_has_an_hourly_write_budget_for_all_its_guests(demo_app: Factory,
                                                                   marked: DemoInstall) -> None:
    app = demo_app(rate_limit_enabled=True, demo_writes_per_hour=2)
    statuses = [app.post("/api/v1/support/tickets", headers=enter(app), json={
        "channel": "portal", "subject": "s", "description": "d"}).status_code for _ in range(3)]
    assert statuses == [201, 201, 429]          # a fresh guest account does not reset it
    rep = app.post("/api/v1/sales/leads", headers=staff(app, "sales.rep1"),
                   json={"company_name": "Staff Lead Co", "product_sku": "HW-SCN"})
    assert rep.status_code == 201               # staff are not counted against it


def test_model_runs_of_guests_are_capped(demo_app: Factory, marked: DemoInstall,
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    # A model is configured (so runs count); the run itself gets none and ends at once.
    monkeypatch.setattr("app.api.routes.workflow_runs.client_from_settings", lambda _: None)
    app = demo_app(llm_provider="scripted", demo_ai_runs_per_hour=1)
    headers = enter(app)

    def run(config: str) -> Any:
        return app.post("/api/v1/workflow-runs", headers=headers,
                        json={"request_text": "Where is ORD-1001?", "system_config": config})

    assert run("basic_llm").status_code == 201
    capped = run("basic_llm")
    assert capped.status_code == 429 and "rules engine" in capped.json()["detail"]
    assert run("deterministic").status_code == 201
    nobody = demo_app(llm_provider="scripted", demo_ai_runs_per_day=0)
    assert nobody.post("/api/v1/workflow-runs", headers=enter(nobody), json={
        "request_text": "hi", "system_config": "basic_llm"}).status_code == 429


# --- the reset ----------------------------------------------------------------------------------

def test_every_table_is_either_wiped_or_kept(owner_engine: Engine) -> None:
    tables = set(inspect(owner_engine).get_table_names()) - {"alembic_version"}
    assert not set(WIPED) & set(KEPT)
    assert set(WIPED) | set(KEPT) == tables, (sorted(tables - set(WIPED) - set(KEPT)),
                                              sorted((set(WIPED) | set(KEPT)) - tables))


def test_the_application_role_can_read_the_marker_but_never_write_it(db: Session) -> None:
    assert db.scalar(select(func.count()).select_from(DemoInstall)) == 0
    for statement in ("INSERT INTO demo_install VALUES ('demo', now(), now(), 0)",
                      "UPDATE demo_install SET resets = 1"):
        with pytest.raises(ProgrammingError, match="permission denied"), db.begin_nested():
            db.execute(text(statement))


def test_the_worker_does_nothing_without_demo_mode_or_a_marker(db: Session,
                                                               demo_settings: Settings,
                                                               settings: Settings) -> None:
    clock = SystemClock()
    assert worker.demo_reset(db, settings, clock, test=True) is False
    assert worker.demo_reset(db, demo_settings, clock, test=True) is False
    assert not is_due(db, settings=demo_settings, now=clock.now())


@pytest.fixture
def own_db(settings: Settings) -> Iterator[Engine]:
    """An empty, migrated database of its own (the owner's engine): a reset deletes records."""
    name = f"{settings.db_test_name}_demo"
    admin = create_engine(settings.database_url(role="owner").set(database="postgres"),
                          isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(settings.database_url(role="owner").set(database=name),
                           poolclass=NullPool)
    try:
        migrate(engine)
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        admin.dispose()


def _count(engine: Engine, model: Any, *where: Any) -> int:
    with Session(engine) as s:
        return int(s.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def test_only_an_empty_database_becomes_a_demo(own_db: Engine, demo_settings: Settings,
                                               settings: Settings) -> None:
    clock = SystemClock()
    off = settings.model_copy(update={"demo_mode": False})
    assert sync(own_db, settings=off, clock=clock) == "demo mode is off"
    with pytest.raises(DemoRefusedError, match="FLOWOPS_DEMO_MODE is off"):
        reset(own_db, settings=off, clock=clock)
    with pytest.raises(DemoRefusedError, match="never marked"):
        reset(own_db, settings=demo_settings, clock=clock)

    assert "marked this empty database" in sync(own_db, settings=demo_settings, clock=clock)
    assert "is a demo" in sync(own_db, settings=demo_settings, clock=clock)
    # The sample world is moved to today: its newest order is as old as on its reference date.
    with Session(own_db) as s:
        newest = s.scalar(select(func.max(Order.ordered_at)))
        assert newest is not None
        assert abs((newest.date() - dt.datetime.now(dt.UTC).date()).days) <= 10

    assert "marker was removed" in sync(own_db, settings=off, clock=clock)
    with pytest.raises(DemoRefusedError, match="never marked"):
        reset(own_db, settings=demo_settings, clock=clock)
    with pytest.raises(DemoRefusedError, match="already holds records"):
        sync(own_db, settings=demo_settings, clock=clock)     # never again: it has records


def test_a_reset_deletes_what_visitors_did_and_keeps_the_rest(own_db: Engine,
                                                              demo_settings: Settings) -> None:
    clock = SystemClock()
    sync(own_db, settings=demo_settings, clock=clock)
    leads_before = _count(own_db, Lead)
    with Session(own_db) as s, s.begin():
        guest = guests.enter(s, clock=clock)
        f.make_lead(s, created_by=guest.id)
        f.make_notification(s)
        recent = f.make_enquiry(s, status=EnquiryStatus.QUOTE_DRAFTED,
                                lead_id=s.scalar(select(func.min(Lead.id))))
        waiting = f.make_enquiry(s)
        guest_id, kept = guest.id, (recent.id, waiting.id)
    assert _count(own_db, Lead) == leads_before + 1
    assert not reset(own_db, settings=demo_settings, clock=clock, only_if_due=True)  # not due

    report = reset(own_db, settings=demo_settings, clock=clock)
    assert report is not None and report.redrafted == 2
    assert _count(own_db, User, User.id == guest_id) == 0
    assert _count(own_db, Lead) == leads_before                  # the sample leads, again
    assert _count(own_db, Notification, Notification.kind == "test") == 0
    with Session(own_db) as s:
        rows = s.scalars(select(Enquiry).where(Enquiry.id.in_(kept))).all()
        assert {(r.status, r.lead_id) for r in rows} == {(EnquiryStatus.RECEIVED, None)}
        events = s.scalars(select(DomainEvent.aggregate_id).where(
            DomainEvent.event_type == "enquiry.received")).all()
        assert sorted(events) == sorted(kept)                    # prepared again by the worker
        marker = s.get_one(DemoInstall, "demo")
        assert marker.resets == 1
        assert verify_chain(s).ok                                # the audit chain starts anew
        assert _count(own_db, User, User.role == Role.ADMIN) >= 1
    later = FrozenClock(next_boundary(clock.now(), demo_settings.demo_reset_hours))
    with Session(own_db) as s:
        assert is_due(s, settings=demo_settings, now=later.now())
    assert reset(own_db, settings=demo_settings, clock=later, only_if_due=True) is not None
