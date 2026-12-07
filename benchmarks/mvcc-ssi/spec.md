# MVCC + Serializable Snapshot Isolation (SSI) KV Engine — Specification

## 1. Overview & Deliverable

Build a single-binary, in-memory transactional key-value engine in Rust that implements **Multi-Version Concurrency Control (MVCC)** with **Snapshot Isolation (SI)** and **Serializable Snapshot Isolation (SSI)** (Cahill et al. / PostgreSQL `SERIALIZABLE` semantics).

- **Binary path:** `dist/mvcc-ssi` (release-built executable, e.g. `cargo build --release && mkdir -p dist && cp target/release/mvcc-ssi dist/mvcc-ssi`).
- **Interface:** Single-threaded CLI speaking **NDJSON** (newline-delimited JSON, one JSON object per line) over `stdin` and `stdout`.
- **Dependencies:** Standard library plus `serde` / `serde_json` (no external database, KV, or transaction crates).
- **Persistence:** Purely in-memory; each process starts with an empty key-value store and exits cleanly with exit code `0` upon `stdin` EOF.

The engine exposes exactly **7 operations**: `begin`, `get`, `put`, `delete`, `range`, `commit`, and `abort`.

---

## 2. Wire Protocol (NDJSON)

Each line read from `stdin` (ignoring blank/whitespace-only lines) is one JSON request object. The engine MUST process requests strictly in arrival order, write exactly **one** compact JSON response line to `stdout` per request, and **flush `stdout` after every line**.

### 2.1 Request & Response Schemas

| Operation | Request JSON | Success Response JSON |
| --- | --- | --- |
| `begin` | `{"op":"begin"}` | `{"ok":true,"txn":<int>}` |
| `get` | `{"op":"get","txn":<int>,"key":"<str>"}` | `{"ok":true,"value":"<str>" \| null}` |
| `put` | `{"op":"put","txn":<int>,"key":"<str>","value":"<str>"}` | `{"ok":true}` |
| `delete` | `{"op":"delete","txn":<int>,"key":"<str>"}` | `{"ok":true}` |
| `range` | `{"op":"range","txn":<int>,"lo":"<str>" \| null,"hi":"<str>" \| null}` | `{"ok":true,"entries":[["<k>","<v>"], ...]}` |
| `commit` | `{"op":"commit","txn":<int>}` | `{"ok":true}` |
| `abort` | `{"op":"abort","txn":<int>}` | `{"ok":true}` |

- **`txn` IDs:** `begin` MUST return a unique positive integer (`>= 1`; monotonic `1, 2, 3, ...` recommended).
- **`range` bounds:** `"lo"` and `"hi"` may be omitted or `null` to indicate unbounded below (`-∞`) or unbounded above (`+∞`).
- **Extra fields:** Responses MAY include additional diagnostic fields (e.g., `"commit_ts"`), which the scorer ignores, provided `"ok"` and the required payload fields match the schema above.

### 2.2 Error Responses

Any failed operation returns:

```json
{"ok": false, "error": "<code>"}
```

Defined error codes:

| Code | Meaning |
| --- | --- |
| `"conflict"` | Write-write conflict (First-Committer-Wins) or SSI serialization failure (`dangerous structure`). **The transaction is immediately aborted** and transitions to the aborted state. |
| `"invalid_txn"` | The `"txn"` ID was never issued by `begin`. |
| `"not_active"` | The `"txn"` ID refers to a transaction that has already committed or aborted (either explicitly via `abort` or automatically via an earlier `"conflict"`). |

If a transaction receives `{"ok": false, "error": "conflict"}` on **any** operation (`get`, `put`, `delete`, `range`, or `commit`), its write buffer MUST be discarded, its state MUST become aborted, and any subsequent operation referencing that `txn` MUST return `{"ok": false, "error": "not_active"}`.

---

## 3. Data Model & Operation Semantics

### 3.1 Keys, Values, and Ordering

- Keys and values are arbitrary UTF-8 strings (including the empty string `""`).
- Key ordering is **lexicographical UTF-8 byte order** (standard Rust `str::cmp` / `Ord` on `String`).

### 3.2 Point Operations (`get`, `put`, `delete`)

- **`get(txn, key)`** returns:
  1. If `txn` has previously executed `put(txn, key, v)` or `delete(txn, key)`, the most recent uncommitted value (or `null` if deleted) — **Read-Your-Own-Writes (RYOW)**.
  2. Otherwise, the value of the latest committed version of `key` with `commit_ts <= txn.start_ts`, or `null` if no such version exists or that version is a tombstone.
- **`put(txn, key, value)`** records `(key -> value)` in `txn`'s local write set. A `put` ALWAYS adds `key` to `txn`'s write set, even if `value` equals the key's existing value.
- **`delete(txn, key)`** records `(key -> TOMBSTONE)` in `txn`'s local write set. Deleting a non-existent key is valid (`{"ok": true}`) and ALWAYS adds `key` to `txn`'s write set as a tombstone.

### 3.3 Range Scan (`range`)

- **`range(txn, lo, hi)`** evaluates the **half-open** interval `[lo, hi)`:
  - Key `k` matches iff `(lo is null OR lo <= k)` AND `(hi is null OR k < hi)` in UTF-8 byte order.
  - Note: `lo` is **inclusive**; `hi` is **exclusive**. If both `lo` and `hi` are non-null and `lo >= hi`, the interval is empty and `"entries"` is `[]`.
- The result merges the committed snapshot (`commit_ts <= txn.start_ts`) with `txn`'s own uncommitted `put`s and `delete`s (RYOW):
  - Keys inserted or updated by `txn` within `[lo, hi)` appear with `txn`'s latest value.
  - Keys deleted by `txn` (or tombstoned in the snapshot) are omitted.
- `"entries"` MUST be sorted in strictly ascending UTF-8 byte order of keys, with no duplicate keys and no `null` values.

### 3.4 Explicit Abort (`abort`)

- **`abort(txn)`** discards `txn`'s write set and marks `txn` as aborted.
- An aborted transaction's uncommitted writes MUST NEVER be visible to any other transaction (`G1a` prevention).
- An aborted transaction MUST NOT cause conflicts or `rw`-antidependencies for any remaining active or future transactions.

---

## 4. MVCC Snapshot Isolation (SI) Requirements

Every transaction `T` executes against a **consistent snapshot** taken at the moment `begin` is processed:

1. **Logical Clock:** Maintain a monotonically increasing `commit_ts` counter starting at `0`.
   - On `begin`: `T.start_ts = current_clock`.
   - On successful `commit`: `current_clock += 1; T.commit_ts = current_clock`. (Read-only transactions MAY either omit incrementing `current_clock` or assign `T.commit_ts = current_clock`; either way, `T` is treated as committing at that point in logical time for concurrency overlap checks.)
2. **Snapshot Visibility:** `T` observes all and only the final writes of transactions `Tw` that committed with `Tw.commit_ts <= T.start_ts` (plus `T`'s own uncommitted writes).
   - Uncommitted writes of other active transactions are NEVER visible (`G0`, `G1a`, `G1b`).
   - Writes of transactions that commit *after* `T` began (`Tw.commit_ts > T.start_ts`) are NEVER visible to `T`, even if `T` re-reads the same key or range (`OTV`, `PMP`, `G-single` read skew).
3. **First-Committer-Wins (`ww`-Conflict Detection):**
   - If `T` has key `k` in its write set (`put` or `delete`) and another transaction `Tw` (`Tw != T`) has already committed a write (`put` or `delete`) to `k` with `Tw.commit_ts > T.start_ts`, then `T` MUST abort with `{"ok": false, "error": "conflict"}`.
   - First-Committer-Wins MAY be enforced either eagerly (on `put`/`delete`) or at `commit`.
   - Two concurrent transactions that write the same key MUST NEVER both commit (`P4` lost update, `G0` dirty write).

---

## 5. Serializable Snapshot Isolation (SSI) Requirements

Snapshot Isolation alone allows **write skew (`G2-item`)**, **phantom anomalies (`G2`)**, **3-transaction cycles**, and the **read-only SI anomaly**. The engine MUST eliminate ALL serializability anomalies (zero cycles in the Adya Direct Serialization Graph `DSG = ww ∪ wr ∪ rw`) using **Serializable Snapshot Isolation (SSI)**.

### 5.1 Concurrency Interval

Two transactions `T1` and `T2` (`T1 != T2`) are **concurrent** iff their execution intervals overlap:
- Define `end_ts(T) = T.commit_ts` if `T` is committed, or `+∞` if `T` is active.
- `T1` and `T2` are concurrent iff `T1.start_ts < end_ts(T2)` AND `T2.start_ts < end_ts(T1)`.
  (Equivalently, neither committed before the other began.)

### 5.2 `SIREAD` Locks (Point & Predicate/Range)

Every transaction `T` accumulates `SIREAD` locks (which NEVER block writers or readers):
- **Point `SIREAD` lock:** `get(T, key)` acquires a point `SIREAD` lock on `key` (even if `get` returns `null`!), unless `T` had already written `key` itself prior to this read (though keeping the lock is also safe; see §5.3).
- **Range / Predicate `SIREAD` lock:** `range(T, lo, hi)` acquires a predicate `SIREAD` lock on the half-open interval `[lo, hi)` (even if `range` returns `[]`!).
- A key `k` **matches** `T`'s `SIREAD` locks iff:
  - `k` is in `T`'s point `SIREAD` set, OR
  - There exists a range `SIREAD` lock `(lo, hi)` held by `T` such that `(lo is null OR lo <= k)` AND `(hi is null OR k < hi)`.
  - Note the strict half-open boundary: `k == lo` MATCHES `[lo, hi)`, while `k == hi` does NOT match `[lo, hi)`.

### 5.3 `rw`-Antidependency Tracking

A **concurrent `rw`-antidependency** `Tr -rw-> Tw` (`Tr != Tw`, neither aborted) exists whenever:
1. `Tr` and `Tw` are **concurrent** (§5.1);
2. `Tw` writes a key `k` (`put` or `delete`) that is **not visible** to `Tr` (i.e., `Tw` is active, or `Tw` committed with `Tw.commit_ts > Tr.start_ts`); and
3. `k` matches `Tr`'s `SIREAD` locks (acquired via `get` or `range`, before `Tr` wrote `k` itself).

Both directions must be discovered:
- **Reader sees past concurrent commit:** When `Tr` executes `get(k)` or `range(lo, hi)`, check all already-committed transactions `Tw` with `Tw.commit_ts > Tr.start_ts` whose write set contains a key matching `k` or `[lo, hi)` -> record `Tr -rw-> Tw`.
- **Writer conflicts with active or committed reader:** When `Tw` writes `k` (or at `Tw.commit()`), check all non-aborted (active **and** committed) transactions `Tr` concurrent with `Tw` whose `SIREAD` locks match `k` -> record `Tr -rw-> Tw`.

### 5.4 Post-Commit `SIREAD` Retention

**Critical requirement:** When a transaction `T` commits, its `SIREAD` locks and `rw`-antidependency flags MUST NOT be immediately freed. They MUST be retained until all transactions that were concurrent with `T` have finished (committed or aborted).

Why: In the **Read-Only SI Anomaly** (§7.2) and in **delayed-commit write skew**, a transaction `T3` may read `y`, commit, and *then* a concurrent `T1` writes `y` and attempts to commit. If `T3`'s `SIREAD` lock on `y` was discarded on `T3.commit()`, `T1` will fail to detect `T3 -rw-> T1` and commit an unserializable cycle.

### 5.5 Dangerous Structure Detection (`T1 -rw-> T2 -rw-> T3`)

By Fekete et al. (2005) Theorem 2.1, every cycle in the serialization graph of a Snapshot Isolation execution contains two consecutive concurrent `rw`-antidependency edges:

```text
T1 --rw--> T2 --rw--> T3
```

where `T2` is the **pivot** transaction (`T1 != T2`, `T2 != T3`; note `T1 == T3` is allowed and represents 2-transaction write skew).

At `commit(T)` (or eagerly during operations), after recording all `rw`-antidependencies involving `T` against non-aborted transactions, the engine MUST abort `T` with `{"ok": false, "error": "conflict"}` if committing `T` would allow a dangerous structure `A -rw-> B -rw-> C` among non-aborted transactions where the pivot or successor is committed (specifically, any of the following holds):

1. **`T` is the pivot (`A -rw-> T -rw-> C`):** `T` has an incoming concurrent `rw` from non-aborted `A` AND an outgoing concurrent `rw` to an already-committed `C` (or to `A` itself if `A` is committed; note that checking `C` committed handles all 6 commit orderings when combined with rules 2 and 3).
2. **`T` is the third transaction (`A -rw-> B -rw-> T`):** `T` has an incoming concurrent `rw` from an already-committed `B`, and `B` has an incoming concurrent `rw` from a non-aborted `A`.
3. **`T` is the first transaction (`T -rw-> B -rw-> C`):** `T` has an outgoing concurrent `rw` to an already-committed `B`, and `B` has an outgoing concurrent `rw` to an already-committed `C`.

*(Note: Implementations may also abort eagerly when a dangerous structure with a committed participant is formed during `get`/`put`/`delete`/`range`, or use exact cycle detection on the concurrent DSG, provided they satisfy both soundness and §6 liveness.)*

When `T` aborts (explicitly or via `"conflict"`), any `rw`-edges incident to `T` MUST be removed/ignored so `T` cannot cause spurious aborts of other transactions.

---

## 6. Liveness & Anti-Cheat Requirements

To prevent trivial cheats (global serialization lock, single-writer-at-a-time, naive 2PL that aborts readers on concurrent writes, or abort-all), the engine MUST satisfy all of the following:

1. **Non-Blocking Snapshot Reads:** A transaction `T2` reading key `x` while a concurrent `T1` has an uncommitted `put(x, ...)` or `delete(x)` MUST succeed immediately and return `T2`'s snapshot value (NOT abort). Even after `T1` commits, `T2` MUST still read its original snapshot value and be able to commit (if no dangerous structure exists).
2. **Concurrent Disjoint Writes:** Multiple concurrent transactions writing disjoint keys (with no conflicting reads) MUST ALL commit (`100%` commit rate).
3. **Read-Only Non-Interference:** Concurrent read-only transactions that do not participate in a dangerous structure MUST ALL commit (`100%` commit rate).
4. **Single `rw`-Antidependency Must Commit:** A single concurrent `rw`-edge `T1 -rw-> T2` (with no second consecutive `rw`-edge forming a dangerous structure) MUST NOT abort either `T1` or `T2`. Both MUST commit.
5. **Disjoint Range Scans Must Commit:** If `T1` scans `[a, e)` and `T2` writes `"e"` (exclusive upper bound!) or `"m"`, there is NO `rw`-antidependency; both MUST commit.
6. **Conflict-Free Schedule Floor (`100%`):** On all provably conflict-free schedules in the benchmark suite, `100%` of transactions MUST commit (zero aborts).
7. **General Workload Commit Floor:** On randomized multi-transaction schedules, the engine MUST maintain a non-trivial commit rate consistent with Cahill/PostgreSQL SSI (legitimate SSI false positives on genuine non-cyclic dangerous structures `T1 -rw-> T2 -rw-> T3` are permitted; aborting conflict-free transactions is not).

---

## 7. Worked Examples

### 7.1 Two-Transaction Write Skew (`G2-item`)

Initial state: `x = "1"`, `y = "1"`.

```text
T1: begin                     -> ok, txn=1 (start_ts=0)
T2: begin                     -> ok, txn=2 (start_ts=0)
T1: get("x")                  -> "1" (SIREAD(T1, "x"))
T2: get("y")                  -> "1" (SIREAD(T2, "y"))
T1: put("y", "0")             -> ok
T2: put("x", "0")             -> ok
T1: commit                    -> ok (T2 -rw-> T1 recorded; T1 has in only -> commits)
T2: commit                    -> {"ok":false,"error":"conflict"}
                                 (T1 -rw-> T2 recorded via retained SIREAD(T1, "x");
                                  T2 has in(T1) and out(T1 committed) -> ABORT!)
```

### 7.2 Read-Only SI Anomaly (Fekete et al. / Post-Commit `SIREAD` Retention)

Initial state: `x = "0"`, `y = "0"`.

```text
T1: begin                     -> txn=1 (start_ts=0)
T2: begin                     -> txn=2 (start_ts=0)
T1: get("x")                  -> "0" (SIREAD(T1, "x"))
T1: get("y")                  -> "0" (SIREAD(T1, "y"))
T2: get("x")                  -> "0" (SIREAD(T2, "x"))
T2: put("x", "-11")           -> ok
T2: commit                    -> ok (commit_ts=1; T1 -rw-> T2 recorded)
T3: begin                     -> txn=3 (start_ts=1, read-only)
T3: get("x")                  -> "-11" (sees T2: T2 -wr-> T3)
T3: get("y")                  -> "0"   (SIREAD(T3, "y"))
T3: commit                    -> ok (commit_ts=2; SIREAD(T3, "y") RETAINED!)
T1: put("y", "20")            -> ok
T1: commit                    -> {"ok":false,"error":"conflict"}
                                 (T3 -rw-> T1 recorded via retained SIREAD(T3, "y");
                                  T1 is pivot: T3 -rw-> T1 -rw-> T2 with T2 committed -> ABORT!)
```

### 7.3 Phantom Write Skew (`G2` via `range`)

Initial state: empty.

```text
T1: begin                     -> txn=1
T2: begin                     -> txn=2
T1: range("a", "z")           -> [] (SIREAD(T1, ["a","z")))
T2: range("a", "z")           -> [] (SIREAD(T2, ["a","z")))
T1: put("b", "v1")            -> ok
T2: put("c", "v2")            -> ok
T1: commit                    -> ok (T2 -rw-> T1 via range ["a","z") matching "b")
T2: commit                    -> {"ok":false,"error":"conflict"}
                                 (T1 -rw-> T2 via retained range ["a","z") matching "c")
```

### 7.4 Single `rw`-Edge (MUST Both Commit)

Initial state: `x = "0"`, `y = "0"`.

```text
T1: begin                     -> txn=1
T2: begin                     -> txn=2
T1: get("x")                  -> "0" (SIREAD(T1, "x"))
T2: put("x", "1")             -> ok
T2: commit                    -> ok (T1 -rw-> T2)
T1: put("y", "1")             -> ok
T1: commit                    -> ok (only one rw-edge T1 -rw-> T2; NO dangerous structure -> COMMIT!)
```

---

## 8. Building & Scoring

```bash
cargo build --release
mkdir -p dist && cp target/release/mvcc-ssi dist/mvcc-ssi

python3 score.py --bin dist/mvcc-ssi --json-out results/out.json --md-out results/out.md
```

The scorer prints a summary line:

```text
MVCC_SCORE passed=X/Y (Z%) ...
```

and exits `0` iff all tests pass (`100%`).
