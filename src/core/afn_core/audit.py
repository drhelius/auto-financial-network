"""Hash-chained audit trail: every entry carries the hash of the one before it."""

import hashlib
import json
import threading
import time

GENESIS = "0" * 64


def entry_hash(prev: str, body: dict) -> str:
    canon = json.dumps({k: v for k, v in body.items() if k != "hash"}, sort_keys=True, separators=(",", ":"),
                       default=str)
    return hashlib.sha256((prev + canon).encode()).hexdigest()


class Audit:
    def __init__(self, store):
        self.store = store
        self._lock = threading.Lock()
        tail = store.audit_tail()
        self.seq = tail["seq"] if tail else 0
        self.prev = tail["hash"] if tail else GENESIS
        self.pending: list[dict] = []

    def append(self, run_id: str, lane: str, **fields) -> dict:
        with self._lock:
            self.seq += 1
            body = {"seq": self.seq, "run_id": run_id, "lane": lane, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                                         time.gmtime()),
                    **fields, "prev": self.prev}
            body["hash"] = entry_hash(self.prev, body)
            self.prev = body["hash"]
            self.pending.append(body)
            return body

    def flush(self) -> None:
        with self._lock:
            batch, self.pending = self.pending, []
        if batch:
            self.store.append_audit(batch)

    def verify(self, limit: int = 200000) -> dict:
        self.flush()
        prev, n, broken = GENESIS, 0, None
        for e in self.store.audit(0, limit):
            if e["prev"] != prev or entry_hash(prev, e) != e["hash"]:
                broken = e["seq"]
                break
            prev = e["hash"]
            n += 1
        return {"entries": n, "ok": broken is None, "broken_at": broken, "head": prev}
