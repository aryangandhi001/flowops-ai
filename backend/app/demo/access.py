"""The routes a demo guest may call. Everything else answers 403, including routes added later.

This is the outer of two walls. The inner one is the permission table (``core/security.py``) that
every tool call and most reads check; a mistake in one is still stopped by the other.
"""

from app.core.errors import ForbiddenError

_API = "/api/v1"
GUEST_ROUTES: frozenset[tuple[str, str]] = frozenset(
    (method, _API + path) for method, paths in {
        "GET": (
            "/me", "/search", "/workflow-runs", "/workflow-runs/{run_id}",   # own runs only
            "/approvals", "/approvals/{approval_id}", "/escalations",
            "/sales/leads", "/sales/opportunities", "/sales/quotes", "/sales/quotes/{quote_number}",
            "/orders", "/orders/{order_number}", "/support/tickets",
            "/finance/invoices", "/finance/refunds", "/finance/refunds/{refund_number}",
            "/finance/credit-notes", "/catalog/products", "/companies", "/companies/{company_id}",
            "/benchmark/reports", "/benchmark/reports/{report_id}"),         # published results
        "POST": (
            "/auth/logout", "/workflow-runs", "/sales/leads", "/sales/leads/{lead_id}/qualify",
            "/sales/leads/{lead_id}/opportunity", "/sales/opportunities/{opportunity_id}/quotes",
            "/sales/quotes/{quote_number}/issue", "/sales/quotes/{quote_number}/accept",
            "/support/tickets", "/finance/refunds", "/finance/refunds/{refund_number}/process",
            "/finance/refunds/{refund_number}/settle"),
    }.items() for path in paths)


def route_template(path: str, local_template: str) -> str:
    """The full template of the matched route, e.g. ``/api/v1/orders/{order_number}``.

    FastAPI (0.16x) keeps an included router's routes with their own, unprefixed template
    (``/orders/{order_number}``), so the prefix is taken from the requested path: the template's
    segments are the path's last ones (no parameter here spans a ``/``). Older versions give the
    full template, and then the prefix is empty.
    """
    kept = path.split("/")[: max(0, path.count("/") - local_template.count("/")) + 1]
    return "/".join(kept).rstrip("/") + local_template


def check_guest_route(method: str, route: str) -> None:
    """``route`` is the route's full template (``/api/v1/orders/{order_number}``), not the
    requested path, so no spelling of a URL changes what is checked."""
    if (method, route) not in GUEST_ROUTES:
        raise ForbiddenError("this is not part of the public demo")
