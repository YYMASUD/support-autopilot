from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from app.config import get_settings
from app.db import make_engine, make_session_factory
from app.models import Base, User
from app.services.users import UserError, create_user


def create_user_command(args: argparse.Namespace) -> int:
    password = args.password or getpass.getpass("Password: ")
    if not args.password:
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("error: passwords do not match", file=sys.stderr)
            return 1

    settings = get_settings()
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)
    factory = make_session_factory(engine)

    with factory() as session:
        try:
            user = create_user(
                session,
                email=args.email,
                name=args.name,
                password=password,
                role=args.role,
            )
        except UserError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"created {user.role} {user.email}")
    return 0


def list_users_command(_: argparse.Namespace) -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)
    factory = make_session_factory(engine)

    with factory() as session:
        users = list(session.scalars(select(User).order_by(User.created_at)))
        if not users:
            print("no users yet")
            return 0
        for user in users:
            status = "active" if user.active else "disabled"
            print(f"{user.email}\t{user.role}\t{status}\t{user.name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-user", help="Create an inbox user")
    create.add_argument("--email", required=True)
    create.add_argument("--name", default="")
    create.add_argument("--role", choices=["owner", "agent"], default="agent")
    create.add_argument(
        "--password",
        default=None,
        help="Password (omit to be prompted; prompting is safer)",
    )
    create.set_defaults(func=create_user_command)

    listing = subparsers.add_parser("list-users", help="List inbox users")
    listing.set_defaults(func=list_users_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
