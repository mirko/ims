"""Create/upgrade the database schema (via Alembic) and the first user.

    ims-initialize-db development.ini --username admin
"""

import argparse
import getpass
import os
import sys

import transaction
from alembic import command
from alembic.config import Config as AlembicConfig
from pyramid.paster import get_appsettings, setup_logging
from sqlalchemy import select

from ..models import User, get_engine, get_session_factory, get_tm_session
from ..security import hash_password


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config_uri", help="e.g. development.ini")
    parser.add_argument("--username", default="admin")
    parser.add_argument(
        "--password", help="password of the first user (prompted if omitted)"
    )
    args = parser.parse_args(argv)

    setup_logging(args.config_uri)

    alembic_cfg = AlembicConfig(args.config_uri, ini_section="alembic")
    command.upgrade(alembic_cfg, "head")

    settings = get_appsettings(args.config_uri)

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

        dbsession.add(
            User(
                username=args.username,
                password_hash=hash_password(password),
                admin=True,
            )
        )
        print(f"created user {args.username!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
