"""Store abstraction. One relational implementation over DB-API (qmark parameters) with small dialect hooks for
SQLite (tests, local) and Azure SQL (mssql-python, Entra token). All statements are parameterised; table names are
constants from the dialect, never user input."""

import gzip
import json
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterable

TABLES = ("world", "days", "day_parts", "events", "decisions", "approvals", "audit_log")


def pack(obj) -> bytes:
    return gzip.compress(json.dumps(obj, separators=(",", ":"), default=str).encode(), compresslevel=5)


def unpack(blob) -> object:
    return json.loads(gzip.decompress(bytes(blob)).decode())


class Store(ABC):
    """Persistence for core. Implementations: SqlStore (Azure SQL) and SqliteStore (tests, local)."""

    kind = "base"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._conn = None

    # ------------------------------------------------------------ dialect hooks
    @abstractmethod
    def connect(self): ...

    @abstractmethod
    def t(self, name: str) -> str: ...

    @abstractmethod
    def ddl(self) -> list[str]: ...

    @abstractmethod
    def audit_ddl(self) -> list[str]: ...

    @abstractmethod
    def bulk_insert(self, cur, table: str, cols: list[str], rows: list[tuple]) -> None: ...

    def ledger_verify(self) -> bool | None:
        return None

    def audit_reset_ddl(self) -> list[str]:
        return [f"DROP TABLE {self.t('audit_log')}", *self.audit_ddl()]

    # ------------------------------------------------------------ plumbing
    def _run(self, fn):
        with self._lock:
            for attempt in range(2):
                try:
                    if self._conn is None:
                        self._conn = self.connect()
                    cur = self._conn.cursor()
                    res = fn(cur)
                    self._conn.commit()
                    return res
                except Exception:
                    try:
                        if self._conn is not None:
                            self._conn.rollback()
                    except Exception:  # noqa: S110 - best effort before reconnecting
                        pass
                    if attempt == 1 or self.kind == "sqlite":
                        raise
                    self._conn = None
            return None

    def ensure_schema(self) -> None:
        def go(cur):
            for stmt in self.ddl() + self.audit_ddl():
                cur.execute(stmt)
        self._run(go)

    def ping(self) -> bool:
        def go(cur):
            cur.execute("SELECT 1")
            return cur.fetchone()[0] == 1
        return self._run(go)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _one(self, cur, sql: str, params: tuple = ()):
        cur.execute(sql, params)
        return cur.fetchone()

    def _all(self, cur, sql: str, params: tuple = ()):
        cur.execute(sql, params)
        return cur.fetchall()

    def _upsert(self, cur, table: str, keys: dict, values: dict) -> None:
        sets = ", ".join(f"{k} = ?" for k in values)
        where = " AND ".join(f"{k} = ?" for k in keys)
        cur.execute(f"UPDATE {self.t(table)} SET {sets} WHERE {where}",  # noqa: S608 - constant identifiers
                    tuple(values.values()) + tuple(keys.values()))
        if cur.rowcount == 0:
            cols = list(keys) + list(values)
            marks = ", ".join("?" for _ in cols)
            cur.execute(f"INSERT INTO {self.t(table)} ({', '.join(cols)}) VALUES ({marks})",  # noqa: S608
                        tuple(keys.values()) + tuple(values.values()))

    # ------------------------------------------------------------ key-value documents (sim.world)
    def kv_get(self, key: str):
        row = self._run(lambda cur: self._one(cur, f"SELECT v FROM {self.t('world')} WHERE k = ?", (key,)))  # noqa: S608
        return unpack(row[0]) if row else None

    def kv_put(self, key: str, obj) -> None:
        blob = pack(obj)
        self._run(lambda cur: self._upsert(cur, "world", {"k": key}, {"v": blob}))

    # ------------------------------------------------------------ days and parts
    def day_put(self, summary: dict, agg: dict | None = None) -> None:
        vals = {"day_index": int(summary["day_index"]), "kind": summary["kind"], "status": summary["status"],
                "summary": json.dumps(summary, default=str)}
        if agg is not None:
            vals["agg"] = json.dumps(agg, default=str)
        self._run(lambda cur: self._upsert(cur, "days", {"date": str(summary["date"])}, vals))

    def day_get(self, date: str) -> tuple[dict, dict] | None:
        row = self._run(lambda cur: self._one(
            cur, f"SELECT summary, agg FROM {self.t('days')} WHERE date = ?", (date,)))  # noqa: S608
        return (json.loads(row[0]), json.loads(row[1]) if row[1] else {}) if row else None

    def days_list(self, date_from: str | None = None, date_to: str | None = None, with_agg: bool = False) -> list:
        sql = f"SELECT summary, agg FROM {self.t('days')} WHERE date >= ? AND date <= ? ORDER BY date"  # noqa: S608
        rows = self._run(lambda cur: self._all(cur, sql, (date_from or "0000", date_to or "9999")))
        if with_agg:
            return [(json.loads(r[0]), json.loads(r[1]) if r[1] else {}) for r in rows]
        return [json.loads(r[0]) for r in rows]

    def parts_put(self, date: str, parts: dict) -> None:
        packed = {p: pack(o) for p, o in parts.items()}

        def go(cur):
            for part, blob in packed.items():
                self._upsert(cur, "day_parts", {"date": date, "part": part}, {"blob": blob})
        self._run(go)

    def part_put(self, date: str, part: str, obj) -> None:
        self.parts_put(date, {part: obj})

    def part_get(self, date: str, part: str):
        row = self._run(lambda cur: self._one(
            cur, f"SELECT blob FROM {self.t('day_parts')} WHERE date = ? AND part = ?", (date, part)))  # noqa: S608
        return unpack(row[0]) if row else None

    def part_delete(self, date: str, part: str) -> None:
        self._run(lambda cur: cur.execute(
            f"DELETE FROM {self.t('day_parts')} WHERE date = ? AND part = ?", (date, part)))  # noqa: S608

    # ------------------------------------------------------------ events
    def events_add(self, events: Iterable[dict]) -> None:
        rows = [(str(e["date"]), int(e["seq"]), e["type"], json.dumps(e, default=str)) for e in events]
        if rows:
            self._run(lambda cur: self.bulk_insert(cur, "events", ["date", "seq", "type", "body"], rows))

    def events_get(self, date: str, after_seq: int = 0) -> list[dict]:
        rows = self._run(lambda cur: self._all(
            cur, f"SELECT body FROM {self.t('events')} WHERE date = ? AND seq > ? ORDER BY seq",  # noqa: S608
            (date, int(after_seq))))
        return [json.loads(r[0]) for r in rows]

    def events_max_seq(self, date: str) -> int:
        row = self._run(lambda cur: self._one(
            cur, f"SELECT MAX(seq) FROM {self.t('events')} WHERE date = ?", (date,)))  # noqa: S608
        return int(row[0] or 0) if row else 0

    # ------------------------------------------------------------ decisions
    def decisions_add(self, records: Iterable[dict]) -> None:
        rows = [(r["decision_id"], str(r["date"]), r["agent"], int(r["tick"]), json.dumps(r, default=str))
                for r in records]
        if rows:
            self._run(lambda cur: self.bulk_insert(cur, "decisions", ["decision_id", "date", "agent", "tick", "body"],
                                                   rows))

    def decision_put(self, record: dict) -> None:
        self._run(lambda cur: self._upsert(cur, "decisions", {"decision_id": record["decision_id"]}, {
            "date": str(record["date"]), "agent": record["agent"], "tick": int(record["tick"]),
            "body": json.dumps(record, default=str)}))

    def decisions_get(self, date: str) -> list[dict]:
        rows = self._run(lambda cur: self._all(
            cur, f"SELECT body FROM {self.t('decisions')} WHERE date = ? ORDER BY tick, decision_id", (date,)))  # noqa: S608
        return [json.loads(r[0]) for r in rows]

    # ------------------------------------------------------------ approvals
    def approvals_put(self, items: list[dict]) -> None:
        def go(cur):
            for a in items:
                self._upsert(cur, "approvals", {"approval_id": a["approval_id"]}, {
                    "date": str(a["date"]), "status": a["status"], "body": json.dumps(a, default=str)})
        if items:
            self._run(go)

    def approval_put(self, a: dict) -> None:
        self.approvals_put([a])

    def approvals_list(self, status: str | None = None, date: str | None = None) -> list[dict]:
        sql = f"SELECT body FROM {self.t('approvals')} WHERE 1 = 1"  # noqa: S608
        params: tuple = ()
        if status:
            sql += " AND status = ?"
            params += (status,)
        if date:
            sql += " AND date = ?"
            params += (date,)
        rows = self._run(lambda cur: self._all(cur, sql + " ORDER BY date, approval_id", params))
        return [json.loads(r[0]) for r in rows]

    # ------------------------------------------------------------ audit (append-only)
    def audit_add(self, entries: list[dict]) -> None:
        rows = [(int(e["seq"]), str(e["date"]), json.dumps(e, sort_keys=True, default=str), e["hash"])
                for e in entries]
        if rows:
            self._run(lambda cur: self.bulk_insert(cur, "audit_log", ["seq", "date", "body", "hash"], rows))

    def audit_head(self) -> tuple[int, str] | None:
        def go(cur):
            row = self._one(cur, f"SELECT MAX(seq) FROM {self.t('audit_log')}")  # noqa: S608
            if not row or row[0] is None:
                return None
            seq = int(row[0])
            h = self._one(cur, f"SELECT hash FROM {self.t('audit_log')} WHERE seq = ?", (seq,))  # noqa: S608
            return seq, str(h[0]).strip()
        return self._run(go)

    def audit_get(self, date: str | None = None) -> list[dict]:
        if date:
            rows = self._run(lambda cur: self._all(
                cur, f"SELECT body FROM {self.t('audit_log')} WHERE date = ? ORDER BY seq", (date,)))  # noqa: S608
        else:
            rows = self._run(lambda cur: self._all(cur, f"SELECT body FROM {self.t('audit_log')} ORDER BY seq"))  # noqa: S608
        return [json.loads(r[0]) for r in rows]

    # ------------------------------------------------------------ reset
    def reset(self) -> None:
        def go(cur):
            for name in TABLES:
                if name != "audit_log":
                    cur.execute(f"DELETE FROM {self.t(name)}")  # noqa: S608
            for stmt in self.audit_reset_ddl():
                cur.execute(stmt)
        self._run(go)
