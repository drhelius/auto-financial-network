import os

from afn_core.store.base import Store


def open_store() -> Store:
    """`AFN_STORE=sql` in Azure (private endpoint); `sqlite` for tests and local development."""
    kind = os.environ.get("AFN_STORE", "sqlite")
    if kind == "sql":
        from afn_core.store.sql import SqlStore

        return SqlStore(os.environ["AFN_SQL_SERVER"], os.environ.get("AFN_SQL_DATABASE", "afn"))
    from afn_core.store.sqlite import SqliteStore

    return SqliteStore(os.environ.get("AFN_SQLITE_PATH", "afn.sqlite"))
