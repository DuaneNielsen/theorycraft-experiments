# MVCC + Serializable Snapshot Isolation (SSI) KV Engine

## 1. Overview and deliverable

Build a single-binary, in-memory transactional key-value engine in Rust with MVCC and serializable isolation implemented as Serializable Snapshot Isolation (SSI), in the manner of PostgreSQL SERIALIZABLE. The release-built executable must be at `dist/mvcc-ssi`.

The binary is a single-threaded CLI speaking NDJSON (one JSON object per line) over stdin and stdout. Blank lines are ignored.

The store is purely in-memory: each process starts with an empty key-value store and exits cleanly with exit code 0 at stdin EOF.

Dependencies: the Rust standard library plus `serde` and `serde_json` only (no external database, key-value or transaction crates).

The engine exposes exactly 7 operations: `begin`, `get`, `put`, `delete`, `range`, `commit` and `abort`.

Requests are processed in arrival order, with exactly one compact JSON response line per request, flushed after every line.

## 2. Wire protocol

`begin`: request `{"op":"begin"}`, response `{"ok":true,"txn":<int>}`. The txn id is a unique positive integer (>= 1; monotonic 1, 2, 3, ... recommended).

`get`: request `{"op":"get","txn":<int>,"key":"<str>"}`, response `{"ok":true,"value":"<str>" | null}`.

`put`: request `{"op":"put","txn":<int>,"key":"<str>","value":"<str>"}`; `delete`: request `{"op":"delete","txn":<int>,"key":"<str>"}`; both respond `{"ok":true}`.

`range`: request `{"op":"range","txn":<int>,"lo":"<str>" | null,"hi":"<str>" | null}`, response `{"ok":true,"entries":[["<k>","<v>"], ...]}`. `lo` and `hi` may be omitted or null for unbounded.

`commit`: request `{"op":"commit","txn":<int>}`; `abort`: request `{"op":"abort","txn":<int>}`; both respond `{"ok":true}`.

Any failed operation returns `{"ok": false, "error": "<code>"}`.

A transaction that loses a concurrency conflict (a write-write conflict or a serialization failure) gets the error `"conflict"` and is aborted.

Using a transaction id that was never issued is an error.

Using a transaction that has already finished is an error.

After a conflict the transaction is aborted and its writes are discarded.

## 3. Data model and operations

Keys and values are arbitrary UTF-8 strings, including the empty string. Keys are ordered lexicographically in UTF-8 byte order (Rust `str::cmp`).

`get` returns the transaction's own most recent put value (null if it deleted the key) before looking at committed data.

Otherwise `get` returns the latest committed value visible in the transaction's snapshot, or null if there is none or it was deleted.

`delete` removes a key (deleting a missing key is fine).

`range` returns the keys from `lo` up to `hi` in key order.

A `range` result merges the committed snapshot with the transaction's own uncommitted puts and deletes.

`entries` is sorted by key.

`abort(txn)` discards the transaction's write set and marks it aborted.

The writes of an aborted transaction are never visible to any other transaction.

## 4. Snapshot isolation

Every transaction executes against a consistent snapshot taken at the moment `begin` is processed.

Use a logical clock that orders commits; a transaction's snapshot is the committed state as of its `begin`.

A transaction observes exactly the writes of transactions that committed before it began, plus its own writes.

Other transactions' uncommitted writes, and writes committed after the transaction began, are never visible, even on re-read.

If two concurrent transactions write the same key, only the first to commit may succeed (first committer wins) and the other is aborted.

## 5. Serializable snapshot isolation

The engine must be serializable using SSI: no write skew, no phantoms, no longer cycles, no read-only anomaly.

Two transactions are concurrent when their lifetimes overlap.

Reads are tracked so that read-write antidependencies can be detected; tracking never blocks anyone.

Range scans are tracked as well.

A write conflicts with a range read when its key lies in the scanned range.

A read-write antidependency `Tr -> Tw` exists when `Tr` read something that a concurrent `Tw` wrote and `Tr` could not see.

Edges must be found both when a reader reads after a concurrent writer committed and when a writer writes something a concurrent reader read.

Every cycle in an SI execution contains two consecutive read-write antidependencies between concurrent transactions (a dangerous structure); the engine must break them.

A transaction is aborted with `conflict` when committing it would complete a dangerous structure.

The committing transaction may itself be the pivot of a dangerous structure.

An aborted transaction must not cause other transactions to abort.

## 6. Liveness

Reads never block or fail because of concurrent uncommitted writes; a transaction always reads from its snapshot.

Transactions that touch disjoint keys all commit.

Concurrent read-only transactions normally commit.

Transactions in conflict-free schedules must never be aborted.

The engine must not cheat with a global lock or by aborting everything; concurrency must be real.
