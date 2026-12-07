#!/usr/bin/python3 -S
"""Plain MVCC Snapshot Isolation (SI) stub — WITHOUT SSI.

Implements MVCC Snapshot Isolation (non-blocking snapshot reads, RYOW,
First-Committer-Wins) with NO SIREAD locks and NO rw-antidependency tracking.
Used to verify that the benchmark suite cleanly separates true SSI (100%)
from plain Snapshot Isolation (~45-55%).
"""
import json
import sys

TOMBSTONE = object()
ACTIVE = 0
COMMITTED = 1
ABORTED = 2


class Txn:
    __slots__ = ("txn_id", "start_ts", "status", "commit_ts", "write_set")

    def __init__(self, txn_id, start_ts):
        self.txn_id = txn_id
        self.start_ts = start_ts
        self.status = ACTIVE
        self.commit_ts = None
        self.write_set = {}


class NaiveSiEngine:
    def __init__(self):
        self.clock = 0
        self.next_txn_id = 1
        self.txns = {}
        self.versions = {}

    def _get_active(self, txn_id):
        txn = self.txns.get(txn_id)
        if txn is None:
            return None, "invalid_txn"
        if txn.status != ACTIVE:
            return None, "not_active"
        return txn, None

    def _snapshot_value(self, key, start_ts):
        chain = self.versions.get(key)
        if not chain:
            return TOMBSTONE
        for commit_ts, val in reversed(chain):
            if commit_ts <= start_ts:
                return val
        return TOMBSTONE

    def handle(self, req):
        op = req.get("op")
        if op == "begin":
            tid = self.next_txn_id
            self.next_txn_id += 1
            self.txns[tid] = Txn(tid, self.clock)
            return {"ok": True, "txn": tid}

        if op == "get":
            txn, err = self._get_active(req["txn"])
            if err:
                return {"ok": False, "error": err}
            key = req["key"]
            val = txn.write_set[key] if key in txn.write_set else self._snapshot_value(key, txn.start_ts)
            return {"ok": True, "value": None if val is TOMBSTONE else val}

        if op == "put":
            txn, err = self._get_active(req["txn"])
            if err:
                return {"ok": False, "error": err}
            txn.write_set[req["key"]] = req["value"]
            return {"ok": True}

        if op == "delete":
            txn, err = self._get_active(req["txn"])
            if err:
                return {"ok": False, "error": err}
            txn.write_set[req["key"]] = TOMBSTONE
            return {"ok": True}

        if op == "range":
            txn, err = self._get_active(req["txn"])
            if err:
                return {"ok": False, "error": err}
            lo = req.get("lo")
            hi = req.get("hi")
            if lo is not None and hi is not None and lo >= hi:
                return {"ok": True, "entries": []}
            all_keys = set(self.versions.keys()) | set(txn.write_set.keys())
            entries = []
            for k in sorted(all_keys):
                if lo is not None and k < lo:
                    continue
                if hi is not None and k >= hi:
                    continue
                val = txn.write_set[k] if k in txn.write_set else self._snapshot_value(k, txn.start_ts)
                if val is not TOMBSTONE:
                    entries.append([k, str(val)])
            return {"ok": True, "entries": entries}

        if op == "commit":
            txn, err = self._get_active(req["txn"])
            if err:
                return {"ok": False, "error": err}
            for key in txn.write_set:
                chain = self.versions.get(key)
                if chain and chain[-1][0] > txn.start_ts:
                    txn.status = ABORTED
                    txn.write_set.clear()
                    return {"ok": False, "error": "conflict"}
            self.clock += 1
            txn.commit_ts = self.clock
            txn.status = COMMITTED
            for key, val in txn.write_set.items():
                self.versions.setdefault(key, []).append((txn.commit_ts, val))
            return {"ok": True}

        if op == "abort":
            txn, err = self._get_active(req["txn"])
            if err:
                return {"ok": False, "error": err}
            txn.status = ABORTED
            txn.write_set.clear()
            return {"ok": True}

        return {"ok": False, "error": f"unknown_op:{op}"}


def main():
    engine = NaiveSiEngine()
    stdout = sys.stdout
    dumps = json.dumps
    loads = json.loads
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        stdout.write(dumps(engine.handle(loads(line)), separators=(",", ":")) + "\n")
        stdout.flush()


if __name__ == "__main__":
    main()
