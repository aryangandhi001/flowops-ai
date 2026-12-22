"""Generate handbook reference appendices from the real system.

    python scripts/handbook/generate_reference.py        (needs PostgreSQL running; `make db-up`)

Writes two Markdown files into docs/handbook/generated/:

* ``db-catalog.md``     every table, column, constraint, index, sequence, trigger, view and grant,
                        read from the PostgreSQL catalogs of the migrated test database
* ``test-inventory.md`` every test function with its docstring and number of collected cases

Reference material is generated, not hand-written, so it is complete and cannot drift from the
code. Re-run after every schema or test change (``make handbook`` does this).
"""

import ast
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "docs" / "handbook" / "generated"
sys.path.insert(0, str(REPO / "backend"))
os.environ.setdefault("FLOWOPS_ENV", "test")

from sqlalchemy import text  # noqa: E402

from app.database.session import get_engine  # noqa: E402

DOMAIN_OF_TABLE = {
    "users": "Identity",
    "companies": "Sales", "contacts": "Sales", "products": "Sales", "leads": "Sales",
    "opportunities": "Sales", "quotes": "Sales", "quote_lines": "Sales", "customers": "Sales",
    "orders": "Sales", "order_lines": "Sales",
    "support_tickets": "Support",
    "invoices": "Finance", "payments": "Finance", "payment_allocations": "Finance",
    "credit_notes": "Finance", "refund_requests": "Finance", "sim_gateway_payouts": "Finance",
    "business_policies": "Governance", "policy_documents": "Governance",
    "policy_chunks": "Governance", "approval_requests": "Governance", "escalations": "Governance",
    "workflow_runs": "Execution", "workflow_steps": "Execution", "tool_executions": "Execution",
    "llm_calls": "Execution", "domain_events": "Execution", "audit_logs": "Execution",
}
DOMAIN_ORDER = ["Identity", "Sales", "Support", "Finance", "Governance", "Execution"]


def _strip_outer(d: str) -> str:
    """Remove redundant outer parentheses: ``((a > 0))`` -> ``a > 0``."""
    while d.startswith("(") and d.endswith(")"):
        depth = 0
        for i, ch in enumerate(d):
            depth += ch == "("
            depth -= ch == ")"
            if depth == 0 and i < len(d) - 1:
                return d          # the first "(" closes early: parentheses are not redundant
        d = d[1:-1]
    return d


def _clean(definition: str) -> str:
    """Make pg_get_constraintdef output readable: drop casts PostgreSQL adds when storing it."""
    d = definition
    d = re.sub(r"\((-?\d+(?:\.\d+)?)\)::numeric", r"\1", d)
    d = re.sub(r"::(text|numeric|character varying|bigint|integer|regclass)(\[\])?", "", d)
    d = re.sub(r"= ANY \(\(?ARRAY\[(.*?)\]\)?\)", r"IN (\1)", d)
    d = re.sub(r"<> ALL \(\(?ARRAY\[(.*?)\]\)?\)", r"NOT IN (\1)", d)
    d = re.sub(r"\((\w+)\)(?=\s*(=|<>|~|IS|IN|NOT|[<>]=?|\+|-|\)|,| AND| OR))", r"\1", d)
    return d


def db_catalog() -> str:
    engine = get_engine("owner", test=True)
    with engine.connect() as c:
        def q(sql: str, **p: object) -> list:  # type: ignore[type-arg]
            return list(c.execute(text(sql), p).all())

        tables = [r[0] for r in q(
            "SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace "
            "AND relkind='r' AND relname<>'alembic_version' ORDER BY relname")]
        version = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
        pg = c.execute(text("SHOW server_version")).scalar()
        exts = q("SELECT extname, extversion FROM pg_extension WHERE extname<>'plpgsql' ORDER BY 1")

        out: list[str] = []
        w = out.append
        total_checks = c.execute(text(
            "SELECT count(*) FROM pg_constraint WHERE contype='c' "
            "AND connamespace='public'::regnamespace")).scalar()
        w(f"*Generated from the PostgreSQL {pg} catalogs of the migrated test database "
          f"(Alembic revision `{version}`) by `scripts/handbook/generate_reference.py`. "
          f"Do not edit by hand.*\n")
        w(f"**Totals:** {len(tables)} tables · {total_checks} CHECK constraints · extensions: "
          + ", ".join(f"`{n}` {v}" for n, v in exts) + ".\n")
        w("Constraint names follow one convention (`backend/app/database/base.py`): "
          "`pk_<table>`, `fk_<table>_<column>`, `uq_<table>_<columns>`, `ck_<table>_<rule>`, "
          "`ix_<table>_<columns>`. Tests assert these names, so a test can only pass when the "
          "*intended* constraint fires.\n")

        by_domain: dict[str, list[str]] = defaultdict(list)
        for t in tables:
            by_domain[DOMAIN_OF_TABLE.get(t, "Other")].append(t)

        for domain in [*DOMAIN_ORDER, "Other"]:
            if not by_domain.get(domain):
                continue
            w(f"\n## {domain} tables\n")
            for t in by_domain[domain]:
                w(f"\n### `{t}`\n")
                cols = q(
                    "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
                    "pg_get_expr(d.adbin, d.adrelid), a.attidentity, a.attgenerated "
                    "FROM pg_attribute a LEFT JOIN pg_attrdef d "
                    "ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                    "WHERE a.attrelid=CAST(:t AS regclass) AND a.attnum>0 AND NOT a.attisdropped "
                    "ORDER BY (a.attname <> 'id'), a.attnum", t=t)
                w("| Column | Type | Null | Default / generation |")
                w("|---|---|:-:|---|")
                for name, typ, notnull, default, identity, generated in cols:
                    if identity:
                        extra = "identity (always)" if identity == "a" else "identity"
                    elif generated:
                        extra = f"generated: `{default}`"
                    elif default:
                        extra = "`" + _strip_outer(_clean(default)).replace("|", "\\|") + "`"
                    else:
                        extra = ""
                    typ = typ.replace("character varying", "varchar").replace(
                        "timestamp with time zone", "timestamptz")
                    w(f"| `{name}` | {typ} | {'' if notnull else 'yes'} | {extra} |")
                cons = q(
                    "SELECT conname, contype, pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid=CAST(:t AS regclass) ORDER BY contype, conname", t=t)
                label = {"p": "Primary key", "f": "Foreign keys", "u": "Unique constraints",
                         "c": "CHECK constraints"}
                for kind in "pfuc":
                    rows = [(n, d) for n, k, d in cons if k == kind]
                    if not rows:
                        continue
                    w(f"\n**{label[kind]}** ({len(rows)})\n")
                    for n, d in rows:
                        d = _clean(d)
                        d = re.sub(r"^(PRIMARY KEY|FOREIGN KEY|UNIQUE|CHECK) ", "", d)
                        if kind == "c":
                            d = _strip_outer(d)
                        w(f"- `{n}`: `{d}`")
                idx = q(
                    "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public' "
                    "AND tablename=:t AND indexname NOT IN (SELECT conname FROM pg_constraint "
                    "WHERE conrelid=CAST(:t AS regclass)) ORDER BY indexname", t=t)
                if idx:
                    w(f"\n**Indexes** ({len(idx)}, excluding those backing PK/unique constraints)\n")
                    for n, d in idx:
                        unique = "UNIQUE " if d.startswith("CREATE UNIQUE") else ""
                        body = _clean(d.split(" ON public.", 1)[1])
                        w(f"- `{n}`: `{unique}{body}`")
                trg = q("SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger "
                        "WHERE tgrelid=CAST(:t AS regclass) AND NOT tgisinternal ORDER BY 1", t=t)
                if trg:
                    w(f"\n**Triggers** ({len(trg)})\n")
                    for n, d in trg:
                        w(f"- `{n}`: `{d.split(' TRIGGER ', 1)[1]}`")

        w("\n## Sequences\n")
        w("| Sequence | Start | Used by |")
        w("|---|---:|---|")
        for name, start in q("SELECT sequencename, start_value FROM pg_sequences "
                             "WHERE schemaname='public' AND sequencename LIKE '%number_seq' "
                             "ORDER BY 1"):
            user = q("SELECT c.relname, a.attname, pg_get_expr(d.adbin, d.adrelid) "
                     "FROM pg_attrdef d JOIN pg_class c ON c.oid=d.adrelid "
                     "JOIN pg_attribute a ON a.attrelid=d.adrelid AND a.attnum=d.adnum "
                     "WHERE pg_get_expr(d.adbin, d.adrelid) LIKE :p", p=f"%{name}%")
            used = ", ".join(f"`{r[0]}.{r[1]}` = `{_strip_outer(_clean(r[2]))}`".replace("|", "\\|")
                             for r in user)
            w(f"| `{name}` | {start} | {used} |")

        w("\n## Views\n")
        for name, definition in q("SELECT viewname, definition FROM pg_views "
                                  "WHERE schemaname='public' ORDER BY 1"):
            w(f"### `{name}`\n\n```sql\n{definition.strip()}\n```\n")

        w("\n## Functions\n")
        for name, src in q("SELECT proname, prosrc FROM pg_proc WHERE pronamespace="
                           "'public'::regnamespace AND prokind='f' AND proname LIKE 'audit%'"):
            w(f"### `{name}()`\n\n```sql\n{src.strip()}\n```\n")

        w("\n## Privileges of the application role (`flowops_app_role`)\n")
        w("| Relation | SELECT | INSERT | UPDATE | DELETE | TRUNCATE |")
        w("|---|:-:|:-:|:-:|:-:|:-:|")
        rels = tables + [r[0] for r in q("SELECT viewname FROM pg_views WHERE schemaname='public'")]
        for r in sorted(rels):
            cells = []
            for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                has = c.execute(text("SELECT has_table_privilege('flowops_app_role', :r, :p)"),
                                {"r": r, "p": p}).scalar()
                cells.append("✔" if has else "—")
            w(f"| `{r}` | " + " | ".join(cells) + " |")
        w("\nSequences: `USAGE, SELECT` (so `nextval` works, `setval` does not).")
    return "\n".join(out) + "\n"


def test_inventory() -> str:
    tests_dir = REPO / "backend" / "tests"
    collected = subprocess.run(  # nosec B603 # this interpreter, fixed arguments, no shell
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(tests_dir)],
        capture_output=True, text=True, cwd=REPO, check=False).stdout
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for line in collected.splitlines():
        if "::" in line:
            path, func = line.split("::", 1)
            counts[(Path(path).name, func.split("[", 1)[0])] += 1
    total = sum(counts.values())
    out = [f"*Generated by `scripts/handbook/generate_reference.py` from the test sources and "
           f"`pytest --collect-only`. **{total} test cases** in "
           f"{len({k[0] for k in counts})} files. Do not edit by hand.*\n",
           "A *case* is one execution: a parametrized test function contributes one case per "
           "parameter set.\n"]
    for path in sorted(tests_dir.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        n_file = sum(v for (f, _), v in counts.items() if f == path.name)
        out.append(f"\n## `{path.name}` ({n_file} cases)\n")
        doc = ast.get_docstring(tree)
        if doc:
            out.append(doc.split("\n\n")[0].replace("\n", " ") + "\n")
        out.append("| Test function | Cases | What it proves |")
        out.append("|---|---:|---|")
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                d = (ast.get_docstring(node) or "").split("\n\n")[0].replace("\n", " ")
                d = d or node.name[5:].replace("_", " ")
                out.append(f"| `{node.name}` | {counts[(path.name, node.name)]} | "
                           f"{d.replace('|', chr(92) + '|')} |")
        if path.name == "test_constraints.py":
            cases = _constraint_cases(tree)
            out.append(f"\n**The {len(cases)} CHECK constraints covered by "
                       "`test_check_constraint_rejects_violation`, one case each:** "
                       + ", ".join(f"`{c}`" for c in cases) + ".")
    return "\n".join(out) + "\n"


def _constraint_cases(tree: ast.Module) -> list[str]:
    for node in tree.body:
        target = getattr(node, "target", None) or (getattr(node, "targets", [None])[0])
        if isinstance(target, ast.Name) and target.id == "CHECK_CASES":
            return [e.elts[0].value for e in node.value.elts  # type: ignore[attr-defined]
                    if isinstance(e, ast.Tuple)]
    return []


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "db-catalog.md").write_text(db_catalog(), encoding="utf-8")
    (OUT / "test-inventory.md").write_text(test_inventory(), encoding="utf-8")
    for name in ("db-catalog.md", "test-inventory.md"):
        lines = (OUT / name).read_text(encoding="utf-8").count("\n")
        print(f"  wrote docs/handbook/generated/{name} ({lines} lines)")


if __name__ == "__main__":
    main()
