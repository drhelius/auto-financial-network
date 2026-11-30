import json

import mssql_python
from azure.identity import DefaultAzureCredential
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from afn_core.store.base import Store

NAMES = {"world": "sim.world", "days": "sim.days", "day_parts": "sim.day_parts", "events": "sim.events",
         "decisions": "ops.decisions", "approvals": "ops.approvals", "audit_log": "ops.audit_log"}
# OPENJSON column types per table for set-based inserts (one round trip per chunk).
BULK_TYPES = {
    "events": {"date": "NVARCHAR(10)", "seq": "INT", "type": "NVARCHAR(40)", "body": "NVARCHAR(MAX)"},
    "decisions": {"decision_id": "NVARCHAR(80)", "date": "NVARCHAR(10)", "agent": "NVARCHAR(20)", "tick": "INT",
                  "body": "NVARCHAR(MAX)"},
    "audit_log": {"seq": "BIGINT", "date": "NVARCHAR(10)", "body": "NVARCHAR(MAX)", "hash": "CHAR(64)"},
}
CHUNK = 500


class SqlStore(Store):
    kind = "sql"

    def __init__(self, server: str, database: str):
        super().__init__()
        # mssql-python rejects "Connection Timeout" in the string; the login timeout is a connect attribute.
        self._conn_str = f"Server=tcp:{server},1433;Database={database};Encrypt=yes;TrustServerCertificate=no"
        self._cred = DefaultAzureCredential()  # user-assigned identity through AZURE_CLIENT_ID

    @retry(
        retry=retry_if_exception_type(mssql_python.Error),
        stop=stop_after_attempt(6),
        wait=wait_exponential_jitter(initial=2, max=20),
        reraise=True,
    )
    def connect(self):
        return mssql_python.connect(
            self._conn_str, attrs_before={mssql_python.SQL_ATTR_LOGIN_TIMEOUT: 30}, token_provider=self._cred
        )

    def t(self, name: str) -> str:
        return NAMES[name]

    def ddl(self) -> list[str]:
        def table(name: str, body: str) -> str:
            return f"IF OBJECT_ID('{name}', 'U') IS NULL CREATE TABLE {name} ({body})"

        return [
            "IF SCHEMA_ID('sim') IS NULL EXEC('CREATE SCHEMA sim')",
            "IF SCHEMA_ID('ops') IS NULL EXEC('CREATE SCHEMA ops')",
            table("sim.world", "k NVARCHAR(100) NOT NULL PRIMARY KEY, v VARBINARY(MAX) NOT NULL"),
            table("sim.days", "date NVARCHAR(10) NOT NULL PRIMARY KEY, day_index INT NOT NULL, kind NVARCHAR(20), "
                  "status NVARCHAR(20), summary NVARCHAR(MAX) NOT NULL, agg NVARCHAR(MAX)"),
            table("sim.day_parts", "date NVARCHAR(10) NOT NULL, part NVARCHAR(40) NOT NULL, "
                  "blob VARBINARY(MAX) NOT NULL, PRIMARY KEY (date, part)"),
            table("sim.events", "date NVARCHAR(10) NOT NULL, seq INT NOT NULL, type NVARCHAR(40), "
                  "body NVARCHAR(MAX) NOT NULL, PRIMARY KEY (date, seq)"),
            table("ops.decisions", "decision_id NVARCHAR(80) NOT NULL PRIMARY KEY, date NVARCHAR(10) NOT NULL, "
                  "agent NVARCHAR(20), tick INT, body NVARCHAR(MAX) NOT NULL"),
            "IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_decisions_date') "
            "CREATE INDEX ix_decisions_date ON ops.decisions (date)",
            table("ops.approvals", "approval_id NVARCHAR(40) NOT NULL PRIMARY KEY, date NVARCHAR(10) NOT NULL, "
                  "status NVARCHAR(20) NOT NULL, body NVARCHAR(MAX) NOT NULL"),
        ]

    def audit_ddl(self) -> list[str]:
        # Append-only ledger table: rows can never be updated or deleted; the database keeps a ledger digest.
        return [
            "IF OBJECT_ID('ops.audit_log', 'U') IS NULL CREATE TABLE ops.audit_log ("
            "seq BIGINT NOT NULL PRIMARY KEY, date NVARCHAR(10) NOT NULL, body NVARCHAR(MAX) NOT NULL, "
            "hash CHAR(64) NOT NULL) WITH (LEDGER = ON (APPEND_ONLY = ON))",
        ]

    def audit_reset_ddl(self) -> list[str]:
        # Dropping a ledger table keeps it as a dropped ledger table (history is preserved by the database).
        return ["IF OBJECT_ID('ops.audit_log', 'U') IS NOT NULL DROP TABLE ops.audit_log", *self.audit_ddl()]

    def bulk_insert(self, cur, table: str, cols: list[str], rows: list[tuple]) -> None:
        types = BULK_TYPES[table]
        with_clause = ", ".join(f"{c} {types[c]} '$.{c}'" for c in cols)
        select = ", ".join(f"{c} COLLATE DATABASE_DEFAULT" if types[c].startswith(("NVARCHAR", "CHAR")) else c
                           for c in cols)
        sql = (f"INSERT INTO {self.t(table)} ({', '.join(cols)}) SELECT {select} "  # noqa: S608 - constants
               f"FROM OPENJSON(?) WITH ({with_clause})")
        for k in range(0, len(rows), CHUNK):
            chunk = [dict(zip(cols, r, strict=True)) for r in rows[k:k + CHUNK]]
            cur.execute(sql, (json.dumps(chunk, default=str),))

    def ledger_verify(self) -> bool | None:
        """Best effort: sp_verify_database_ledger needs stored digests (automatic digest storage); None if absent."""
        try:
            def go(cur):
                cur.execute("SELECT TOP 1 1 FROM sys.database_ledger_digest_locations")
                if not cur.fetchone():
                    return None
                cur.execute("DECLARE @d NVARCHAR(MAX) = (SELECT * FROM sys.database_ledger_digest_locations "
                            "FOR JSON AUTO, INCLUDE_NULL_VALUES); "
                            "EXEC sys.sp_verify_database_ledger_from_digest_storage @d")
                return True
            return self._run(go)
        except Exception:
            return False
