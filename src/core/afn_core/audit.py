"""Append-only audit log with an application hash chain: hash = sha256(prev_hash + canonical_json(entry))."""

import hashlib
import json
import threading
from datetime import UTC, datetime

GENESIS = "0" * 64


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def entry_hash(prev_hash: str, entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k not in ("hash", "prev_hash")}
    return hashlib.sha256((prev_hash + canonical_json(body)).encode()).hexdigest()


class AuditLog:
    """Entries are buffered and flushed by the service (one round trip per request or per instant day)."""

    def __init__(self, store):
        self.store = store
        self._lock = threading.RLock()
        self.buffer: list[dict] = []
        self.seq, self.head = 0, GENESIS
        self.reload()

    def reload(self) -> None:
        with self._lock:
            head = self.store.audit_head()
            self.seq, self.head = head if head else (0, GENESIS)
            self.buffer = []

    def append(self, date: str, tick: int, actor: str, actor_kind: str, action: str, verdict: str,
               rule_id: str | None = None, payload: dict | None = None, ts: str | None = None) -> dict:
        with self._lock:
            self.seq += 1
            entry = {"seq": self.seq, "ts": ts or datetime.now(UTC).isoformat(timespec="milliseconds"),
                     "date": str(date), "tick": int(tick), "actor": actor, "actor_kind": actor_kind, "action": action,
                     "verdict": verdict, "rule_id": rule_id,
                     "payload": json.loads(canonical_json(payload or {})), "prev_hash": self.head}
            entry["hash"] = entry_hash(self.head, entry)
            self.head = entry["hash"]
            self.buffer.append(entry)
            return entry

    def flush(self) -> None:
        with self._lock:
            if self.buffer:
                batch, self.buffer = self.buffer, []
                try:
                    self.store.audit_add(batch)
                except Exception:
                    self.buffer = batch + self.buffer
                    raise

    def verify(self) -> dict:
        self.flush()
        entries = self.store.audit_get()
        prev = GENESIS
        for i, e in enumerate(entries):
            if e.get("seq") != i + 1 or e.get("prev_hash") != prev or entry_hash(prev, e) != e.get("hash"):
                return {"ok": False, "entries": len(entries), "first_bad_seq": e.get("seq", i + 1),
                        "ledger_ok": self.store.ledger_verify()}
            prev = e["hash"]
        return {"ok": True, "entries": len(entries), "first_bad_seq": None, "ledger_ok": self.store.ledger_verify()}
