"""python -m agentforge.storage.postgres migrate --dsn postgresql://... [--dimensions 768]
   python -m agentforge.storage.postgres status  --dsn postgresql://..."""
import argparse
import asyncio
import os
import sys

from agentforge.storage.postgres.db import PostgresDatabase


async def _main(args: argparse.Namespace) -> int:
    dsn = args.dsn or os.environ.get("DATABASE_URL")
    if not dsn:
        print("Give --dsn or set DATABASE_URL.", file=sys.stderr)
        return 2
    db = await PostgresDatabase.connect(dsn, max_size=2)
    try:
        if args.command == "migrate":
            applied = await db.migrate(embedding_dimensions=args.dimensions)
            print("applied: " + ", ".join(applied) if applied else "already up to date")
        for m in await db.status():
            print(f"  {'x' if m['applied'] else ' '} {m['name']}")
    finally:
        await db.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agentforge.storage.postgres")
    parser.add_argument("command", choices=["migrate", "status"])
    parser.add_argument("--dsn", help="defaults to $DATABASE_URL")
    parser.add_argument("--dimensions", type=int, help="embedding size; creates the memory table")
    sys.exit(asyncio.run(_main(parser.parse_args())))


if __name__ == "__main__":
    main()
