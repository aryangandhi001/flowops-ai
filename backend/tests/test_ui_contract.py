"""Phase 8 UI contract: the dashboard and the API cannot drift apart silently.

1. ``frontend/openapi.json`` (the input to the generated TypeScript types) must equal the API's
   current OpenAPI document; otherwise ``make frontend-types`` was not run after an API change.
2. Every API path the frontend source calls must exist in that document, with that method.
"""

import json
import re
from pathlib import Path

from app.core.config import REPO_ROOT
from app.main import create_app

FRONTEND = REPO_ROOT / "frontend"
CALL = re.compile(r"api\.(get|post)<[^>]*>\(\s*[`\"]([^`\"]+)[`\"]")
PATH_PROP = re.compile(r"path=\"(/[^\"]+)\"")


def _openapi() -> dict:  # type: ignore[type-arg]
    return create_app().openapi()


def test_the_committed_openapi_document_is_current() -> None:
    committed = json.loads((FRONTEND / "openapi.json").read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(_openapi(), sort_keys=True)), (
        "frontend/openapi.json is stale: run `make frontend-types` and commit the result")


def _template_to_route(path: str) -> str:
    """`/workflow-runs/${runId}?x=1` -> `/workflow-runs/{}`; query strings and qs(...) dropped."""
    path = path.split("?")[0].split("${qs(")[0]
    return re.sub(r"\$\{[^}]+\}", "{}", path).rstrip("/") or "/"


def _calls() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for source in (FRONTEND / "src").rglob("*.tsx"):
        text = source.read_text(encoding="utf-8")
        found |= {(m, _template_to_route(p)) for m, p in CALL.findall(text)}
        found |= {("get", _template_to_route(p)) for p in PATH_PROP.findall(text)}
    for source in (FRONTEND / "src").rglob("*.ts"):
        if source.name != "schema.ts":
            found |= {(m, _template_to_route(p)) for m, p in CALL.findall(
                source.read_text(encoding="utf-8"))}
    return found


def test_every_path_the_dashboard_calls_exists() -> None:
    routes = {(method, re.sub(r"\{[^}]+\}", "{}", path.removeprefix("/api/v1")))
              for path, ops in _openapi()["paths"].items() for method in ops}
    calls = _calls()
    assert len(calls) >= 15, calls                         # the scan really found the calls
    missing = sorted(c for c in calls if c not in routes)
    assert not missing, f"the frontend calls routes the API does not have: {missing}"


def test_generated_types_exist_for_the_dashboard() -> None:
    schema = Path(FRONTEND / "src" / "api" / "schema.ts").read_text(encoding="utf-8")
    for name in ("RunDetail", "ApprovalView", "Page_InvoiceRow_", "MetricsSummary",
                 "DirectActionResult", "ReportDetail"):
        assert f"{name}: {{" in schema, name
