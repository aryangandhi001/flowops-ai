"""Seed a database:  python -m app.seed [--test]

Uses the owner role (see ``loader.py``). Safe to run repeatedly.
"""

import argparse

from app.database.session import get_engine, session_scope
from app.seed.loader import seed_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed policies and the synthetic base world")
    parser.add_argument("--test", action="store_true", help="seed the test database")
    args = parser.parse_args()

    with session_scope(get_engine("owner", test=args.test)) as session:
        created = seed_database(session)
    if created:
        for table, count in sorted(created.items()):
            print(f"  {table:<22} +{count}")
    else:
        print("  nothing to do (already seeded)")


if __name__ == "__main__":
    main()
