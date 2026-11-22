"""One release version everywhere: the backend, the dashboard, the changelog and /healthz."""

import json
import re
import tomllib

from fastapi.testclient import TestClient

from app import __version__
from app.core.config import REPO_ROOT


def test_pyproject_package_json_and_changelog_agree_with_the_backend() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    first_release = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    assert pyproject["project"]["version"] == __version__
    assert package["version"] == __version__
    assert first_release is not None and first_release.group(1) == __version__, (
        "CHANGELOG.md's newest entry must be the current version")


def test_liveness_reports_the_version(client: TestClient) -> None:
    assert client.get("/healthz").json()["version"] == __version__
