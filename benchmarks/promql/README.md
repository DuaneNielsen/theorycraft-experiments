# Track 7: Prometheus PromQL + TSDB Benchmark

Standalone Rust **Prometheus-compatible TSDB + PromQL HTTP Server** benchmark evaluated against the official CNCF [`prometheus/compliance`](https://github.com/prometheus/compliance) (`promql`) conformance suite.

## Pinned Versions

- **Compliance Suite:** `github.com/prometheus/compliance` @ `6ae8d35df52ce697425370259f2dedc7e6b27828` (`v0.0.0-20261029144141-6ae8d35df52c`)
- **Reference & Oracle Binary:** Official Prometheus `v3.13.5` (auto-downloaded and cached in gitignored `oracle-bin/prometheus`)
- **Query Scope:** **739** classic PromQL conformance cases verified live against official Prometheus `v3.13.5` (`--enable-feature=promql-experimental-functions`): 541 upstream CNCF `prometheus/compliance` classic PromQL cases (all text/OpenMetrics 1.0 scrape-supported queries; protobuf-only native histogram queries on `demo_api_request_duration_native_seconds` are excluded) plus 198 extended conformance cases in `harness/extended_queries.yml` covering nested subqueries, `@` modifiers, complex vector matching (`on`/`ignoring`/`group_left`/`group_right`/set ops/many-to-many errors), over-time/linear/smoothing/histogram edge cases, label/sort/clamp/trig/`atan2`/`sgn`/`deg`/`rad`, and IEEE 754 `NaN` + `bool` semantics.

## Architecture

1. **`spec.md`** — Self-contained behavioral specification for `/workspace/dist/promql-server` (CLI/env contract, Prometheus/OpenMetrics text scraping with `honor_timestamps: true`, `honor_labels: true`, staleness markers, 5m lookback delta, classic PromQL syntax & evaluation semantics, and Prometheus HTTP API v1 JSON format).
2. **`harness/`** — Thin Go test harness wrapping `github.com/prometheus/compliance/promql.RunTests` with:
   - `prometheusTarget` (official Prometheus configured for fast 15ms text/OpenMetrics replay)
   - `binaryTarget` (launches `--bin <path>` with `HOST`/`PORT`/`PROMQL_HOST`/`PROMQL_PORT`/`PROMQL_SCRAPE_URL`/`PROMQL_SCRAPE_INTERVAL_MS`/`PROMQL_SCRAPE_JOB`)
3. **`score.py`** — Scoring runner that ensures the Go harness (`bin/promql-compliance.test`) and pinned Prometheus `v3.13.5` reference binary (`oracle-bin/prometheus`) are present, executes the suite with zero Docker in ~10s, and emits structured JSON + GFM Markdown reports broken down by PromQL query category.
4. **`test_promql_bench.py`** — Crucible + Codex SmolVM benchmark runner (`PROMQL_CELL=promql-baseline`, `PROMQL_OUT=/tmp/promql-bench/promql-baseline`).

## Running the Scorer

Always invoke through `testq`:

```bash
# Oracle verification (official Prometheus v3.13.5 vs itself)
testq python3 projects/efficient-mcp/benchmarks/promql/score.py \
  --oracle --strict \
  --json-out projects/efficient-mcp/benchmarks/promql/results/oracle-prometheus.json \
  --md-out projects/efficient-mcp/benchmarks/promql/results/oracle-prometheus.md

# Score a candidate Rust binary
testq python3 projects/efficient-mcp/benchmarks/promql/score.py \
  --bin /tmp/promql-bench/promql-baseline/dist/promql-server \
  --json-out /tmp/promql-bench/promql-baseline/score.json \
  --md-out /tmp/promql-bench/promql-baseline/score.md
```

## Running the SmolVM Benchmark Cell

```bash
CRUCIBLE_MODEL=gpt-6-luna EXECUTOR=codex PROMQL_CELL=promql-baseline \
  testq pytest projects/efficient-mcp/benchmarks/promql/test_promql_bench.py \
  --no-crucible-checkpoints -rA
```
