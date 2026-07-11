from sqlalchemy import engine_from_config, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
import zope.sqlalchemy

from .meta import Base
from .user import User
from .client import Client
from .invoice import Invoice, InvoiceItem
from .periodic import Periodic
from .sequence import InvoiceSequence
from .item_preset import ItemPreset
from .payment_notice import PaymentNotice
from .text_preset import TextPreset

__all__ = [
    "Base",
    "User",
    "Client",
    "Invoice",
    "InvoiceItem",
    "InvoiceSequence",
    "Periodic",
    "get_engine",
    "get_session_factory",
    "get_tm_session",
]


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, connection_record):
    import sqlite3

    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        # foreign key enforcement is off by default in SQLite
        cursor.execute("PRAGMA foreign_keys=ON")
        # concurrent writers (e.g. two invoice issuers serializing on the
        # numbering counter) wait for the write lock instead of failing
        # immediately with SQLITE_BUSY
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()


def get_engine(settings, prefix="sqlalchemy."):
    return engine_from_config(settings, prefix)


def get_session_factory(engine):
    return sessionmaker(bind=engine)


def get_tm_session(session_factory, transaction_manager):
    """A session whose lifecycle is bound to the (per-request) transaction
    manager: committed on success, rolled back on error."""
    dbsession = session_factory()
    zope.sqlalchemy.register(dbsession, transaction_manager=transaction_manager)
    return dbsession


def includeme(config):
    settings = config.get_settings()
    settings["tm.manager_hook"] = "pyramid_tm.explicit_manager"
    config.include("pyramid_tm")

    session_factory = get_session_factory(get_engine(settings))
    config.registry["dbsession_factory"] = session_factory

    config.add_request_method(
        lambda request: get_tm_session(session_factory, request.tm),
        "dbsession",
        reify=True,
    )
