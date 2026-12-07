# MVCC + Serializable Snapshot Isolation (SSI) KV Engine Benchmark

A self-contained, deterministic conformance benchmark for an in-memory **MVCC + Serializable Snapshot Isolation (SSI)** key-value engine speaking NDJSON over `stdin`/`stdout`.

## Files

- `spec.md` — Full behavioral specification for the 7-op NDJSON protocol (`begin`, `get`, `put`, `delete`, `range`, `commit`, `abort`), MVCC Snapshot Isolation, Cahill/PostgreSQL SSI (`SIREAD` point & range locks, `rw`-antidependency tracking, post-commit retention, dangerous-structure detection), and non-blocking liveness rules.
- `suite.json` — Frozen suite of **219 deterministic tests** across 6 categories:
  - `protocol_and_mvcc` (15): CRUD, RYOW, tombstones, half-open `[lo, hi)` ranges, UTF-8 byte order, error codes.
  - `hermitage_si` (14): Kleppmann Hermitage `G0`, `G1a`, `G1b`, `G1c`, `OTV`, `PMP`, `P4`, `G-single` (point & range).
  - `liveness_nonblocking` (12): Non-blocking snapshot reads, concurrent disjoint writes, read-only non-interference, single `rw`-edge commits, exclusive `hi` range boundaries, aborted-txn non-poisoning.
  - `hermitage_ssi` (18): `G2-item` (2-txn & 3-txn write skew), `G2` phantoms (`put`/`delete`/unbounded/inclusive-`lo`), Fekete read-only SI anomalies, post-commit `SIREAD` retention.
  - `randomized_conflict_free` (40): Provably conflict-free disjoint-partition seeded histories requiring `100%` commits.
  - `randomized_ssi_dsg` (120): High-contention seeded multi-transaction histories verified black-box by an Adya Direct Serialization Graph (`ww`/`wr`/`rw`) cycle checker.
- `generate_suite.py` — Deterministic generator that produces `suite.json`.
- `score.py` — Black-box parallel scorer with exact MVCC snapshot verification, First-Committer-Wins checking, Adya DSG cycle detection, and final-state observer verification.
- `oracle.py` — Reference Python MVCC + SSI implementation (scores `100.0%`).
- `naive_si_stub.py` — Plain MVCC Snapshot Isolation stub without SSI (passes SI/liveness, fails SSI/write-skew/phantom tests at `~42.9%`).

## Usage

Score a compiled Rust candidate binary (`dist/mvcc-ssi`):

```bash
python3 score.py --bin dist/mvcc-ssi --json-out results/candidate.json --md-out results/candidate.md
```

Score the reference SSI oracle (expected: `219/219 (100.0%)` in `<2s`):

```bash
python3 score.py --bin ./oracle.py --json-out results/oracle.json --md-out results/oracle.md
```

Score the plain Snapshot Isolation baseline (expected: `94/219 (42.9%)` — `100%` on SI/liveness, `0%` on `hermitage_ssi`):

```bash
python3 score.py --bin ./naive_si_stub.py --json-out results/naive_si.json --md-out results/naive_si.md
```

### CLI Options

| Flag | Default | Description |
| --- | --- | --- |
| `--bin <path>` | *(required)* | Path to executable SUT binary or script |
| `--suite <path>` | `suite.json` | Path to test suite JSON |
| `--json-out <path>` | *(none)* | Write structured JSON score report |
| `--md-out <path>` | *(none)* | Write Markdown score report with failure diagnostics |
| `--workers <int>` | `min(8, cpu_count)` | Parallel worker threads |
| `--timeout <float>` | `5.0` | Per-test timeout in seconds |

### Output & Exit Code

`score.py` prints a single machine-parseable summary line:

```text
MVCC_SCORE passed=219/219 (100.0%) runtime=1.50s protocol_and_mvcc=15/15 hermitage_si=14/14 liveness_nonblocking=12/12 hermitage_ssi=18/18 randomized_conflict_free=40/40 randomized_ssi_dsg=120/120
```

Exit code is `0` iff `passed == total` (`100%`), `1` on any test failure, and `2` on usage/binary errors.
