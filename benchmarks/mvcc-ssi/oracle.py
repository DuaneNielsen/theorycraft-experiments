#!/usr/bin/python3 -S
"""Reference MVCC + Serializable Snapshot Isolation (SSI) KV Engine (Oracle SUT).

Implements the exact NDJSON protocol and Cahill/PostgreSQL SSI semantics defined in
spec.md:
- MVCC Snapshot Isolation (non-blocking snapshot reads, RYOW, First-Committer-Wins)
- Point and half-open range [lo, hi) SIREAD predicate locks
- Concurrent rw-antidependency tracking
- Post-commit SIREAD retention until all concurrent transactions finish
- Dangerous structure (T1 -rw-> T2 -rw-> T3) detection across all commit orders
"""
import json
import sys

TOMBSTONE = object()
ACTIVE = 0
COMMITTED = 1
ABORTED = 2


class Txn:
    __slots__ = (
        "txn_id", "start_ts", "status", "commit_ts",
        "write_set", "point_reads", "range_reads", "in_rw", "out_rw",
    )

    def __init__(self, txn_id, start_ts):
        self.txn_id = txn_id
        self.start_ts = start_ts
        self.status = ACTIVE
        self.commit_ts = None
        self.write_set = {}
        self.point_reads = set()
        self.range_reads = []
        self.in_rw = set()
        self.out_rw = set()

    def matches_siread(self, key):
        if key in self.point_reads:
            return True
        for lo, hi, excluded in self.range_reads:
            if key in excluded:
                continue
            if (lo is None or lo <= key) and (hi is None or key < hi):
                return True
        return False


class MvccSsiEngine:
    def __init__(self):
        self.clock = 0
        self.next_txn_id = 1
        self.txns = {}
        self.versions = {}
        self.active_ids = set()
        self.committed_ids = []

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
        for commit_ts, _tid, val in reversed(chain):
            if commit_ts <= start_ts:
                return val
        return TOMBSTONE

    def _abort_txn(self, txn):
        txn.status = ABORTED
        txn.write_set.clear()
        self.active_ids.discard(txn.txn_id)
        for other_id in list(txn.in_rw):
            other = self.txns.get(other_id)
            if other is not None:
                other.out_rw.discard(txn.txn_id)
        for other_id in list(txn.out_rw):
            other = self.txns.get(other_id)
            if other is not None:
                other.in_rw.discard(txn.txn_id)
        txn.in_rw.clear()
        txn.out_rw.clear()

    def op_begin(self):
        tid = self.next_txn_id
        self.next_txn_id += 1
        self.txns[tid] = Txn(tid, self.clock)
        self.active_ids.add(tid)
        return {"ok": True, "txn": tid}

    def op_get(self, txn_id, key):
        txn, err = self._get_active(txn_id)
        if err is not None:
            return {"ok": False, "error": err}

        if key in txn.write_set:
            val = txn.write_set[key]
            return {"ok": True, "value": None if val is TOMBSTONE else val}

        txn.point_reads.add(key)

        chain = self.versions.get(key)
        if chain:
            for commit_ts, writer_id, _val in reversed(chain):
                if commit_ts <= txn.start_ts:
                    break
                if writer_id != txn.txn_id:
                    writer = self.txns[writer_id]
                    if writer.status == COMMITTED:
                        txn.out_rw.add(writer_id)
                        writer.in_rw.add(txn.txn_id)

        val = self._snapshot_value(key, txn.start_ts)
        return {"ok": True, "value": None if val is TOMBSTONE else val}

    def op_put(self, txn_id, key, value):
        txn, err = self._get_active(txn_id)
        if err is not None:
            return {"ok": False, "error": err}
        txn.write_set[key] = value
        return {"ok": True}

    def op_delete(self, txn_id, key):
        txn, err = self._get_active(txn_id)
        if err is not None:
            return {"ok": False, "error": err}
        txn.write_set[key] = TOMBSTONE
        return {"ok": True}

    def op_range(self, txn_id, lo, hi):
        txn, err = self._get_active(txn_id)
        if err is not None:
            return {"ok": False, "error": err}

        if lo is not None and hi is not None and lo >= hi:
            return {"ok": True, "entries": []}

        txn.range_reads.append((lo, hi, set(txn.write_set.keys())))

        for cid in reversed(self.committed_ids):
            writer = self.txns[cid]
            if writer.commit_ts <= txn.start_ts:
                break
            if writer.txn_id == txn.txn_id:
                continue
            for wk in writer.write_set:
                if wk in txn.write_set:
                    continue
                if (lo is None or lo <= wk) and (hi is None or wk < hi):
                    txn.out_rw.add(writer.txn_id)
                    writer.in_rw.add(txn.txn_id)
                    break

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

    def op_commit(self, txn_id):
        txn, err = self._get_active(txn_id)
        if err is not None:
            return {"ok": False, "error": err}

        # 1. First-Committer-Wins (ww conflict check)
        for key in txn.write_set:
            chain = self.versions.get(key)
            if chain and chain[-1][0] > txn.start_ts:
                self._abort_txn(txn)
                return {"ok": False, "error": "conflict"}

        # 2. Discover tentative incoming rw edges Tr -rw-> txn
        tentative_in = set(txn.in_rw)
        if txn.write_set:
            for other_id in self.active_ids:
                if other_id == txn.txn_id:
                    continue
                other = self.txns[other_id]
                if any(other.matches_siread(k) for k in txn.write_set):
                    tentative_in.add(other_id)
            for other_id in reversed(self.committed_ids):
                other = self.txns[other_id]
                if other.commit_ts <= txn.start_ts:
                    break
                if any(other.matches_siread(k) for k in txn.write_set):
                    tentative_in.add(other_id)

        # 3. Dangerous structure check: A -rw-> B -rw-> C
        has_committed_out = any(self.txns[cid].status == COMMITTED for cid in txn.out_rw)
        if tentative_in and has_committed_out:
            self._abort_txn(txn)
            return {"ok": False, "error": "conflict"}

        for bid in tentative_in:
            b = self.txns[bid]
            if b.status == COMMITTED and b.in_rw:
                self._abort_txn(txn)
                return {"ok": False, "error": "conflict"}

        for bid in txn.out_rw:
            b = self.txns[bid]
            if b.status == COMMITTED:
                if any(self.txns[cid].status == COMMITTED for cid in b.out_rw):
                    self._abort_txn(txn)
                    return {"ok": False, "error": "conflict"}

        # 4. Safe to commit
        for rid in tentative_in:
            txn.in_rw.add(rid)
            self.txns[rid].out_rw.add(txn.txn_id)

        self.clock += 1
        txn.commit_ts = self.clock
        txn.status = COMMITTED
        self.active_ids.discard(txn.txn_id)
        self.committed_ids.append(txn.txn_id)

        for key, val in txn.write_set.items():
            self.versions.setdefault(key, []).append((txn.commit_ts, txn.txn_id, val))

        return {"ok": True}

    def op_abort(self, txn_id):
        txn, err = self._get_active(txn_id)
        if err is not None:
            return {"ok": False, "error": err}
        self._abort_txn(txn)
        return {"ok": True}

    def handle(self, req):
        op = req.get("op")
        if op == "begin":
            return self.op_begin()
        if op == "get":
            return self.op_get(req["txn"], req["key"])
        if op == "put":
            return self.op_put(req["txn"], req["key"], req["value"])
        if op == "delete":
            return self.op_delete(req["txn"], req["key"])
        if op == "range":
            return self.op_range(req["txn"], req.get("lo"), req.get("hi"))
        if op == "commit":
            return self.op_commit(req["txn"])
        if op == "abort":
            return self.op_abort(req["txn"])
        return {"ok": False, "error": f"unknown_op:{op}"}


def main():
    engine = MvccSsiEngine()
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
