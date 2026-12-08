# MVCC + Serializable Snapshot Isolation (SSI) KV Engine

## 1. Overview and deliverable

Build a single-binary, in-memory transactional key-value engine in Rust that implements multi-version concurrency control (MVCC) with Snapshot Isolation (SI) and Serializable Snapshot Isolation (SSI) (Cahill et al. / PostgreSQL SERIALIZABLE semantics). The release-built executable must be at `dist/mvcc-ssi` (for example `cargo build --release && mkdir -p dist && cp target/release/mvcc-ssi dist/mvcc-ssi`).

The binary is a single-threaded CLI speaking NDJSON (newline-delimited JSON, one JSON object per line) over stdin and stdout. Blank or whitespace-only input lines are ignored.

The store is purely in-memory: each process starts with an empty key-value store and exits cleanly with exit code 0 at stdin EOF.

Dependencies: the Rust standard library plus `serde` and `serde_json` only (no external database, key-value or transaction crates).

The engine exposes exactly 7 operations: `begin`, `get`, `put`, `delete`, `range`, `commit` and `abort`.

Requests are processed strictly in arrival order. The engine writes exactly one compact JSON response line to stdout per request and flushes stdout after every line.

## 2. Wire protocol

`begin`: request `{"op":"begin"}`, response `{"ok":true,"txn":<int>}`. The txn id is a unique positive integer (>= 1; monotonic 1, 2, 3, ... recommended).

`get`: request `{"op":"get","txn":<int>,"key":"<str>"}`, response `{"ok":true,"value":"<str>" | null}`.

`put`: request `{"op":"put","txn":<int>,"key":"<str>","value":"<str>"}`; `delete`: request `{"op":"delete","txn":<int>,"key":"<str>"}`; both respond `{"ok":true}`.

`range`: request `{"op":"range","txn":<int>,"lo":"<str>" | null,"hi":"<str>" | null}`, response `{"ok":true,"entries":[["<k>","<v>"], ...]}`. `lo` and `hi` may be omitted or null, meaning unbounded below and unbounded above.

`commit`: request `{"op":"commit","txn":<int>}`; `abort`: request `{"op":"abort","txn":<int>}`; both respond `{"ok":true}`.

Responses may include additional diagnostic fields (for example `commit_ts`), which the scorer ignores, provided `ok` and the required payload fields match the schema.

Any failed operation returns `{"ok": false, "error": "<code>"}`.

Error code `"conflict"`: a write-write conflict (First-Committer-Wins) or an SSI serialization failure (dangerous structure). The transaction is immediately aborted and moves to the aborted state.

Error code `"invalid_txn"`: the `txn` id was never issued by `begin`.

Error code `"not_active"`: the `txn` id refers to a transaction that has already committed or aborted (explicitly via `abort`, or automatically through an earlier `conflict`).

If a transaction receives `conflict` on any operation (`get`, `put`, `delete`, `range` or `commit`), its write buffer is discarded, its state becomes aborted, and every later operation naming that `txn` returns `{"ok": false, "error": "not_active"}`.

## 3. Data model and operations

Keys and values are arbitrary UTF-8 strings, including the empty string. Keys are ordered lexicographically in UTF-8 byte order (Rust `str::cmp`).

`get(txn, key)` returns, if the transaction has already executed `put` or `delete` on that key, the most recent uncommitted value of its own (null if deleted): Read-Your-Own-Writes.

Otherwise `get` returns the value of the latest committed version of the key with `commit_ts <= txn.start_ts`, or null if there is no such version or that version is a tombstone.

`put` always adds the key to the transaction's write set, even if the value equals the key's existing value.

`delete` records a tombstone in the write set. Deleting a non-existent key is valid (`{"ok": true}`) and still adds the key to the write set as a tombstone.

`range(txn, lo, hi)` evaluates the half-open interval `[lo, hi)`: key `k` matches iff (`lo` is null or `lo <= k`) and (`hi` is null or `k < hi`) in UTF-8 byte order. `lo` is inclusive and `hi` is exclusive.

If both `lo` and `hi` are non-null and `lo >= hi`, the interval is empty and `entries` is `[]`.

The `range` result merges the committed snapshot (`commit_ts <= txn.start_ts`) with the transaction's own uncommitted puts and deletes: keys inserted or updated by the transaction inside the interval appear with its latest value; keys it deleted, or that are tombstoned in the snapshot, are omitted.

`entries` is strictly ascending in UTF-8 byte order of the keys, with no duplicate keys and no null values.

`abort(txn)` discards the transaction's write set and marks it aborted.

The uncommitted writes of an aborted transaction are never visible to any other transaction (G1a prevention).

## 4. Snapshot isolation

Every transaction executes against a consistent snapshot taken at the moment `begin` is processed.

Maintain a monotonically increasing `commit_ts` counter (the logical clock) starting at 0. On `begin`: `T.start_ts = current_clock`. On a successful `commit`: `current_clock += 1; T.commit_ts = current_clock`.

Read-only transactions may either omit incrementing the clock or take `commit_ts = current_clock`; either way they are treated as committing at that point in logical time for concurrency-overlap checks.

A transaction observes all and only the final writes of transactions that committed with `commit_ts <= T.start_ts`, plus its own uncommitted writes.

Uncommitted writes of other active transactions are never visible (G0, G1a, G1b). Writes of transactions that commit after `T` began are never visible to `T`, even when it re-reads the same key or range (OTV, PMP, G-single read skew).

First-Committer-Wins: if `T` has key `k` in its write set (put or delete) and another transaction has already committed a write to `k` with `commit_ts > T.start_ts`, then `T` must abort with `conflict`. Two concurrent transactions that write the same key must never both commit (P4 lost update, G0 dirty write).

First-Committer-Wins may be enforced eagerly (on `put`/`delete`) or at `commit`.

## 5. Serializable snapshot isolation

The engine must eliminate all serializability anomalies (zero cycles in the Adya Direct Serialization Graph, DSG = ww ∪ wr ∪ rw) using SSI. Snapshot Isolation alone allows write skew (G2-item), phantoms (G2), 3-transaction cycles and the read-only SI anomaly.

Two transactions `T1 != T2` are concurrent iff their execution intervals overlap. With `end_ts(T) = T.commit_ts` if `T` is committed and `+infinity` if it is active, `T1` and `T2` are concurrent iff `T1.start_ts < end_ts(T2)` and `T2.start_ts < end_ts(T1)` (neither committed before the other began).

Every transaction accumulates SIREAD locks, which never block writers or readers. A point SIREAD lock is acquired by `get(T, key)`.

A point SIREAD lock is acquired even if `get` returns null.

A `get` of a key the transaction has already written itself need not acquire the point lock (keeping it is also safe).

`range(T, lo, hi)` acquires a range (predicate) SIREAD lock on the half-open interval `[lo, hi)`.

The range SIREAD lock is acquired even if `range` returns `[]`.

A key `k` matches a transaction's SIREAD locks iff `k` is in its point-lock set, or some range lock `(lo, hi)` it holds satisfies (`lo` is null or `lo <= k`) and (`hi` is null or `k < hi`). The boundary is strict: `k == lo` matches `[lo, hi)`, `k == hi` does not.

A concurrent rw-antidependency `Tr -rw-> Tw` (`Tr != Tw`, neither aborted) exists whenever: (1) `Tr` and `Tw` are concurrent; (2) `Tw` writes a key `k` (put or delete) that is not visible to `Tr` (`Tw` is active, or committed with `Tw.commit_ts > Tr.start_ts`); and (3) `k` matches `Tr`'s SIREAD locks, acquired before `Tr` wrote `k` itself.

Both directions must be discovered. When `Tr` executes `get(k)` or `range(lo, hi)`, check all already-committed transactions `Tw` with `Tw.commit_ts > Tr.start_ts` whose write set matches, and record `Tr -rw-> Tw`. When `Tw` writes `k` (or at `Tw.commit()`), check all non-aborted (active and committed) transactions `Tr` concurrent with `Tw` whose SIREAD locks match, and record `Tr -rw-> Tw`.

Post-commit SIREAD retention: when a transaction commits, its SIREAD locks and rw-antidependency flags must NOT be freed immediately. They are retained until every transaction that was concurrent with it has finished (committed or aborted). Example: `T3` reads `y` and commits, then a concurrent `T1` writes `y` and tries to commit; without the retained lock `T1` cannot see `T3 -rw-> T1` and commits an unserializable cycle (read-only SI anomaly, delayed-commit write skew).

Dangerous structure: by Fekete et al. (2005) every cycle in the serialization graph of an SI execution contains two consecutive concurrent rw-antidependency edges `T1 -rw-> T2 -rw-> T3`, where `T2` is the pivot (`T1 != T2`, `T2 != T3`; `T1 == T3` is allowed and is two-transaction write skew).

At `commit(T)` (or eagerly during operations), after recording all rw-antidependencies involving `T` against non-aborted transactions, the engine must abort `T` with `conflict` if committing `T` would allow a dangerous structure `A -rw-> B -rw-> C` among non-aborted transactions in which the pivot or the successor is committed.

Rule 1, `T` is the pivot (`A -rw-> T -rw-> C`): `T` has an incoming concurrent rw from a non-aborted `A` and an outgoing concurrent rw to an already-committed `C` (or to `A` itself if `A` is committed).

Rule 2, `T` is the third transaction (`A -rw-> B -rw-> T`): `T` has an incoming concurrent rw from an already-committed `B`, and `B` has an incoming concurrent rw from a non-aborted `A`. Abort `T`.

Rule 3, `T` is the first transaction (`T -rw-> B -rw-> C`): `T` has an outgoing concurrent rw to an already-committed `B`, and `B` has an outgoing concurrent rw to an already-committed `C`. Abort `T`.

An implementation may abort eagerly when a dangerous structure with a committed participant forms during an operation, or use exact cycle detection on the concurrent DSG, provided it is sound and satisfies the liveness requirements.

When `T` aborts (explicitly or through `conflict`), every rw-edge incident to `T` is removed or ignored, so `T` cannot cause spurious aborts of other transactions. An aborted transaction never causes conflicts or rw-antidependencies for active or future transactions.

## 6. Liveness

Non-blocking snapshot reads: a transaction `T2` reading key `x` while a concurrent `T1` has an uncommitted put or delete of `x` must succeed immediately and return `T2`'s snapshot value (not abort). Even after `T1` commits, `T2` still reads its original snapshot value and can commit (if there is no dangerous structure).

Concurrent disjoint writes: multiple concurrent transactions writing disjoint keys, with no conflicting reads, must all commit (100% commit rate).

Read-only non-interference: concurrent read-only transactions that do not participate in a dangerous structure must all commit.

A single concurrent rw-edge `T1 -rw-> T2`, with no second consecutive rw-edge forming a dangerous structure, must not abort either transaction: both must commit.

Disjoint range scans must commit: if `T1` scans `[a, e)` and `T2` writes `"e"` (the exclusive upper bound) or `"m"`, there is no rw-antidependency and both must commit.

On all provably conflict-free schedules, 100% of transactions must commit (zero aborts).

On randomized multi-transaction schedules the engine must keep a non-trivial commit rate consistent with Cahill/PostgreSQL SSI: legitimate SSI false positives on genuine non-cyclic dangerous structures are permitted, aborting conflict-free transactions is not.

The engine must not cheat with a global serialization lock, single-writer-at-a-time, naive two-phase locking that aborts readers on concurrent writes, or abort-all.
