"""Manage who can sign in: `python -m cli.users <command>`."""

import argparse
import sys

from core.database import session_factory
from services import accounts


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cli.users")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("add-company", help="add a client company").add_argument("name")
    create = commands.add_parser("create", help="add a user; prints the access code")
    create.add_argument("email")
    create.add_argument("name")
    create.add_argument("--role", required=True, choices=accounts.ROLES)
    create.add_argument("--company", help="company name; required for clients")
    create.add_argument("--code", help="use this access code instead of a generated one")
    reset = commands.add_parser("reset-code", help="replace a user's access code")
    reset.add_argument("email")
    reset.add_argument("--code", help="use this access code instead of a generated one")
    for name, text in (("disable", "block a user"), ("enable", "unblock a user")):
        commands.add_parser(name, help=text).add_argument("email")
    commands.add_parser("list", help="show all users")
    return parser


def _show_code(code: str, generated: bool) -> None:
    if generated:
        print("Access code (shown only once, send it over a private channel):")
        print(code)
    else:
        print("Access code saved.")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    with session_factory()() as session:
        try:
            match args.command:
                case "add-company":
                    accounts.add_company(session, args.name)
                    print(f"Company added: {' '.join(args.name.split())}")
                case "create":
                    code = accounts.create_user(
                        session, args.email, args.name, args.role, args.company, args.code
                    )
                    _show_code(code, args.code is None)
                case "reset-code":
                    code = accounts.reset_code(session, args.email, args.code)
                    _show_code(code, args.code is None)
                case "disable" | "enable":
                    accounts.set_active(session, args.email, args.command == "enable")
                    print(f"{args.email}: {args.command}d")
                case "list":
                    for user in accounts.list_users(session):
                        state = "active" if user.is_active else "disabled"
                        print(f"{user.email}\t{state}\t{user.role}\t{user.name}")
        except accounts.AccountError as error:
            print(error, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
