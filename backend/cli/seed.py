"""Load demo data: `python -m cli.seed <file.json>`. Adds what is missing, changes nothing."""

import json
import sys
from pathlib import Path

from core.database import session_factory
from services import accounts, seed


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Usage: python -m cli.seed <file.json>", file=sys.stderr)
        return 2
    data = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    with session_factory()() as session:
        try:
            added = seed.load(session, data)
        except (seed.SeedError, accounts.AccountError) as error:
            session.rollback()
            print(error, file=sys.stderr)
            return 1
    print(", ".join(f"{count} {name}" for name, count in added.items()) + " added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
