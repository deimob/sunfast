"""Manage client accounts: `python -m cli.users <command>`."""

import argparse
import sys

from core.database import session_factory
from services import accounts


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cli.users")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="add a user and print their API key")
    create.add_argument("email")
    create.add_argument("name")
    for name, text in (
        ("rotate", "replace a user's API key"),
        ("disable", "block a user"),
        ("enable", "unblock a user"),
    ):
        commands.add_parser(name, help=text).add_argument("email")
    commands.add_parser("list", help="show all users")
    return parser


def _show_key(key: str) -> None:
    print("API key (shown only once, send it over a private channel):")
    print(key)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    with session_factory()() as session:
        try:
            match args.command:
                case "create":
                    _show_key(accounts.create_user(session, args.email, args.name))
                case "rotate":
                    _show_key(accounts.rotate_key(session, args.email))
                case "disable" | "enable":
                    accounts.set_active(session, args.email, args.command == "enable")
                    print(f"{args.email}: {args.command}d")
                case "list":
                    for user in accounts.list_users(session):
                        state = "active" if user.is_active else "disabled"
                        print(f"{user.email}\t{state}\t{user.name}")
        except accounts.AccountError as error:
            print(error, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
