"""Create/upgrade the database schema (via Alembic) and the first user.

    ims-initialize-db development.ini --username admin

The first user is seeded with example text and item presets (both
shipped languages - the invoice form only offers those matching the
invoice language anyway); --no-examples skips that.
"""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

import transaction
from alembic import command
from alembic.config import Config as AlembicConfig
from pyramid.paster import get_appsettings, setup_logging
from sqlalchemy import select

from ..models import ItemPreset, TextPreset, User, get_engine, get_session_factory, get_tm_session
from ..schemas import ItemPresetSchema, TextPresetSchema
from ..security import configure_hasher, hash_password

STARTER_DIR = Path(__file__).parent.parent / "data" / "starter"


def seed_examples(dbsession, user: User) -> int:
    """Create the shipped example presets for `user`. Every entry passes
    through the SAME marshmallow schemas the API uses, so the starter
    files can never drift from the contract (a test pins this). Returns
    the number of presets created."""
    count = 0
    for path in sorted(STARTER_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for entry in data.get("text_presets", []):
            dbsession.add(
                TextPreset(user_id=user.id, **TextPresetSchema().load(entry))
            )
            count += 1
        for entry in data.get("item_presets", []):
            dbsession.add(
                ItemPreset(user_id=user.id, **ItemPresetSchema().load(entry))
            )
            count += 1
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config_uri", help="e.g. development.ini")
    parser.add_argument("--username", default="admin")
    parser.add_argument(
        "--password", help="password of the first user (prompted if omitted)"
    )
    parser.add_argument(
        "--no-examples", action="store_true",
        help="do not seed the first user with example text/item presets",
    )
    args = parser.parse_args(argv)

    setup_logging(args.config_uri)

    alembic_cfg = AlembicConfig(args.config_uri, ini_section="alembic")
    command.upgrade(alembic_cfg, "head")

    settings = get_appsettings(args.config_uri)
    configure_hasher(settings)  # honour ims.argon2_memory_cost for the seed hash

    # the database holds password hashes and all client/invoice PII -
    # never leave it world-readable
    url = settings["sqlalchemy.url"]
    if url.startswith("sqlite:///"):
        try:
            os.chmod(url.removeprefix("sqlite:///"), 0o600)
        except OSError:
            pass
    engine = get_engine(settings)
    session_factory = get_session_factory(engine)

    with transaction.manager:
        dbsession = get_tm_session(session_factory, transaction.manager)
        existing = dbsession.execute(
            select(User).where(User.username == args.username)
        ).scalar_one_or_none()
        if existing is not None:
            print(f"user {args.username!r} already exists - nothing to do")
            return 0

        password = args.password
        while not password:
            password = getpass.getpass(f"Password for {args.username!r}: ")
            if password and password != getpass.getpass("Repeat: "):
                print("Passwords do not match, try again.", file=sys.stderr)
                password = None
        if len(password) < 8:
            print("Password must have at least 8 characters.", file=sys.stderr)
            return 1

        user = User(
            username=args.username,
            password_hash=hash_password(password),
            admin=True,
        )
        dbsession.add(user)
        print(f"created user {args.username!r}")
        if not args.no_examples:
            dbsession.flush()  # the presets need user.id
            count = seed_examples(dbsession, user)
            print(f"seeded {count} example presets (delete or adapt freely)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
