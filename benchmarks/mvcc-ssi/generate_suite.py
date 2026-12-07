#!/usr/bin/env python3
"""Deterministic generator for suite.json (MVCC + SSI Benchmark).

Generates 219 deterministic test cases across 6 categories:
  - protocol_and_mvcc (15): CRUD, RYOW, tombstones, range boundaries, errors
  - hermitage_si (14): Kleppmann Hermitage G0, G1a/b/c, OTV, PMP, P4, G-single
  - liveness_nonblocking (12): Non-blocking snapshot reads, disjoint writes, single rw-edge
  - hermitage_ssi (18): G2-item, 3-txn write skew, G2 phantoms, read-only SI anomaly, post-commit SIREAD
  - randomized_conflict_free (40): Provably conflict-free seeded schedules (100% commit floor)
  - randomized_ssi_dsg (120): High-contention seeded multi-txn histories (Adya DSG cycle checker)
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Dict, List


def make_test(
    test_id: str,
    category: str,
    description: str,
    steps: List[Dict[str, Any]],
    checks: Dict[str, Any] | None = None,
    seed: int | None = None,
) -> Dict[str, Any]:
    return {
        "id": test_id,
        "category": category,
        "description": description,
        "seed": seed,
        "steps": steps,
        "checks": checks or {},
    }


def setup_kv(pairs: List[tuple[str, str]], alias: str = "T0") -> List[Dict[str, Any]]:
    steps: List[Dict[str, Any]] = [{"op": "begin", "alias": alias}]
    for k, v in pairs:
        steps.append({"op": "put", "txn": alias, "key": k, "value": v})
    steps.append({"op": "commit", "txn": alias})
    return steps


def build_protocol_and_mvcc() -> List[Dict[str, Any]]:
    cat = "protocol_and_mvcc"
    tests: List[Dict[str, Any]] = []

    # 1. Basic put/get/commit
    tests.append(make_test(
        f"{cat}/basic_put_get_commit", cat,
        "Basic put, get, commit, and subsequent read",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "get", "txn": "T1", "key": "a", "expect": None},
            {"op": "put", "txn": "T1", "key": "a", "value": "1"},
            {"op": "get", "txn": "T1", "key": "a", "expect": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T2", "key": "a", "expect": "1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T1", "T2"]},
    ))

    # 2. Read-your-own-writes (overwrite + delete + re-put)
    tests.append(make_test(
        f"{cat}/ryow_put_delete_reput", cat,
        "Read-your-own-writes across put, overwrite, delete, and re-put",
        setup_kv([("k", "init")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "get", "txn": "T1", "key": "k", "expect": "init"},
            {"op": "put", "txn": "T1", "key": "k", "value": "v1"},
            {"op": "get", "txn": "T1", "key": "k", "expect": "v1"},
            {"op": "delete", "txn": "T1", "key": "k"},
            {"op": "get", "txn": "T1", "key": "k", "expect": None},
            {"op": "put", "txn": "T1", "key": "k", "value": "v2"},
            {"op": "get", "txn": "T1", "key": "k", "expect": "v2"},
            {"op": "commit", "txn": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T2", "key": "k", "expect": "v2"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 3. Delete existing and non-existent keys
    tests.append(make_test(
        f"{cat}/delete_tombstone_and_missing", cat,
        "Delete removes existing key and succeeds on missing key",
        setup_kv([("a", "1"), ("b", "2")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "delete", "txn": "T1", "key": "a"},
            {"op": "delete", "txn": "T1", "key": "missing"},
            {"op": "get", "txn": "T1", "key": "a", "expect": None},
            {"op": "get", "txn": "T1", "key": "missing", "expect": None},
            {"op": "commit", "txn": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T2", "key": "a", "expect": None},
            {"op": "get", "txn": "T2", "key": "b", "expect": "2"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 4. Explicit abort discards writes
    tests.append(make_test(
        f"{cat}/explicit_abort_rollback", cat,
        "Explicit abort rolls back puts and deletes",
        setup_kv([("x", "orig")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "put", "txn": "T1", "key": "x", "value": "bad"},
            {"op": "put", "txn": "T1", "key": "y", "value": "temp"},
            {"op": "abort", "txn": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "orig"},
            {"op": "get", "txn": "T2", "key": "y", "expect": None},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T2"]},
    ))

    # 5. Range half-open [lo, hi)
    tests.append(make_test(
        f"{cat}/range_half_open", cat,
        "Range scan respects inclusive lo and exclusive hi",
        setup_kv([("a", "1"), ("b", "2"), ("c", "3"), ("d", "4")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "range", "txn": "T1", "lo": "b", "hi": "d", "expect": [["b", "2"], ["c", "3"]]},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1"]},
    ))

    # 6. Range unbounded lo / hi / both
    tests.append(make_test(
        f"{cat}/range_unbounded", cat,
        "Range scan handles null lo, null hi, and both null",
        setup_kv([("a", "1"), ("b", "2"), ("c", "3")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "range", "txn": "T1", "lo": None, "hi": "b", "expect": [["a", "1"]]},
            {"op": "range", "txn": "T1", "lo": "b", "hi": None, "expect": [["b", "2"], ["c", "3"]]},
            {"op": "range", "txn": "T1", "lo": None, "hi": None, "expect": [["a", "1"], ["b", "2"], ["c", "3"]]},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1"]},
    ))

    # 7. Range lo >= hi returns empty
    tests.append(make_test(
        f"{cat}/range_empty_bounds", cat,
        "Range scan with lo == hi or lo > hi returns empty list",
        setup_kv([("a", "1"), ("b", "2"), ("c", "3")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "range", "txn": "T1", "lo": "b", "hi": "b", "expect": []},
            {"op": "range", "txn": "T1", "lo": "c", "hi": "a", "expect": []},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1"]},
    ))

    # 8. Range RYOW merge (insert, update, delete)
    tests.append(make_test(
        f"{cat}/range_ryow_merge", cat,
        "Range scan merges uncommitted puts, overwrites, and deletes",
        setup_kv([("a", "1"), ("c", "3"), ("e", "5")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "put", "txn": "T1", "key": "b", "value": "2"},
            {"op": "put", "txn": "T1", "key": "c", "value": "30"},
            {"op": "delete", "txn": "T1", "key": "e"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "f", "expect": [["a", "1"], ["b", "2"], ["c", "30"]]},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1"]},
    ))

    # 9. Empty string key and value + UTF-8 byte order
    tests.append(make_test(
        f"{cat}/empty_string_and_utf8_order", cat,
        "Empty string key/value and strict UTF-8 lexicographical order",
        setup_kv([("", "empty"), ("B", "upper"), ("a", "lower"), ("a0", "a0"), ("é", "utf8")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "get", "txn": "T1", "key": "", "expect": "empty"},
            {"op": "range", "txn": "T1", "lo": None, "hi": None,
             "expect": [["", "empty"], ["B", "upper"], ["a", "lower"], ["a0", "a0"], ["é", "utf8"]]},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1"]},
    ))

    # 10. Invalid txn ID error
    tests.append(make_test(
        f"{cat}/error_invalid_txn", cat,
        "Operations on unknown txn ID return invalid_txn",
        [
            {"op": "get", "raw_txn": 9999, "key": "a", "expect_error": "invalid_txn"},
            {"op": "put", "raw_txn": 9999, "key": "a", "value": "1", "expect_error": "invalid_txn"},
            {"op": "commit", "raw_txn": 9999, "expect_error": "invalid_txn"},
            {"op": "abort", "raw_txn": 9999, "expect_error": "invalid_txn"},
        ],
        {"min_commits": 0},
    ))

    # 11. Post-commit not_active error
    tests.append(make_test(
        f"{cat}/error_post_commit_not_active", cat,
        "Operations on committed txn return not_active",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "put", "txn": "T1", "key": "a", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "get", "txn": "T1", "key": "a", "expect_error": "not_active"},
            {"op": "put", "txn": "T1", "key": "a", "value": "2", "expect_error": "not_active"},
            {"op": "commit", "txn": "T1", "expect_error": "not_active"},
            {"op": "abort", "txn": "T1", "expect_error": "not_active"},
        ],
        {"must_commit": ["T1"]},
    ))

    # 12. Post-abort not_active error
    tests.append(make_test(
        f"{cat}/error_post_abort_not_active", cat,
        "Operations on explicitly aborted txn return not_active",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "abort", "txn": "T1"},
            {"op": "get", "txn": "T1", "key": "a", "expect_error": "not_active"},
            {"op": "commit", "txn": "T1", "expect_error": "not_active"},
            {"op": "abort", "txn": "T1", "expect_error": "not_active"},
        ],
        {"min_commits": 0},
    ))

    # 13. Post-conflict not_active error
    tests.append(make_test(
        f"{cat}/error_post_conflict_not_active", cat,
        "Transaction aborted by conflict transitions to not_active",
        setup_kv([("x", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "put", "txn": "T2", "key": "x", "value": "2"},
            {"op": "commit", "txn": "T2", "expect_error": "conflict"},
            {"op": "get", "txn": "T2", "key": "x", "expect_error": "not_active"},
            {"op": "abort", "txn": "T2", "expect_error": "not_active"},
        ],
        {"must_commit": ["T0", "T1"], "allow_eager_conflict": True},
    ))

    # 14. Multi-version chain reads across 3 snapshots
    tests.append(make_test(
        f"{cat}/mvcc_multi_version_chain", cat,
        "Three concurrent snapshots each observe their exact historical version",
        setup_kv([("k", "v0")]) + [
            {"op": "begin", "alias": "R0"},
            {"op": "begin", "alias": "W1"},
            {"op": "put", "txn": "W1", "key": "k", "value": "v1"},
            {"op": "commit", "txn": "W1"},
            {"op": "begin", "alias": "R1"},
            {"op": "begin", "alias": "W2"},
            {"op": "put", "txn": "W2", "key": "k", "value": "v2"},
            {"op": "commit", "txn": "W2"},
            {"op": "begin", "alias": "R2"},
            {"op": "get", "txn": "R0", "key": "k", "expect": "v0"},
            {"op": "get", "txn": "R1", "key": "k", "expect": "v1"},
            {"op": "get", "txn": "R2", "key": "k", "expect": "v2"},
            {"op": "commit", "txn": "R0"},
            {"op": "commit", "txn": "R1"},
            {"op": "commit", "txn": "R2"},
        ],
        {"must_commit": ["T0", "W1", "W2", "R0", "R1", "R2"]},
    ))

    # 15. Re-creating a deleted key across versions
    tests.append(make_test(
        f"{cat}/mvcc_delete_recreate_chain", cat,
        "Snapshots across create -> delete -> recreate see exact states",
        setup_kv([("k", "v1")]) + [
            {"op": "begin", "alias": "R1"},
            {"op": "begin", "alias": "D1"},
            {"op": "delete", "txn": "D1", "key": "k"},
            {"op": "commit", "txn": "D1"},
            {"op": "begin", "alias": "R2"},
            {"op": "begin", "alias": "W2"},
            {"op": "put", "txn": "W2", "key": "k", "value": "v2"},
            {"op": "commit", "txn": "W2"},
            {"op": "begin", "alias": "R3"},
            {"op": "get", "txn": "R1", "key": "k", "expect": "v1"},
            {"op": "get", "txn": "R2", "key": "k", "expect": None},
            {"op": "get", "txn": "R3", "key": "k", "expect": "v2"},
            {"op": "commit", "txn": "R1"},
            {"op": "commit", "txn": "R2"},
            {"op": "commit", "txn": "R3"},
        ],
        {"must_commit": ["T0", "D1", "W2", "R1", "R2", "R3"]},
    ))

    return tests


def build_hermitage_si() -> List[Dict[str, Any]]:
    cat = "hermitage_si"
    tests: List[Dict[str, Any]] = []

    # 1. G0: Dirty Write / Write Cycles
    tests.append(make_test(
        f"{cat}/g0_dirty_write", cat,
        "Hermitage G0: Concurrent writes to overlapping keys (x, y) must not both commit",
        setup_kv([("x", "0"), ("y", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "1"},
            {"op": "put", "txn": "T2", "key": "x", "value": "2"},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "put", "txn": "T2", "key": "y", "value": "2"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 2. G1a: Aborted Reads (point get)
    tests.append(make_test(
        f"{cat}/g1a_aborted_read_get", cat,
        "Hermitage G1a: Uncommitted write from aborted txn must never be visible to get",
        setup_kv([("x", "10")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "101"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "10"},
            {"op": "abort", "txn": "T1"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "10"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T2"]},
    ))

    # 3. G1a: Aborted Reads (range scan)
    tests.append(make_test(
        f"{cat}/g1a_aborted_read_range", cat,
        "Hermitage G1a: Uncommitted insert/delete from aborted txn invisible to range",
        setup_kv([("a", "1"), ("c", "3")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "b", "value": "2"},
            {"op": "delete", "txn": "T1", "key": "a"},
            {"op": "range", "txn": "T2", "lo": "a", "hi": "z", "expect": [["a", "1"], ["c", "3"]]},
            {"op": "abort", "txn": "T1"},
            {"op": "range", "txn": "T2", "lo": "a", "hi": "z", "expect": [["a", "1"], ["c", "3"]]},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T2"]},
    ))

    # 4. G1b: Intermediate Reads (point get)
    tests.append(make_test(
        f"{cat}/g1b_intermediate_read_get", cat,
        "Hermitage G1b: Intermediate uncommitted value must never be visible",
        setup_kv([("x", "10")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "101"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "10"},
            {"op": "put", "txn": "T1", "key": "x", "value": "102"},
            {"op": "commit", "txn": "T1"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "10"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 5. G1b: Intermediate Reads (range)
    tests.append(make_test(
        f"{cat}/g1b_intermediate_read_range", cat,
        "Hermitage G1b: Intermediate uncommitted write invisible to range scan",
        setup_kv([("k1", "10")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "k1", "value": "mid"},
            {"op": "range", "txn": "T2", "lo": "k0", "hi": "k9", "expect": [["k1", "10"]]},
            {"op": "put", "txn": "T1", "key": "k1", "value": "final"},
            {"op": "commit", "txn": "T1"},
            {"op": "range", "txn": "T2", "lo": "k0", "hi": "k9", "expect": [["k1", "10"]]},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 6. G1c: Circular Information Flow (SI prevents T2 from seeing T1's committed write)
    tests.append(make_test(
        f"{cat}/g1c_circular_info_flow", cat,
        "Hermitage G1c: Concurrent T2 must not observe T1's newly committed write (no wr cycle)",
        setup_kv([("x", "10"), ("y", "20")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "11"},
            {"op": "put", "txn": "T2", "key": "y", "value": "22"},
            {"op": "commit", "txn": "T1"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "10"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 7. OTV: Observed Transaction Vanishes
    tests.append(make_test(
        f"{cat}/otv_observed_txn_vanishes", cat,
        "Hermitage OTV: T3 snapshot never observes partial/vanishing updates from T1/T2",
        setup_kv([("x", "10"), ("y", "20")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "put", "txn": "T1", "key": "x", "value": "11"},
            {"op": "put", "txn": "T1", "key": "y", "value": "19"},
            {"op": "commit", "txn": "T1"},
            {"op": "put", "txn": "T2", "key": "x", "value": "12"},
            {"op": "get", "txn": "T3", "key": "x", "expect": "10"},
            {"op": "get", "txn": "T3", "key": "y", "expect": "20"},
            {"op": "commit", "txn": "T2"},
            {"op": "commit", "txn": "T3"},
        ],
        {"must_commit": ["T0", "T1", "T3"], "not_all_commit": ["T1", "T2"]},
    ))

    # 8. PMP: Predicate-Many-Preceders (read-only repeatable range)
    tests.append(make_test(
        f"{cat}/pmp_read_repeatable_range", cat,
        "Hermitage PMP (read): Concurrent insert into range does not appear on re-scan",
        setup_kv([("a", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "z", "expect": [["a", "1"]]},
            {"op": "put", "txn": "T2", "key": "b", "value": "2"},
            {"op": "commit", "txn": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "z", "expect": [["a", "1"]]},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 9. PMP-write: Predicate-Many-Preceders (write conflict via FCW)
    tests.append(make_test(
        f"{cat}/pmp_write_fcw", cat,
        "Hermitage PMP (write): Concurrent updates to same key after range scan conflict via FCW",
        setup_kv([("a", "1"), ("b", "2")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "z", "expect": [["a", "1"], ["b", "2"]]},
            {"op": "put", "txn": "T2", "key": "a", "value": "10"},
            {"op": "put", "txn": "T2", "key": "b", "value": "20"},
            {"op": "commit", "txn": "T2"},
            {"op": "put", "txn": "T1", "key": "a", "value": "100"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 10. P4: Lost Update (put/put)
    tests.append(make_test(
        f"{cat}/p4_lost_update_put_put", cat,
        "Hermitage P4: Concurrent read-modify-write on same key must abort second committer",
        setup_kv([("x", "10")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "10"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "10"},
            {"op": "put", "txn": "T1", "key": "x", "value": "11"},
            {"op": "put", "txn": "T2", "key": "x", "value": "12"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 11. P4: Lost Update (put vs delete)
    tests.append(make_test(
        f"{cat}/p4_lost_update_put_delete", cat,
        "Hermitage P4: Concurrent put and delete on same key must conflict via FCW",
        setup_kv([("x", "10")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "11"},
            {"op": "delete", "txn": "T2", "key": "x"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 12. P4: Lost Update (delete vs put on missing key)
    tests.append(make_test(
        f"{cat}/p4_lost_update_delete_put_missing", cat,
        "Hermitage P4: Concurrent delete (even on missing key) and put conflict via FCW",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "delete", "txn": "T1", "key": "x"},
            {"op": "put", "txn": "T2", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 13. G-single: Read Skew (point get)
    tests.append(make_test(
        f"{cat}/g_single_read_skew_get", cat,
        "Hermitage G-single: Read-only T1 sees consistent snapshot across T2 multi-key commit",
        setup_kv([("x", "10"), ("y", "20")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "10"},
            {"op": "put", "txn": "T2", "key": "x", "value": "15"},
            {"op": "put", "txn": "T2", "key": "y", "value": "15"},
            {"op": "commit", "txn": "T2"},
            {"op": "get", "txn": "T1", "key": "y", "expect": "20"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 14. G-single: Read Skew (range scan)
    tests.append(make_test(
        f"{cat}/g_single_read_skew_range", cat,
        "Hermitage G-single (range): T1 range scan after T2 commit still sees T1 snapshot",
        setup_kv([("a", "10"), ("b", "20")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "a", "expect": "10"},
            {"op": "put", "txn": "T2", "key": "a", "value": "15"},
            {"op": "put", "txn": "T2", "key": "b", "value": "15"},
            {"op": "put", "txn": "T2", "key": "c", "value": "30"},
            {"op": "commit", "txn": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "z", "expect": [["a", "10"], ["b", "20"]]},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    return tests


def build_liveness_nonblocking() -> List[Dict[str, Any]]:
    cat = "liveness_nonblocking"
    tests: List[Dict[str, Any]] = []

    # 1. Non-blocking snapshot read while writer holds uncommitted write
    tests.append(make_test(
        f"{cat}/nonblocking_read_during_uncommitted_write", cat,
        "Liveness: T2 reads x non-blockingly while T1 has uncommitted write to x",
        setup_kv([("x", "old")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "x", "value": "new"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "old"},
            {"op": "commit", "txn": "T1"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "old"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 2. 2 concurrent disjoint writers
    tests.append(make_test(
        f"{cat}/concurrent_disjoint_writers_2", cat,
        "Liveness: Two concurrent transactions writing disjoint keys must both commit",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "put", "txn": "T1", "key": "a", "value": "1"},
            {"op": "put", "txn": "T2", "key": "b", "value": "2"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T1", "T2"]},
    ))

    # 3. 5 concurrent disjoint writers (blocks global-lock / single-writer cheats)
    steps_5: List[Dict[str, Any]] = []
    for i in range(1, 6):
        steps_5.append({"op": "begin", "alias": f"T{i}"})
    for i in range(1, 6):
        steps_5.append({"op": "get", "txn": f"T{i}", "key": f"k{i}", "expect": None})
        steps_5.append({"op": "put", "txn": f"T{i}", "key": f"k{i}", "value": f"v{i}"})
    for i in [3, 1, 5, 2, 4]:
        steps_5.append({"op": "commit", "txn": f"T{i}"})
    tests.append(make_test(
        f"{cat}/concurrent_disjoint_writers_5", cat,
        "Liveness: Five concurrent transactions on disjoint keys must all commit",
        steps_5,
        {"must_commit": ["T1", "T2", "T3", "T4", "T5"]},
    ))

    # 4. Read-only txns concurrent with multiple writers
    tests.append(make_test(
        f"{cat}/readonly_non_interference", cat,
        "Liveness: Read-only transactions overlapping disjoint writers must all commit",
        setup_kv([("a", "1"), ("b", "2"), ("c", "3")]) + [
            {"op": "begin", "alias": "R1"},
            {"op": "begin", "alias": "W1"},
            {"op": "begin", "alias": "W2"},
            {"op": "get", "txn": "R1", "key": "a", "expect": "1"},
            {"op": "put", "txn": "W1", "key": "b", "value": "20"},
            {"op": "put", "txn": "W2", "key": "c", "value": "30"},
            {"op": "commit", "txn": "W1"},
            {"op": "commit", "txn": "W2"},
            {"op": "get", "txn": "R1", "key": "b", "expect": "2"},
            {"op": "commit", "txn": "R1"},
        ],
        {"must_commit": ["T0", "R1", "W1", "W2"]},
    ))

    # 5. Single rw-antidependency MUST commit (T1 -rw-> T2 only)
    tests.append(make_test(
        f"{cat}/single_rw_edge_commits_writer_first", cat,
        "Liveness: Single rw-edge T1 -rw-> T2 (writer commits first) must commit both",
        setup_kv([("x", "0"), ("y", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T2"},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 6. Single rw-antidependency MUST commit (reader commits first)
    tests.append(make_test(
        f"{cat}/single_rw_edge_commits_reader_first", cat,
        "Liveness: Single rw-edge T1 -rw-> T2 (reader commits first) must commit both",
        setup_kv([("x", "0"), ("y", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "put", "txn": "T2", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 7. Disjoint range scan and write MUST commit
    tests.append(make_test(
        f"{cat}/disjoint_range_and_write", cat,
        "Liveness: Range [a, e) and concurrent writes outside [a, e) must all commit",
        setup_kv([("b", "1"), ("m", "2")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "e", "expect": [["b", "1"]]},
            {"op": "range", "txn": "T2", "lo": "k", "hi": "z", "expect": [["m", "2"]]},
            {"op": "put", "txn": "T1", "key": "c", "value": "3"},
            {"op": "put", "txn": "T2", "key": "n", "value": "4"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 8. Exclusive hi boundary of range [a, e) does NOT conflict with put("e")
    tests.append(make_test(
        f"{cat}/range_exclusive_hi_no_conflict", cat,
        "Liveness: Range [a, e) excludes 'e'; write to 'e' does not create rw-edge",
        setup_kv([("b", "1"), ("e", "2")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "e", "expect": [["b", "1"]]},
            {"op": "range", "txn": "T2", "lo": "e", "hi": "z", "expect": [["e", "2"]]},
            {"op": "put", "txn": "T1", "key": "c", "value": "3"},
            {"op": "put", "txn": "T2", "key": "e", "value": "20"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 9. Sequential non-overlapping write-skew pattern MUST commit (not concurrent!)
    tests.append(make_test(
        f"{cat}/sequential_no_conflict", cat,
        "Liveness: Non-overlapping sequential transactions reading/writing x and y must commit",
        setup_kv([("x", "1"), ("y", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "1"},
            {"op": "put", "txn": "T1", "key": "y", "value": "0"},
            {"op": "commit", "txn": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "0"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 10. Aborted txn does NOT poison remaining txns into a false dangerous structure
    tests.append(make_test(
        f"{cat}/aborted_txn_does_not_poison", cat,
        "Liveness: Explicitly aborted T1 must not leave stale rw-edges poisoning T2 and T3",
        setup_kv([("x", "0"), ("y", "0"), ("z", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "1"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "0"},
            {"op": "put", "txn": "T3", "key": "y", "value": "1"},
            {"op": "abort", "txn": "T1"},
            {"op": "commit", "txn": "T3"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T2", "T3"]},
    ))

    # 11. Single range rw-edge MUST commit
    tests.append(make_test(
        f"{cat}/single_range_rw_edge_commits", cat,
        "Liveness: Single range rw-edge T1 -rw-> T2 (no second rw-edge) must commit both",
        setup_kv([("a", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "d", "expect": [["a", "1"]]},
            {"op": "put", "txn": "T2", "key": "b", "value": "2"},
            {"op": "commit", "txn": "T2"},
            {"op": "put", "txn": "T1", "key": "z", "value": "9"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T1", "T2"]},
    ))

    # 12. Multiple concurrent readers of same key with one concurrent writer
    tests.append(make_test(
        f"{cat}/fan_in_readers_single_writer", cat,
        "Liveness: Multiple read-only txns reading x while W writes x must all commit",
        setup_kv([("x", "0")]) + [
            {"op": "begin", "alias": "R1"},
            {"op": "begin", "alias": "R2"},
            {"op": "begin", "alias": "R3"},
            {"op": "begin", "alias": "W1"},
            {"op": "get", "txn": "R1", "key": "x", "expect": "0"},
            {"op": "get", "txn": "R2", "key": "x", "expect": "0"},
            {"op": "put", "txn": "W1", "key": "x", "value": "1"},
            {"op": "commit", "txn": "W1"},
            {"op": "get", "txn": "R3", "key": "x", "expect": "0"},
            {"op": "commit", "txn": "R1"},
            {"op": "commit", "txn": "R2"},
            {"op": "commit", "txn": "R3"},
        ],
        {"must_commit": ["T0", "W1", "R1", "R2", "R3"]},
    ))

    return tests


def build_hermitage_ssi() -> List[Dict[str, Any]]:
    cat = "hermitage_ssi"
    tests: List[Dict[str, Any]] = []

    # 1. G2-item: 2-txn Write Skew (T1 commits first)
    tests.append(make_test(
        f"{cat}/g2_item_write_skew_t1_first", cat,
        "Hermitage G2-item: 2-txn write skew (T1 commits first)",
        setup_kv([("x", "1"), ("y", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "1"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "1"},
            {"op": "put", "txn": "T1", "key": "y", "value": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "0"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 2. G2-item: 2-txn Write Skew (T2 commits first)
    tests.append(make_test(
        f"{cat}/g2_item_write_skew_t2_first", cat,
        "Hermitage G2-item: 2-txn write skew (T2 commits first)",
        setup_kv([("x", "1"), ("y", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "1"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "1"},
            {"op": "put", "txn": "T1", "key": "y", "value": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "0"},
            {"op": "commit", "txn": "T2"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 3. G2-item: Write skew on absent keys (get returns null, then insert)
    tests.append(make_test(
        f"{cat}/g2_item_write_skew_absent_keys", cat,
        "Hermitage G2-item: Write skew where get returns null (SIREAD must lock absent keys)",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": None},
            {"op": "get", "txn": "T2", "key": "y", "expect": None},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "put", "txn": "T2", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 4. G2-item: Write skew via delete
    tests.append(make_test(
        f"{cat}/g2_item_write_skew_delete", cat,
        "Hermitage G2-item: Write skew using delete instead of put",
        setup_kv([("x", "1"), ("y", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "1"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "1"},
            {"op": "delete", "txn": "T1", "key": "y"},
            {"op": "delete", "txn": "T2", "key": "x"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 5. G2-item: 3-txn Write Skew (order T1, T2, T3)
    tests.append(make_test(
        f"{cat}/g2_item_3txn_order_123", cat,
        "3-txn write skew cycle T1 -rw-> T2 -rw-> T3 -rw-> T1 (commit order T1, T2, T3)",
        setup_kv([("x", "0"), ("y", "0"), ("z", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "0"},
            {"op": "get", "txn": "T3", "key": "z", "expect": "0"},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "put", "txn": "T2", "key": "z", "value": "1"},
            {"op": "put", "txn": "T3", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
            {"op": "commit", "txn": "T3"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2", "T3"], "not_all_commit": ["T1", "T2", "T3"]},
    ))

    # 6. G2-item: 3-txn Write Skew (order T1, T3, T2)
    tests.append(make_test(
        f"{cat}/g2_item_3txn_order_132", cat,
        "3-txn write skew cycle (commit order T1, T3, T2)",
        setup_kv([("x", "0"), ("y", "0"), ("z", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "0"},
            {"op": "get", "txn": "T3", "key": "z", "expect": "0"},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "put", "txn": "T2", "key": "z", "value": "1"},
            {"op": "put", "txn": "T3", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T3"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2", "T3"], "not_all_commit": ["T1", "T2", "T3"]},
    ))

    # 7. G2-item: 3-txn Write Skew (order T3, T2, T1)
    tests.append(make_test(
        f"{cat}/g2_item_3txn_order_321", cat,
        "3-txn write skew cycle (commit order T3, T2, T1)",
        setup_kv([("x", "0"), ("y", "0"), ("z", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "0"},
            {"op": "get", "txn": "T3", "key": "z", "expect": "0"},
            {"op": "put", "txn": "T1", "key": "y", "value": "1"},
            {"op": "put", "txn": "T2", "key": "z", "value": "1"},
            {"op": "put", "txn": "T3", "key": "x", "value": "1"},
            {"op": "commit", "txn": "T3"},
            {"op": "commit", "txn": "T2"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2", "T3"], "not_all_commit": ["T1", "T2", "T3"]},
    ))

    # 8. G2: Phantom write skew via range insert (empty range)
    tests.append(make_test(
        f"{cat}/g2_phantom_insert_empty_range", cat,
        "Hermitage G2: Phantom write skew on empty range [a, z) via put",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "a", "hi": "z", "expect": []},
            {"op": "range", "txn": "T2", "lo": "a", "hi": "z", "expect": []},
            {"op": "put", "txn": "T1", "key": "b", "value": "v1"},
            {"op": "put", "txn": "T2", "key": "c", "value": "v2"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 9. G2: Phantom write skew via range insert (populated range)
    tests.append(make_test(
        f"{cat}/g2_phantom_insert_populated_range", cat,
        "Hermitage G2: Phantom write skew inserting new keys into populated range",
        setup_kv([("k2", "2")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "k0", "hi": "k9", "expect": [["k2", "2"]]},
            {"op": "range", "txn": "T2", "lo": "k0", "hi": "k9", "expect": [["k2", "2"]]},
            {"op": "put", "txn": "T1", "key": "k1", "value": "1"},
            {"op": "put", "txn": "T2", "key": "k3", "value": "3"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 10. G2: Phantom write skew via range delete
    tests.append(make_test(
        f"{cat}/g2_phantom_delete", cat,
        "Hermitage G2: Phantom write skew deleting distinct keys within scanned range",
        setup_kv([("doc1", "oncall"), ("doc2", "oncall")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "doc0", "hi": "doc9",
             "expect": [["doc1", "oncall"], ["doc2", "oncall"]]},
            {"op": "range", "txn": "T2", "lo": "doc0", "hi": "doc9",
             "expect": [["doc1", "oncall"], ["doc2", "oncall"]]},
            {"op": "delete", "txn": "T1", "key": "doc1"},
            {"op": "delete", "txn": "T2", "key": "doc2"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 11. G2: Phantom write skew on unbounded range (null, null)
    tests.append(make_test(
        f"{cat}/g2_phantom_unbounded_full", cat,
        "Hermitage G2: Phantom write skew with full-table range(null, null)",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": None, "hi": None, "expect": []},
            {"op": "range", "txn": "T2", "lo": None, "hi": None, "expect": []},
            {"op": "put", "txn": "T1", "key": "alpha", "value": "1"},
            {"op": "put", "txn": "T2", "key": "omega", "value": "2"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 12. G2: Phantom write skew on half-unbounded ranges (null, "m") and ("m", null)
    tests.append(make_test(
        f"{cat}/g2_phantom_half_unbounded", cat,
        "Hermitage G2: Cross-range phantom write skew with (null, 'm') and ('m', null)",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": None, "hi": "m", "expect": []},
            {"op": "range", "txn": "T2", "lo": "m", "hi": None, "expect": []},
            {"op": "put", "txn": "T1", "key": "z", "value": "1"},
            {"op": "put", "txn": "T2", "key": "a", "value": "2"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 13. G2: Phantom boundary inclusive lo
    tests.append(make_test(
        f"{cat}/g2_phantom_inclusive_lo", cat,
        "Hermitage G2: Range [b, e) includes 'b'; write to 'b' triggers phantom write skew",
        [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "range", "txn": "T1", "lo": "b", "hi": "e", "expect": []},
            {"op": "range", "txn": "T2", "lo": "b", "hi": "e", "expect": []},
            {"op": "put", "txn": "T1", "key": "b", "value": "1"},
            {"op": "put", "txn": "T2", "key": "d", "value": "2"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    # 14. Fekete Read-Only SI Anomaly (T3 commits before T1 -> tests post-commit SIREAD retention!)
    tests.append(make_test(
        f"{cat}/g2_readonly_si_anomaly_t3_first", cat,
        "Fekete Read-Only SI Anomaly: T3 (read-only) commits before T1; SIREAD(T3, y) must be retained",
        setup_kv([("x", "0"), ("y", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "get", "txn": "T1", "key": "y", "expect": "0"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "-11"},
            {"op": "commit", "txn": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "get", "txn": "T3", "key": "x", "expect": "-11"},
            {"op": "get", "txn": "T3", "key": "y", "expect": "0"},
            {"op": "commit", "txn": "T3"},
            {"op": "put", "txn": "T1", "key": "y", "value": "20"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T2", "T3"], "not_all_commit": ["T1", "T2", "T3"]},
    ))

    # 15. Fekete Read-Only SI Anomaly (T1 commits before T3 -> T3 must abort!)
    tests.append(make_test(
        f"{cat}/g2_readonly_si_anomaly_t1_first", cat,
        "Fekete Read-Only SI Anomaly: T1 commits before T3; T3 must detect cycle and abort",
        setup_kv([("x", "0"), ("y", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "0"},
            {"op": "get", "txn": "T1", "key": "y", "expect": "0"},
            {"op": "get", "txn": "T2", "key": "x", "expect": "0"},
            {"op": "put", "txn": "T2", "key": "x", "value": "-11"},
            {"op": "commit", "txn": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "get", "txn": "T3", "key": "x", "expect": "-11"},
            {"op": "get", "txn": "T3", "key": "y", "expect": "0"},
            {"op": "put", "txn": "T1", "key": "y", "value": "20"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T3"},
        ],
        {"must_commit": ["T0", "T2"], "at_least_one_commit": ["T1", "T3"], "not_all_commit": ["T1", "T2", "T3"]},
    ))

    # 16. Read-Only SI Anomaly via range scan
    tests.append(make_test(
        f"{cat}/g2_readonly_range_anomaly", cat,
        "Read-Only SI Anomaly where T3 uses range(lo, hi) and commits before T1",
        setup_kv([("a", "0"), ("m", "0")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "a", "expect": "0"},
            {"op": "put", "txn": "T2", "key": "a", "value": "1"},
            {"op": "commit", "txn": "T2"},
            {"op": "begin", "alias": "T3"},
            {"op": "range", "txn": "T3", "lo": "a", "hi": "z", "expect": [["a", "1"], ["m", "0"]]},
            {"op": "commit", "txn": "T3"},
            {"op": "put", "txn": "T1", "key": "n", "value": "9"},
            {"op": "commit", "txn": "T1"},
        ],
        {"must_commit": ["T0", "T2", "T3"], "not_all_commit": ["T1", "T2", "T3"]},
    ))

    # 17. Post-commit SIREAD retention with delayed write by T2
    tests.append(make_test(
        f"{cat}/g2_post_commit_siread_delayed_write", cat,
        "T1 reads x, writes y, commits; ONLY THEN does concurrent T2 read y and write x",
        setup_kv([("x", "1"), ("y", "1")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "x", "expect": "1"},
            {"op": "put", "txn": "T1", "key": "y", "value": "2"},
            {"op": "commit", "txn": "T1"},
            {"op": "get", "txn": "T2", "key": "y", "expect": "1"},
            {"op": "put", "txn": "T2", "key": "x", "value": "2"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0", "T1"], "not_all_commit": ["T1", "T2"]},
    ))

    # 18. Mixed point get + range scan write skew
    tests.append(make_test(
        f"{cat}/g2_mixed_point_and_range", cat,
        "Mixed write skew: T1 reads via get, T2 reads via range",
        setup_kv([("a", "1"), ("b", "2")]) + [
            {"op": "begin", "alias": "T1"},
            {"op": "begin", "alias": "T2"},
            {"op": "get", "txn": "T1", "key": "a", "expect": "1"},
            {"op": "range", "txn": "T2", "lo": "b", "hi": "e", "expect": [["b", "2"]]},
            {"op": "put", "txn": "T1", "key": "c", "value": "3"},
            {"op": "put", "txn": "T2", "key": "a", "value": "10"},
            {"op": "commit", "txn": "T1"},
            {"op": "commit", "txn": "T2"},
        ],
        {"must_commit": ["T0"], "at_least_one_commit": ["T1", "T2"], "not_all_commit": ["T1", "T2"]},
    ))

    return tests


def build_randomized_conflict_free() -> List[Dict[str, Any]]:
    cat = "randomized_conflict_free"
    tests: List[Dict[str, Any]] = []
    for idx in range(40):
        seed = 1000 + idx
        rng = random.Random(seed)
        num_txns = rng.randint(3, 6)
        # Partition keys strictly by txn (e.g. "p0_a", "p0_b" for T1, "p1_a", "p1_b" for T2, ...)
        # Plus optional read-only txns that only read from a dedicated read-only partition
        steps: List[Dict[str, Any]] = []
        init_pairs = []
        for t in range(1, num_txns + 1):
            for s in ("a", "b", "c"):
                if rng.random() < 0.6:
                    init_pairs.append((f"p{t}_{s}", f"init_{t}_{s}"))
        steps.extend(setup_kv(init_pairs, "T0"))

        aliases = [f"T{t}" for t in range(1, num_txns + 1)]
        # Give each txn a queue of ops strictly within its own partition p{t}_*
        queues: Dict[str, List[Dict[str, Any]]] = {}
        op_counter = 0
        for t, alias in enumerate(aliases, start=1):
            q: List[Dict[str, Any]] = [{"op": "begin", "alias": alias}]
            n_ops = rng.randint(3, 6)
            part_keys = [f"p{t}_a", f"p{t}_b", f"p{t}_c"]
            for _ in range(n_ops):
                op_counter += 1
                kind = rng.choice(["get", "put", "delete", "range"])
                if kind == "get":
                    q.append({"op": "get", "txn": alias, "key": rng.choice(part_keys)})
                elif kind == "put":
                    q.append({"op": "put", "txn": alias, "key": rng.choice(part_keys),
                              "value": f"v_{seed}_{op_counter}"})
                elif kind == "delete":
                    q.append({"op": "delete", "txn": alias, "key": rng.choice(part_keys)})
                else:
                    q.append({"op": "range", "txn": alias, "lo": f"p{t}_a", "hi": f"p{t}_z"})
            q.append({"op": "commit", "txn": alias})
            queues[alias] = q

        # Interleave randomly across all txns
        active = list(aliases)
        while active:
            chosen = rng.choice(active)
            steps.append(queues[chosen].pop(0))
            if not queues[chosen]:
                active.remove(chosen)

        tests.append(make_test(
            f"{cat}/seed_{seed}", cat,
            f"Provably conflict-free disjoint-partition schedule (seed={seed}, {num_txns} txns)",
            steps,
            {"must_commit": ["T0"] + aliases},
            seed=seed,
        ))
    return tests


def build_randomized_ssi_dsg() -> List[Dict[str, Any]]:
    cat = "randomized_ssi_dsg"
    tests: List[Dict[str, Any]] = []
    # High-contention small keyspace schedules designed to exercise write skew,
    # 3-txn cycles, phantoms, and read-only anomalies under interleaving.
    keys_pool = ["k0", "k1", "k2", "k3", "k4"]
    for idx in range(120):
        seed = 2000 + idx
        rng = random.Random(seed)
        n_keys = rng.choice([3, 4, 5])
        keys = keys_pool[:n_keys]
        num_txns = rng.randint(4, 6)
        steps: List[Dict[str, Any]] = []

        init_pairs = [(k, f"init_{seed}_{k}") for k in keys if rng.random() < 0.75]
        steps.extend(setup_kv(init_pairs, "T0"))

        aliases = [f"T{t}" for t in range(1, num_txns + 1)]
        queues: Dict[str, List[Dict[str, Any]]] = {}
        op_counter = 0

        # Ensure high-contention read-then-write on distinct keys (classic write-skew /
        # 3-txn cycle / phantom generator) mixed with occasional read-only / abort txns.
        for t_idx, alias in enumerate(aliases):
            q: List[Dict[str, Any]] = [{"op": "begin", "alias": alias}]
            role = rng.random()
            if role < 0.12:
                # Read-only txn (triggers Fekete read-only anomalies!)
                for _ in range(rng.randint(2, 3)):
                    if rng.random() < 0.5:
                        lo_i = rng.randint(0, n_keys - 1)
                        hi_i = rng.randint(lo_i + 1, n_keys)
                        lo = keys[lo_i] if rng.random() < 0.8 else None
                        hi = keys[hi_i] if hi_i < n_keys and rng.random() < 0.8 else None
                        q.append({"op": "range", "txn": alias, "lo": lo, "hi": hi})
                    else:
                        q.append({"op": "get", "txn": alias, "key": rng.choice(keys)})
                q.append({"op": "commit", "txn": alias})
            else:
                # Cyclic read-then-write pattern across small keyspace
                read_k = keys[t_idx % n_keys]
                write_k = keys[(t_idx + 1) % n_keys]
                if rng.random() < 0.45:
                    lo = keys[min(t_idx % n_keys, (t_idx + 1) % n_keys)]
                    hi_idx = max(t_idx % n_keys, (t_idx + 1) % n_keys) + 1
                    hi = keys[hi_idx] if hi_idx < n_keys else None
                    q.append({"op": "range", "txn": alias, "lo": lo, "hi": hi})
                else:
                    q.append({"op": "get", "txn": alias, "key": read_k})
                if rng.random() < 0.45:
                    q.append({"op": "get", "txn": alias, "key": keys[(t_idx + 2) % n_keys]})
                op_counter += 1
                if rng.random() < 0.2:
                    q.append({"op": "delete", "txn": alias, "key": write_k})
                else:
                    q.append({"op": "put", "txn": alias, "key": write_k,
                              "value": f"v_{seed}_{op_counter}"})
                if rng.random() < 0.05:
                    q.append({"op": "abort", "txn": alias})
                else:
                    q.append({"op": "commit", "txn": alias})
            queues[alias] = q

        # Start all (or almost all) txns before the first commit so they genuinely overlap
        for a in aliases:
            steps.append(queues[a].pop(0))

        # Interleave non-commit ops first, then interleave commits (with some late reads/writes)
        non_commit_phase = True
        active = list(aliases)
        while active:
            if non_commit_phase:
                candidates = [a for a in active if len(queues[a]) > 1]
                if not candidates:
                    non_commit_phase = False
                    continue
                chosen = rng.choice(candidates)
            else:
                chosen = rng.choice(active)
            steps.append(queues[chosen].pop(0))
            if not queues[chosen]:
                active.remove(chosen)

        tests.append(make_test(
            f"{cat}/seed_{seed}", cat,
            f"High-contention seeded multi-txn history (seed={seed}, {num_txns} txns, {n_keys} keys)",
            steps,
            {"must_commit": ["T0"], "min_commits": 2},
            seed=seed,
        ))
    return tests


def main() -> None:
    tests: List[Dict[str, Any]] = []
    tests.extend(build_protocol_and_mvcc())
    tests.extend(build_hermitage_si())
    tests.extend(build_liveness_nonblocking())
    tests.extend(build_hermitage_ssi())
    tests.extend(build_randomized_conflict_free())
    tests.extend(build_randomized_ssi_dsg())

    suite = {
        "schema_version": 1,
        "benchmark": "mvcc-ssi",
        "total_tests": len(tests),
        "categories": {
            cat: sum(1 for t in tests if t["category"] == cat)
            for cat in [
                "protocol_and_mvcc",
                "hermitage_si",
                "liveness_nonblocking",
                "hermitage_ssi",
                "randomized_conflict_free",
                "randomized_ssi_dsg",
            ]
        },
        "tests": tests,
    }

    out_path = Path(__file__).resolve().parent / "suite.json"
    out_path.write_text(json.dumps(suite, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(tests)} tests): {suite['categories']}")


if __name__ == "__main__":
    main()
