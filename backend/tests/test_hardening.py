"""Start-up refusals, two of them behind rules of the static security scan (`make scan`, bandit).

* B101 (``assert``) is switched off because the app refuses to run without its asserts.
* B310 (``urlopen`` also opens ``file:`` and ``ftp:``) is accepted because Settings refuses any
  outbound address that is not http(s).
"""

import os
import subprocess
import sys
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import REPO_ROOT, Settings

OUTBOUND = ("llm_base_url", "embedding_base_url", "alert_webhook_url", "healthcheck_ping_url",
            "backup_ping_url")


@pytest.mark.parametrize(("args", "env"), [(["-O"], {}), ([], {"PYTHONOPTIMIZE": "1"})])
def test_the_app_refuses_to_run_without_its_asserts(args: list[str], env: dict[str, str]) -> None:
    done = subprocess.run([sys.executable, *args, "-c", "import app"], capture_output=True,
                          text=True, cwd=REPO_ROOT / "backend", check=False,
                          env={**os.environ, **env})
    assert done.returncode != 0 and "must not run with python -O" in done.stderr


@pytest.mark.parametrize("name", OUTBOUND)
@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "example.com/hook",
                                 "FILE:///etc/passwd", " http://example.com"])
def test_outbound_addresses_must_be_http(name: str, url: str) -> None:
    fields: dict[str, Any] = {name: url}
    with pytest.raises(ValidationError, match="must start with http") as caught:
        Settings(**fields)
    assert url not in str(caught.value)              # a webhook address is itself a secret


@pytest.mark.parametrize("fields", [
    {"jwt_secret": "short-real-secret"},
    {"env": "prod", "db_owner_password": "short-real-secret", "llm_provider": "scripted"}])
def test_refused_settings_do_not_print_the_secret(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(**fields)
    assert "short-real-secret" not in str(caught.value)


@pytest.mark.parametrize("name", OUTBOUND)
@pytest.mark.parametrize("url", ["", "http://localhost:11434/v1", "HTTPS://hooks.example.com/T0"])
def test_web_addresses_and_unset_ones_are_accepted(name: str, url: str) -> None:
    fields: dict[str, Any] = {name: url}
    Settings(**fields)
