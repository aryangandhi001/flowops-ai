"""Operator commands for a deployed instance (run inside the api container, or locally).

    python -m app.admin create-admin --email you@company.com --name "Your Name"
    python -m app.admin create-user  --email a@company.com --name "A" --role support_agent
    python -m app.admin reset-password --email you@company.com
    python -m app.admin unlock --email you@company.com
    python -m app.admin reset-mfa --email you@company.com
    python -m app.admin list-users

Passwords are read from ``FLOWOPS_ADMIN_PASSWORD`` if set (for automation, e.g. CI), otherwise
asked twice on the terminal without echo. They are never accepted as command-line arguments,
which would leave them in shell history and the process list.

``create-admin`` and ``reset-password`` set the operator's own password (no forced change);
``create-user`` sets a temporary one that the user must change at first sign-in. ``reset-mfa``
clears two-step sign-in for someone who lost their phone and recovery codes (they set it up again
at next sign-in). Every command
writes an audit row with the system as actor. Uses the application database role.
"""

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from app.core.clock import SystemClock
from app.core.errors import FlowOpsError
from app.core.security import STAFF_ROLES, Role
from app.database.session import get_engine, session_scope
from app.models import User
from app.services.identity import accounts, mfa

PASSWORD_ENV = "FLOWOPS_ADMIN_PASSWORD"  # nosec B105 # the variable's name, not a password


def _password(prompt: str) -> str:
    from_env = os.environ.get(PASSWORD_ENV)
    if from_env:
        return from_env
    if not sys.stdin.isatty():
        raise SystemExit(f"no terminal: set {PASSWORD_ENV} to pass the password")
    first = getpass.getpass(f"{prompt}: ")
    if first != getpass.getpass("Repeat it: "):
        raise SystemExit("the two passwords differ")
    return first


def _user_id(session: object, email: str) -> int:
    user = accounts.find_user(session, email)  # type: ignore[arg-type]
    if user is None:
        raise SystemExit(f"no account with email {email}")
    return user.id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.admin", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--test", action="store_true", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("create-admin", "create-user"):
        p = sub.add_parser(name)
        p.add_argument("--email", required=True)
        p.add_argument("--name", required=True)
        if name == "create-user":
            p.add_argument("--role", required=True,
                           choices=sorted(r.value for r in accounts.ASSIGNABLE_ROLES))
    for name in ("reset-password", "unlock", "reset-mfa"):
        sub.add_parser(name).add_argument("--email", required=True)
    sub.add_parser("list-users")
    args = parser.parse_args(argv)

    clock = SystemClock()
    try:
        with session_scope(get_engine("app", test=args.test)) as session:
            if args.command == "create-admin":
                user = accounts.create_user(
                    session, actor=None, email=args.email, display_name=args.name,
                    role=Role.ADMIN, password=_password("Password for the admin"), clock=clock,
                    must_change_password=False)
                print(f"created admin {user.email} (id {user.id})")
            elif args.command == "create-user":
                user = accounts.create_user(
                    session, actor=None, email=args.email, display_name=args.name,
                    role=Role(args.role), password=_password("Temporary password"), clock=clock)
                print(f"created {user.role.value} {user.email} (id {user.id}); "
                      "they must change the password at first sign-in")
            elif args.command == "reset-password":
                user = accounts.reset_password(session, actor=None,
                                               user_id=_user_id(session, args.email),
                                               new_password=_password("New password"),
                                               clock=clock)
                print(f"password set for {user.email}; their other sessions are signed out")
            elif args.command == "unlock":
                user = accounts.unlock(session, actor=None,
                                       user_id=_user_id(session, args.email), clock=clock)
                print(f"unlocked {user.email}")
            elif args.command == "reset-mfa":
                user = mfa.admin_reset(session, actor=None,
                                       user_id=_user_id(session, args.email), clock=clock)
                print(f"two-step sign-in cleared for {user.email}; they are signed out and set "
                      "it up again at next sign-in")
            else:
                for u in session.scalars(select(User).where(User.role.in_(STAFF_ROLES))
                                         .order_by(User.email)):
                    flags = [f for f, on in (("inactive", not u.is_active),
                                             ("no-password", u.password_hash is None),
                                             ("must-change", u.must_change_password),
                                             ("locked", u.locked_until is not None),
                                             ("mfa", u.mfa_enabled_at is not None)) if on]
                    print(f"{u.id:>5}  {u.email:<40} {u.role.value:<16} {' '.join(flags)}")
    except FlowOpsError as exc:
        print(f"error: {exc.detail}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
