import sqlite3

from afn_core.store.base import Store

AUDIT_DDL = ("CREATE TABLE IF NOT EXISTS ops_audit_log (seq INTEGER PRIMARY KEY, date TEXT NOT NULL, "
             "body TEXT NOT NULL, hash TEXT NOT NULL)",
             "CREATE INDEX IF NOT EXISTS ix_audit_date ON ops_audit_log (date, seq)")


class SqliteStore(Store):
    kind = "sqlite"

    def __init__(self, path: str):
        super().__init__()
        self._path = path

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, check_same_thread=False)
        if self._path != ":memory:":
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def t(self, name: str) -> str:
        return {"world": "sim_world", "days": "sim_days", "day_parts": "sim_day_parts", "events": "sim_events",
                "decisions": "ops_decisions", "approvals": "ops_approvals", "audit_log": "ops_audit_log"}[name]

    def ddl(self) -> list[str]:
        return [
            "CREATE TABLE IF NOT EXISTS sim_world (k TEXT PRIMARY KEY, v BLOB NOT NULL)",
            "CREATE TABLE IF NOT EXISTS sim_days (date TEXT PRIMARY KEY, day_index INTEGER NOT NULL, kind TEXT, "
            "status TEXT, summary TEXT NOT NULL, agg TEXT)",
            "CREATE TABLE IF NOT EXISTS sim_day_parts (date TEXT NOT NULL, part TEXT NOT NULL, blob BLOB NOT NULL, "
            "PRIMARY KEY (date, part))",
            "CREATE TABLE IF NOT EXISTS sim_events (date TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT, "
            "body TEXT NOT NULL, PRIMARY KEY (date, seq))",
            "CREATE TABLE IF NOT EXISTS ops_decisions (decision_id TEXT PRIMARY KEY, date TEXT NOT NULL, agent TEXT, "
            "tick INTEGER, body TEXT NOT NULL)",
            "CREATE INDEX IF NOT EXISTS ix_decisions_date ON ops_decisions (date)",
            "CREATE TABLE IF NOT EXISTS ops_approvals (approval_id TEXT PRIMARY KEY, date TEXT NOT NULL, "
            "status TEXT NOT NULL, body TEXT NOT NULL)",
        ]

    def audit_ddl(self) -> list[str]:
        return list(AUDIT_DDL)

    def bulk_insert(self, cur, table: str, cols: list[str], rows: list[tuple]) -> None:
        marks = ", ".join("?" for _ in cols)
        cur.executemany(f"INSERT INTO {self.t(table)} ({', '.join(cols)}) VALUES ({marks})", rows)  # noqa: S608
