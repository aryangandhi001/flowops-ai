"""Seed a database:  python -m app.seed [--test] [--policies-only]

Uses the owner role (see ``loader.py``). Safe to run repeatedly.

``--policies-only`` is for production: it loads the business policies (refund limits, discount
approvals, ...) that the workflows need, and **none** of the synthetic demo world (fake users,
companies, orders). Accounts are then created with ``python -m app.admin``.
"""

import argparse

from app.database.session import get_engine, session_scope
from app.seed.loader import seed_database, seed_policies


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed policies and the synthetic base world")
    parser.add_argument("--test", action="store_true", help="seed the test database")
    parser.add_argument("--policies-only", action="store_true",
                        help="production: business policies only, no demo world")
    args = parser.parse_args()

    with session_scope(get_engine("owner", test=args.test)) as session:
        created = seed_policies(session) if args.policies_only else seed_database(session)
    if created:
        for table, count in sorted(created.items()):
            print(f"  {table:<22} +{count}")
    else:
        print("  nothing to do (already seeded)")


if __name__ == "__main__":
    main()
