"""The permission matrix in the security document, in handbook Chapter 14 and in code is the same.

The documents are what reviewers read; ``ROLE_PERMISSIONS`` is what the API enforces. This test
parses the Markdown tables and fails on any disagreement, in either direction.
"""

import re
from pathlib import Path

import pytest

from app.core.config import REPO_ROOT
from app.core.security import ROLE_PERMISSIONS, Permission, Role

DOCS = [
    pytest.param(REPO_ROOT / "docs/architecture/05-security-approvals.md",
                 "## 2. Role-based permissions", id="05-security"),
    pytest.param(REPO_ROOT / "docs/handbook/src/14-ai-safety-and-security.md",
                 "## 14.3 RBAC", id="handbook-14"),
]


def _section(path: Path, heading: str) -> str:
    return path.read_text(encoding="utf-8").split(heading, 1)[1].split("\n## ", 1)[0]


def _matrix(section: str) -> dict[Role, set[Permission]]:
    rows = [line for line in section.splitlines() if line.startswith("|")]
    header = [c.strip() for c in rows[0].strip("|").split("|")]
    roles = [Role(name) for name in header[1:]]
    granted: dict[Role, set[Permission]] = {role: set() for role in roles}
    for row in rows[2:]:   # skip header and the |---| alignment row
        cells = [c.strip() for c in row.strip("|").split("|")]
        permissions = [Permission(p) for p in re.findall(r"`([^`]+)`", cells[0])]
        for role, cell in zip(roles, cells[1:], strict=True):
            if not cell.startswith("✔"):
                continue
            # "✔ (allocate, flag)" grants only the listed subset of the row's permissions.
            subset = re.search(r"\(([^)]*)\)", cell)
            if subset:
                words = {w.strip() for w in subset.group(1).split(",")}
                chosen = [p for p in permissions if p.value.split(".")[-1] in words]
                assert len(chosen) == len(words), f"unresolvable subset {cell!r} in {cells[0]}"
            else:
                chosen = permissions
            granted[role].update(chosen)
    return granted


@pytest.mark.parametrize(("path", "heading"), DOCS)
def test_doc_lists_every_role_and_permission(path: Path, heading: str) -> None:
    section = _section(path, heading)
    assert set(_matrix(section)) == set(Role)
    missing = [p.value for p in Permission if f"`{p.value}`" not in section]
    assert not missing, f"permissions missing from the document: {missing}"


@pytest.mark.parametrize(("path", "heading"), DOCS)
def test_doc_matrix_matches_code(path: Path, heading: str) -> None:
    doc = _matrix(_section(path, heading))
    problems = []
    for role in Role:
        in_code, in_doc = set(ROLE_PERMISSIONS[role]), doc[role]
        if extra := in_code - in_doc:
            problems.append(f"{role}: in code only {sorted(p.value for p in extra)}")
        if extra := in_doc - in_code:
            problems.append(f"{role}: in doc only {sorted(p.value for p in extra)}")
    assert not problems, "\n".join(problems)


def test_separations_of_duty() -> None:
    """The two deliberate separations stated in the document under the matrix."""
    admin = ROLE_PERMISSIONS[Role.ADMIN]
    assert not admin & {Permission.REFUND_APPROVE, Permission.CREDIT_NOTE_APPROVE,
                        Permission.QUOTE_DISCOUNT_APPROVE}
    assert Permission.REFUND_PROCESS in ROLE_PERMISSIONS[Role.SUPPORT_AGENT]
    assert Permission.REFUND_APPROVE not in ROLE_PERMISSIONS[Role.SUPPORT_AGENT]
