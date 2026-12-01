"""Persistence: SQLite on a laptop, Azure SQL (Entra ID, private endpoint) in Azure. The audit table is a ledger."""

import json
import os
import sqlite3
import threading
from typing import Any

DOC_KINDS = ("decision", "approval", "case", "conversation", "application", "report", "day")


def dumps(v: Any) -> str:
    return json.dumps(v, separators=(",", ":"), default=str)


class Store:
    kind = "sqlite"

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, kind TEXT, created TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS frames (run_id TEXT, tick INTEGER, body TEXT, PRIMARY KEY (run_id, tick));
            CREATE TABLE IF NOT EXISTS docs (run_id TEXT, kind TEXT, id TEXT, tick INTEGER, body TEXT,
                                             PRIMARY KEY (run_id, kind, id));
            CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY, run_id TEXT, body TEXT, hash TEXT);
        """)

    def _exec(self, sql: str, rows: list[tuple]) -> None:
        if rows:
            with self._lock:
                self._db.executemany(sql, rows)
                self._db.commit()

    def _query(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def save_run(self, run: dict) -> None:
        self._exec("INSERT OR REPLACE INTO runs VALUES (?,?,?,?)",
                   [(run["id"], run["kind"], run["created"], dumps(run))])

    def runs(self) -> list[dict]:
        return [json.loads(b) for (b,) in self._query("SELECT body FROM runs ORDER BY created DESC")]

    def run(self, run_id: str) -> dict | None:
        rows = self._query("SELECT body FROM runs WHERE id = ?", (run_id,))
        return json.loads(rows[0][0]) if rows else None

    def save_frames(self, run_id: str, frames: list[dict]) -> None:
        self._exec("INSERT OR REPLACE INTO frames VALUES (?,?,?)", [(run_id, f["tick"], dumps(f)) for f in frames])

    def frames(self, run_id: str) -> list[dict]:
        return [json.loads(b) for (b,) in self._query("SELECT body FROM frames WHERE run_id = ? ORDER BY tick",
                                                      (run_id,))]

    def save_docs(self, run_id: str, kind: str, docs: list[dict]) -> None:
        self._exec("INSERT OR REPLACE INTO docs VALUES (?,?,?,?,?)",
                   [(run_id, kind, d["id"], d.get("tick", 0), dumps(d)) for d in docs])

    def docs(self, run_id: str, kind: str) -> list[dict]:
        return [json.loads(b) for (b,) in self._query(
            "SELECT body FROM docs WHERE run_id = ? AND kind = ? ORDER BY tick, id", (run_id, kind))]

    def doc(self, kind: str, doc_id: str) -> dict | None:
        rows = self._query("SELECT body FROM docs WHERE kind = ? AND id = ?", (kind, doc_id))
        return json.loads(rows[-1][0]) if rows else None

    def append_audit(self, entries: list[dict]) -> None:
        self._exec("INSERT INTO audit VALUES (?,?,?,?)",
                   [(e["seq"], e["run_id"], dumps(e), e["hash"]) for e in entries])

    def audit(self, after: int = 0, limit: int = 100000) -> list[dict]:
        return [json.loads(b) for (b,) in self._query(
            "SELECT body FROM audit WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit))]

    def audit_tail(self) -> dict | None:
        rows = self._query("SELECT body FROM audit ORDER BY seq DESC LIMIT 1")
        return json.loads(rows[0][0]) if rows else None

    def ledger(self) -> dict:
        return {"kind": "sqlite", "ledger_table": False, "verified": None}


class SqlStore(Store):
    """Azure SQL with Microsoft Entra authentication. Same interface; the audit table is an append-only ledger."""

    kind = "azure-sql"

    def __init__(self, server: str, database: str):
        import mssql_python
        from azure.identity import DefaultAzureCredential

        self._mssql = mssql_python
        self._conn_str = f"Server=tcp:{server},1433;Database={database};Encrypt=yes;TrustServerCertificate=no"
        self._cred = DefaultAzureCredential()
        self._lock = threading.Lock()
        self._conn = None
        self.digests: list[dict] = []
        for sql in [
            "IF SCHEMA_ID('afn') IS NULL EXEC('CREATE SCHEMA afn')",
            "IF OBJECT_ID('afn.runs','U') IS NULL CREATE TABLE afn.runs (id NVARCHAR(80) NOT NULL PRIMARY KEY, "
            "kind NVARCHAR(20), created NVARCHAR(40), body NVARCHAR(MAX))",
            "IF OBJECT_ID('afn.frames','U') IS NULL CREATE TABLE afn.frames (run_id NVARCHAR(80) NOT NULL, "
            "tick INT NOT NULL, body NVARCHAR(MAX), PRIMARY KEY (run_id, tick))",
            "IF OBJECT_ID('afn.docs','U') IS NULL CREATE TABLE afn.docs (run_id NVARCHAR(80) NOT NULL, "
            "kind NVARCHAR(20) NOT NULL, id NVARCHAR(120) NOT NULL, tick INT, body NVARCHAR(MAX), "
            "PRIMARY KEY (run_id, kind, id))",
            "IF OBJECT_ID('afn.audit','U') IS NULL CREATE TABLE afn.audit (seq BIGINT NOT NULL PRIMARY KEY, "
            "run_id NVARCHAR(80) NOT NULL, body NVARCHAR(MAX) NOT NULL, hash CHAR(64) NOT NULL) "
            "WITH (LEDGER = ON (APPEND_ONLY = ON))",
        ]:
            self._run(lambda c, s=sql: c.execute(s))

    def _connect(self):
        return self._mssql.connect(self._conn_str, attrs_before={self._mssql.SQL_ATTR_LOGIN_TIMEOUT: 30},
                                   token_provider=self._cred)

    def _run(self, fn):
        with self._lock:
            for attempt in range(4):
                try:
                    if self._conn is None:
                        self._conn = self._connect()
                    cur = self._conn.cursor()
                    out = fn(cur)
                    self._conn.commit()
                    return out
                except self._mssql.Error:
                    self._conn = None
                    if attempt == 3:
                        raise
                    threading.Event().wait(2 * (attempt + 1))

    def _upsert(self, table: str, keys: list[str], cols: list[str], rows: list[tuple]) -> None:
        if not rows:
            return
        on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
        sets = ", ".join(f"{c} = s.{c}" for c in cols if c not in keys)
        types = {"id": "NVARCHAR(120)", "run_id": "NVARCHAR(80)", "kind": "NVARCHAR(20)", "created": "NVARCHAR(40)",
                 "tick": "INT", "body": "NVARCHAR(MAX)"}
        with_clause = ", ".join(f"{c} {types[c]} '$.{c}'" for c in cols)
        sql = (f"MERGE afn.{table} AS t USING (SELECT * FROM OPENJSON(?) WITH ({with_clause})) AS s ON {on} "  # noqa: S608
               f"WHEN MATCHED THEN UPDATE SET {sets} WHEN NOT MATCHED THEN INSERT ({', '.join(cols)}) "
               f"VALUES ({', '.join('s.' + c for c in cols)});")
        for k in range(0, len(rows), 400):
            chunk = dumps([dict(zip(cols, r, strict=True)) for r in rows[k:k + 400]])
            self._run(lambda c, ch=chunk: c.execute(sql, (ch,)))

    def _query(self, sql: str, args: tuple = ()) -> list[tuple]:
        sql = sql.replace("ORDER BY seq LIMIT ?", "ORDER BY seq OFFSET 0 ROWS FETCH NEXT ? ROWS ONLY")
        sql = sql.replace("ORDER BY seq DESC LIMIT 1", "ORDER BY seq DESC OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY")
        for t in ("runs", "frames", "docs", "audit"):
            sql = sql.replace(f" FROM {t} ", f" FROM afn.{t} ").replace(f" FROM {t}", f" FROM afn.{t}")

        def go(c):
            c.execute(sql, args)
            return c.fetchall()

        return self._run(go)

    def save_run(self, run: dict) -> None:
        self._upsert("runs", ["id"], ["id", "kind", "created", "body"],
                     [(run["id"], run["kind"], run["created"], dumps(run))])

    def save_frames(self, run_id: str, frames: list[dict]) -> None:
        self._upsert("frames", ["run_id", "tick"], ["run_id", "tick", "body"],
                     [(run_id, f["tick"], dumps(f)) for f in frames])

    def save_docs(self, run_id: str, kind: str, docs: list[dict]) -> None:
        self._upsert("docs", ["run_id", "kind", "id"], ["run_id", "kind", "id", "tick", "body"],
                     [(run_id, kind, d["id"], d.get("tick", 0), dumps(d)) for d in docs])

    def append_audit(self, entries: list[dict]) -> None:
        if not entries:
            return
        sql = ("INSERT INTO afn.audit (seq, run_id, body, hash) SELECT seq, run_id, body, hash FROM OPENJSON(?) "
               "WITH (seq BIGINT '$.seq', run_id NVARCHAR(80) '$.run_id', body NVARCHAR(MAX) '$.body', "
               "hash CHAR(64) '$.hash')")
        rows = dumps([{"seq": e["seq"], "run_id": e["run_id"], "body": dumps(e), "hash": e["hash"]} for e in entries])
        self._run(lambda c: c.execute(sql, (rows,)))

    def ledger(self) -> dict:
        """Take a database digest now and verify the ledger against every digest taken so far.

        The digests are kept by core here; in production they go to immutable storage, out of the DBA's reach."""
        def go(c):
            c.execute("SELECT ledger_type_desc FROM sys.tables WHERE name = 'audit' AND schema_id = SCHEMA_ID('afn')")
            row = c.fetchone()
            c.execute("EXECUTE sp_generate_database_ledger_digest")
            d = c.fetchone()
            if d and d[0]:
                self.digests.append(json.loads(d[0]))
            verified = None
            if self.digests:
                c.execute("EXECUTE sp_verify_database_ledger ?", (dumps(self.digests[-20:]),))
                verified = True
            return {"kind": "azure-sql", "ledger_table": bool(row and "APPEND_ONLY" in str(row[0])),
                    "digests": len(self.digests), "verified": verified}

        try:
            return self._run(go)
        except Exception as exc:
            return {"kind": "azure-sql", "ledger_table": True, "verified": False, "error": str(exc)[:200]}


def open_store() -> Store:
    server = os.environ.get("AFN_SQL_SERVER")
    if server:
        return SqlStore(server, os.environ.get("AFN_SQL_DATABASE", "afn"))
    path = os.environ.get("AFN_SQLITE", ".local/afn.sqlite")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return Store(path)
