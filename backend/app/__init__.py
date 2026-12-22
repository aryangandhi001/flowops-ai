"""FlowOps AI backend."""

if not __debug__:
    # ``python -O`` removes every ``assert``. Ours state facts the next lines rely on ("the plan
    # has a remedy"), so running without them is refused instead of being almost always fine.
    raise RuntimeError("FlowOps must not run with python -O or PYTHONOPTIMIZE")

# The release version. pyproject.toml, frontend/package.json and CHANGELOG.md must agree
# (tests/test_version.py); /healthz and /api/v1/auth/config report it.
__version__ = "1.2.0"
