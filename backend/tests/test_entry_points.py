"""Every command-line entry point runs as a real process (final review, minor M6).

Each is executed with ``python -m`` exactly as an operator, the Makefile or the containers run it,
against the test database, so argument parsing, settings loading and the ``__main__`` block are
covered, not only the functions behind them. All commands here are idempotent on a seeded
database.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def run(*args: str, env: dict[str, str] | None = None, timeout: int = 120
        ) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", *args], cwd=BACKEND, capture_output=True,
                          text=True, timeout=timeout,
                          env={**os.environ, "FLOWOPS_ENV": "test", **(env or {})}, check=False)


def test_seed_is_idempotent_on_a_seeded_database() -> None:
    r = run("app.seed", "--test")
    assert r.returncode == 0, r.stderr
    assert "nothing to do" in r.stdout


def test_production_seed_loads_policies_only_and_is_idempotent() -> None:
    r = run("app.seed", "--test", "--policies-only")
    assert r.returncode == 0, r.stderr
    assert "nothing to do" in r.stdout


def test_checkpoint_setup_is_idempotent() -> None:
    r = run("app.workflows.config_c.checkpoint", "--setup", "--test")
    assert r.returncode == 0, r.stderr
    assert "checkpoint tables ready" in r.stdout


def test_worker_runs_one_tick_and_exits() -> None:
    r = run("app.worker", "--once")
    assert r.returncode == 0, r.stderr


def test_benchmark_manifest_check_passes() -> None:
    r = run("app.evaluation.cli", "manifest", "--check")
    assert r.returncode == 0, r.stdout + r.stderr


def test_benchmark_validate_one_scenario() -> None:
    r = run("app.evaluation.cli", "validate", "--scenario", "SUP-001", timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("module", ["app.admin", "app.evaluation.cli", "app.seed",
                                    "app.worker", "app.retrieval.ingest",
                                    "app.retrieval.evaluate"])
def test_help_works(module: str) -> None:
    r = run(module, "--help")
    assert r.returncode == 0, r.stderr
    assert "usage" in r.stdout.lower()


def test_admin_list_users_reads_the_database() -> None:
    r = run("app.admin", "--test", "list-users")
    assert r.returncode == 0, r.stderr
    assert "admin@flowops.local" in r.stdout and "system@flowops.local" not in r.stdout


def test_admin_without_a_terminal_or_password_refuses() -> None:
    env = {k: v for k, v in os.environ.items() if k != "FLOWOPS_ADMIN_PASSWORD"}
    r = subprocess.run([sys.executable, "-m", "app.admin", "--test", "create-admin", "--email",
                        "nobody@acme.example", "--name", "Nobody"], cwd=BACKEND,
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                       env={**env, "FLOWOPS_ENV": "test"}, check=False)
    assert r.returncode != 0 and "FLOWOPS_ADMIN_PASSWORD" in (r.stdout + r.stderr)


def test_api_app_factory_imports_in_production_mode() -> None:
    code = ("from app.core.config import Settings; from app.main import create_app; "
            "import os; s = Settings(env='prod', payout_mode='manual', jwt_secret='p' * 40, "
            "mfa_key='m' * 40, db_owner_password='o' * 20, db_app_password='a' * 20); "
            "app = create_app(s); "
            "assert app.docs_url is None; "
            "assert '/api/v1/auth/login' in app.openapi()['paths']; "
            "assert '/api/v1/auth/dev-token' in app.openapi()['paths']; print('ok')")
    r = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                       timeout=60, env={**os.environ, "FLOWOPS_ENV": "prod",
                                        "FLOWOPS_PAYOUT_MODE": "manual",
                                        "FLOWOPS_MFA_KEY": "m" * 40,
                                        "FLOWOPS_FROZEN_NOW": ""}, check=False)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr
