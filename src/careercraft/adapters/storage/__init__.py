"""Persistence: SQLite by default, MongoDB when a URL is configured."""

from careercraft.adapters.storage.base import Store
from careercraft.adapters.storage.mongodb import MongoStore
from careercraft.adapters.storage.sqlite import SqliteStore
from careercraft.settings import Settings

__all__ = ["MongoStore", "SqliteStore", "Store", "open_store"]


def open_store(settings: Settings) -> Store:
    """The store these settings ask for. Nothing is opened until first use."""
    if settings.mongodb_url is not None:
        return MongoStore(settings.mongodb_url.get_secret_value(), settings.mongodb_database)
    return SqliteStore(settings.db_path)
