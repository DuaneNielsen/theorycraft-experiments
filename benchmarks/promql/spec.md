# Prometheus-Compatible TSDB & PromQL HTTP Server — Behavioral Specification

## 1. Overview

Build a standalone **Prometheus-compatible Time-Series Database (TSDB) and PromQL HTTP Query Server** in Rust. The server scrapes a Prometheus/OpenMetrics text-format `/metrics` endpoint into an in-memory TSDB and evaluates classic PromQL instant and range queries over the Prometheus HTTP API v1.

The server must be delivered as a single self-contained release binary at `/workspace/dist/promql-server` with no external runtime dependencies.

### Implementation Constraints

- **No PromQL/Prometheus engine crates:** You MUST implement the text exposition parser, TSDB storage, PromQL lexer/parser/AST, and PromQL evaluator yourself in Rust. Importing full PromQL parser/evaluator crates (such as `promql-parser` or third-party Prometheus engine wrappers) is **forbidden**.
- **Standard Rust crates are permitted:** General-purpose crates such as `tokio`, `axum` (or `hyper`), `reqwest`, `serde`, `serde_json`, `regex`, `chrono`, and `clap` are allowed.

---

## 2. Runtime, CLI & Environment Contract

- **Executable path:** `/workspace/dist/promql-server` (release build).
- **Zero-argument startup:** Running `/workspace/dist/promql-server` with no CLI arguments starts an HTTP/1.1 server listening on `127.0.0.1:9090` by default.
- **Bind address configuration** (CLI flag takes precedence over environment variables):
  - `--listen-address <host:port>` (e.g. `--listen-address 127.0.0.1:19090`)
  - `PROMQL_HOST` / `HOST`: bind interface (default `127.0.0.1`)
  - `PROMQL_PORT` / `PORT`: bind TCP port (default `9090`)
- **Scrape target configuration** (optional; if unset, the server starts with an empty TSDB and serves queries):
  - `--scrape-url <url>` / `PROMQL_SCRAPE_URL`: full HTTP URL of a Prometheus/OpenMetrics `/metrics` endpoint to scrape periodically (e.g. `http://127.0.0.1:43210/metrics`).
  - `--scrape-interval-ms <ms>` / `PROMQL_SCRAPE_INTERVAL_MS`: scrape polling interval in milliseconds (default `15`). Fast intervals such as `15` ms MUST be supported without artificial clamping so a replayer can feed hundreds of timestamped snapshots in a few seconds.
  - `--scrape-job <name>` / `PROMQL_SCRAPE_JOB`: default `job` label value attached to scraped series when the exposed metric does not already define a `job` label (default `demo`).

---

## 3. HTTP Endpoints & Wire Format

All query endpoints MUST accept **both `GET` (URL query parameters) and `POST` (`application/x-www-form-urlencoded` body, with optional URL query parameters)**, as used by the official `prometheus/client_golang` API client.

### 3.1 Readiness — `GET /-/ready`

- Returns `200 OK` with `Content-Type: text/plain; charset=utf-8` and body `Prometheus Server is Ready.\n` once the HTTP listener is serving.

### 3.2 Instant Query — `GET` / `POST /api/v1/query`

Parameters:
- `query` (required): PromQL expression string.
- `time` (optional): evaluation timestamp as a Unix timestamp in seconds (integer or floating-point, e.g. `1700000000.123`) or RFC 3339 timestamp (e.g. `2026-10-29T12:00:00Z`). Defaults to current server UTC time.
- `timeout` (optional): evaluation timeout duration (accepted and ignored or enforced).

Success response (`200 OK`, `Content-Type: application/json`):
```json
{
  "status": "success",
  "data": {
    "resultType": "vector" | "matrix" | "scalar" | "string",
    "result": ...
  }
}
```
- `vector`: array of `{"metric": {<label>: <value>, ...}, "value": [<unix_seconds_float>, "<value_string>"]}`.
- `matrix`: array of `{"metric": {<label>: <value>, ...}, "values": [[<unix_seconds_float>, "<value_string>"], ...]}`.
- `scalar`: `[<unix_seconds_float>, "<value_string>"]`.
- `string`: `[<unix_seconds_float>, "<string>"]`.

### 3.3 Range Query — `GET` / `POST /api/v1/query_range`

Parameters:
- `query` (required): PromQL expression string.
- `start` (required): start timestamp (Unix seconds float/int or RFC 3339).
- `end` (required): end timestamp (Unix seconds float/int or RFC 3339).
- `step` (required): step duration as a Prometheus duration string (e.g. `10s`, `1m`) or float seconds (e.g. `10`, `10.5`). Must be `> 0`.

Evaluates `query` at timestamps `t = start, start + step, ..., <= end` (inclusive of `end` when aligned).
Always returns `resultType: "matrix"`:
- Scalar results are converted to a single matrix series with empty label set `{}` and one `[t, "<val>"]` entry per step.
- Vector results are merged by exact label set across steps; series with no samples across `[start, end]` are omitted from `result`.

### 3.4 Value Formatting & Error Responses

- Float values in JSON are formatted as strings: normal finite floats (with full precision), `"+Inf"`, `"-Inf"`, and `"NaN"`.
- Parse errors, invalid parameters, or invalid selectors (such as `{__name__=~".*"}`) MUST return HTTP `400 Bad Request` with:
  ```json
  {"status": "error", "errorType": "bad_data", "error": "<message>"}
  ```
- Runtime evaluation errors (such as invalid regex in `label_replace`, invalid destination label name, duplicate output label sets, or forbidden many-to-many binary matching) MUST return HTTP `422 Unprocessable Entity` (or `400`) with:
  ```json
  {"status": "error", "errorType": "execution", "error": "<message>"}
  ```

---

## 4. Metric Scraping & In-Memory TSDB

### 4.1 Exposition Parsing (OpenMetrics 1.0 & Prometheus Text 0.0.4)

When `PROMQL_SCRAPE_URL` / `--scrape-url` is configured, the scraper polls `GET <url>` sequentially every `scrape_interval_ms` milliseconds (waiting for each scrape to finish before starting the next; do not send `Accept: application/vnd.google.protobuf`).

The parser MUST support both **OpenMetrics 1.0 text** (`application/openmetrics-text; version=1.0.0`) and **Prometheus text 0.0.4** (`text/plain; version=0.0.4`):
- Ignore comment lines (`# HELP ...`, `# TYPE ...`, `# UNIT ...`, `# EOF`) and blank lines.
- Parse sample lines of the form:
  `<metric_name>[{<label_name>="<escaped_value>", ...}] <value> [<timestamp>]`
  - Handle escaped characters in label values (`\"`, `\\`, `\n`).
  - Handle optional trailing commas inside `{...}` and optional whitespace.
  - Parse `<value>` including integers, floats, scientific notation, `NaN`, `Inf`, `+Inf`, `-Inf`.
- **Timestamp handling (`honor_timestamps: true`):**
  - If an explicit timestamp is present on a sample line, store the sample at that exact timestamp:
    - In **OpenMetrics 1.0** (`Content-Type` contains `openmetrics-text` or timestamp contains a decimal point or is `< 1e12`), timestamps are in **seconds** (floating-point or integer) — convert to integer milliseconds (`round(ts * 1000)`).
    - In **Prometheus text 0.0.4** (`text/plain` and integer timestamp `>= 1e12`), timestamps are in **integer milliseconds**.
  - If no explicit timestamp is present, use the scrape start wall-clock timestamp in milliseconds.
- **Label handling (`honor_labels: true`):**
  - Preserve all labels emitted on the metric line (e.g. `instance="demo.promlabs.com:10000"`, `type="free"`, `le="0.05"`), plus `__name__="<metric_name>"`.
  - If the scraped sample does NOT already contain a `job` label, attach `job="<scrape_job>"` (default `"demo"`).
  - Never overwrite a label that is already present on the exposed sample.
- **Out-of-order / duplicate timestamps:**
  - Samples within a series are stored ordered by timestamp in milliseconds. Duplicate timestamps for the same series overwrite or keep the latest ingested value cleanly without corrupting ordering.

### 4.2 Staleness Markers & Lookback Delta

- **Staleness tracking:** Maintain the set of series present in the previous scrape. When a series that was present in scrape $N-1$ is absent in scrape $N$, append a **staleness marker** (distinct from an ordinary `NaN` sample, matching Prometheus's `StaleNaN` bit pattern `0x7ff0000000000002`) at the timestamp of scrape $N$ (for timestamped replay, use the scrape's maximum sample timestamp or scrape timestamp if empty; wait: if scrape $N$ is completely empty `# EOF\n`, do NOT retroactively invalidate samples at earlier explicit timestamps — only mark stale at the current scrape timestamp).
- **Lookback delta:** Default lookback delta is **5 minutes (`300_000` ms)**.
  - For an instant vector selector evaluated at timestamp `t`, select the latest sample in `(t - 5m, t]` (exclusive of `t - 5m` or inclusive of `t - 5m` per Prometheus `[t - 5m, t]` — Prometheus uses `(t - lookbackDelta, t]` where `t - sample.t <= lookbackDelta`, i.e. inclusive of `t - 5m`!).
  - If the latest sample in `[t - 5m, t]` is a **staleness marker**, the series is considered stale and produces **no sample** at `t`.
  - Ordinary `NaN` values (e.g. from expressions like `demo_num_cpus * NaN`) are NOT staleness markers and ARE returned as `"NaN"`.

---

## 5. PromQL Syntax & Evaluation Semantics

### 5.1 Literals & Durations

- **Scalar literals:** decimal integers (`42`), floats (`1.234`, `.123`), scientific notation (`1.23e-3`), hexadecimal integers (`0x3d`), and case-insensitive `Inf`, `+Inf`, `-Inf`, `NaN`.
- **String literals:** double-quoted `"..."` (with escape sequences `\n`, `\t`, `\"`, `\\`, `\xHH`, where `\xHH` emits raw byte `0xHH`, not Unicode `U+00HH`, so `"\xff"` is invalid UTF-8), single-quoted `'...'`, and raw backtick `` `...` ``.
- **Durations:** compound durations combining `ms`, `s`, `m`, `h`, `d`, `w`, `y` (e.g. `500ms`, `15s`, `1m30s`, `1h`).

### 5.2 Vector Selectors, Offsets, `@` Modifier, and Subqueries

- **Instant vector selectors:** `metric_name`, `metric_name{l1="v1", l2!="v2", l3=~"re", l4!~"re"}`, `{__name__="metric_name", ...}`.
  - Regex matchers `=~` and `!~` are **full-string anchored** (`^(?:re)$`).
  - A selector MUST have at least one matcher that does not match the empty string (e.g. `{__name__=~".*"}` MUST fail with `400 bad_data`).
  - Output sample timestamp is the evaluation timestamp `t` (except inside `timestamp(...)`, which returns the underlying raw sample's timestamp in seconds when applied directly to a vector selector, or the evaluation timestamp when applied to a derived expression like `demo_memory_usage_bytes * 1` or `-demo_memory_usage_bytes` or `timestamp(...)`).
- **Matrix (range) selectors:** `<instant_selector>[<duration>]` selects all non-stale samples in `(t - duration, t]` (strictly greater than `t - duration`, less than or equal to `t`; staleness markers are skipped).
- **`offset` modifier:** `<selector> offset <duration>` shifts the evaluation timestamp backwards by `<duration>`; negative offsets (`offset -<duration>`) shift forward by `<duration>`. Output sample timestamp remains the outer evaluation timestamp `t`.
- **`@` modifier:** `<selector> @ <unix_timestamp>`, `@ start()`, `@ end()` pins the selector evaluation timestamp while keeping the outer evaluation timestamp `t` (except inside `timestamp(...)`, which returns the underlying raw sample timestamp). Applies to instant vector selectors, matrix (range) selectors, and subqueries; applying `@` to any other expression (e.g. `vector(1) @ 1700000000`) MUST fail with `400 bad_data`. Can be combined with `offset` in either order (`<sel> @ end() offset 5m` and `<sel> offset 5m @ end()` are equivalent: the offset shifts relative to the `@` timestamp).
- **Subqueries:** `<expr>[<range>:<resolution>]` (with optional `offset` / `@`). Evaluates the instant-vector expression `<expr>` over `(t - range, t]` at step timestamps aligned to multiples of `<resolution>`. When `<resolution>` is omitted (`<expr>[<range>:]`), it defaults to `1m` (`60s`). `<resolution>` MUST be `> 0` (e.g. `[5m:0s]` MUST fail with `400 bad_data`), and applying subquery syntax directly to a matrix expression MUST fail with `400 bad_data`. Nested subqueries (wrapping an over-time aggregation of an inner subquery inside an outer subquery, each with its own range, resolution, and `offset`/`@`) MUST be supported.

### 5.3 Operators & Precedence

Operator precedence from highest to lowest:
1. `^` (right-associative; binds tighter than unary `-`, so `-1 ^ 2 == -(1 ^ 2) == -1`)
2. `*`, `/`, `%`, `atan2` (left-associative), and unary `+`, `-`
3. `+`, `-` (left-associative)
4. `==`, `!=`, `<=`, `<`, `>=`, `>` (left-associative, with optional `bool` modifier)
5. `and`, `unless` (left-associative)
6. `or` (left-associative)

Binary operator rules:
- **Scalar–Scalar:** arithmetic (including `atan2`) yields scalar (`0/0` -> `NaN`, `1/0` -> `+Inf`, `-1/0` -> `-Inf`, `1%0` -> `NaN`); comparison requires the `bool` modifier (scalar–scalar comparison without `bool` such as `1 == 1` MUST fail with `400 bad_data`) and yields `1` or `0`.
- **Vector–Scalar / Scalar–Vector:** applied element-wise (including `atan2`); arithmetic drops `__name__`; comparison without `bool` filters elements and preserves original vector value and `__name__`; comparison with `bool` sets value to `1` or `0` and drops `__name__`. Output timestamp is the evaluation timestamp `t`.
- **Vector–Vector:**
  - Default matching is 1-to-1 on all labels except `__name__`.
  - `on(l1, ...)` restricts matching to the listed labels (`on()` matches with an empty label set); `ignoring(l1, ...)` excludes the listed labels.
  - `group_left(l1, ...)` / `group_right(l1, ...)` enable many-to-one / one-to-many matching, optionally copying additional labels from the "one" side into the result. If copying labels from the "one" side overwrites a distinguishing label on the "many" side and produces duplicate output label sets, an execution error MUST be returned.
  - Arithmetic (including `atan2`) and `bool` comparison operators ALWAYS drop `__name__` from the result (even if `__name__` appears in `on(...)`).
  - Filtering comparisons (without `bool`) preserve the left-hand side's value and labels (including `__name__`).
  - Set operators (`and`, `or`, `unless`) support `on(...)` and `ignoring(...)` (many-to-many matching is permitted), preserve labels/values from the matching side(s), and MUST reject `group_left` / `group_right` with `400 bad_data`.
  - Unqualified many-to-one / one-to-many or any many-to-many match on arithmetic or comparison operators MUST return an execution error.
- **NaN comparison & propagation semantics (IEEE 754):**
  - `NaN == NaN` is false (`0` with `bool`, filtered out without `bool`); `NaN != NaN` is true (`1` with `bool`, kept without `bool`); `<`, `<=`, `>`, `>=` involving `NaN` are always false.
  - In aggregations: `sum` and `avg` propagate `NaN` if any element in the group is `NaN`; `count` counts `NaN` elements; `min` and `max` ignore `NaN` when finite values exist in the group (returning `NaN` only if all elements in the group are `NaN`); `topk`/`bottomk` sort `NaN` values lowest in `topk` and highest in `bottomk` (matching Prometheus Go engine semantics).

### 5.4 Aggregation Operators

Syntax: `<op> [by (<labels>) | without (<labels>)] ([<param>,] <vector_expr>)` (the `by`/`without` clause may appear either before or after the parameter list).
All aggregations drop `__name__` and produce empty output when the input vector is empty.

Required operators:
- `sum`, `avg`, `min`, `max`, `count`, `stddev` (population standard deviation), `stdvar` (population variance), `group` (value `1` per group).
- `topk(k, expr)`, `bottomk(k, expr)`: return up to `k` highest/lowest elements per group, preserving all original labels (including `__name__`).
- `quantile(phi, expr)`: linear interpolation quantile per group (`phi < 0` -> `-Inf`, `phi > 1` -> `+Inf`, `phi = NaN` -> `NaN`).
- `count_values("label", expr)`: counts occurrences of each distinct sample value, outputting one series per `(group, value)` with the value formatted as a string in `"label"`.

### 5.5 Functions

- **Over-time aggregations** (take a range vector; return instant vector with `__name__` dropped **except `last_over_time`, which preserves `__name__`** matching Prometheus v3.13.5; empty range produces no output except `absent_over_time`):
  - `sum_over_time`, `avg_over_time`, `min_over_time`, `max_over_time`, `count_over_time`, `stddev_over_time`, `stdvar_over_time`, `last_over_time` (preserves all labels including `__name__`), `present_over_time` (returns `1` for every series with at least one non-stale sample in `(t - d, t]`), `quantile_over_time(phi, v[d])` (`phi < 0` -> `-Inf`, `phi > 1` -> `+Inf`, `phi = NaN` -> `NaN`), `absent_over_time(v[d])` (returns empty if any series has a sample in `(t - d, t]`, otherwise returns a 1-element vector with value `1` and labels from exact `=` matchers in the selector excluding `__name__`).
- **Rate, counter, linear & smoothing range functions** (drop `__name__`):
  - `rate(v[d])`, `increase(v[d])`: counter-reset-aware extrapolated rate/increase matching Prometheus's boundary extrapolation algorithm (requires at least 2 samples in the range; detects counter resets whenever `s[i] < s[i-1]`, extrapolates to range boundaries without extrapolating below zero for counters).
  - `delta(v[d])`: gauge extrapolated difference (no counter-reset handling, same boundary extrapolation as `increase` without zero-clamping).
  - `irate(v[d])`, `idelta(v[d])`: instant rate/delta using only the last two samples in the range (with counter-reset check for `irate`).
  - `changes(v[d])`: number of times the sample value changed within the range (requires `>= 1` sample).
  - `resets(v[d])`: number of counter decreases within the range (requires `>= 1` sample).
  - `deriv(v[d])`: per-second linear regression slope over the range (requires `>= 2` samples).
  - `predict_linear(v[d], t_sec)`: linear regression value predicted `t_sec` seconds after the evaluation timestamp (`t_sec` may be positive, zero, or negative; requires `>= 2` samples).
  - `double_exponential_smoothing(v[d], sf, tf)`: Holt-Winters double exponential smoothing over range vector `v[d]` with smoothing factor `0 < sf < 1` and trend factor `0 < tf < 1` (requires `>= 2` samples; `sf` or `tf` outside `(0, 1)` MUST return an execution error). Recurrence: $s_0 = x_0$, $b_0 = x_1 - x_0$, and for $i \ge 1$: $s_i = \text{sf}\cdot x_i + (1-\text{sf})(s_{i-1} + b_{i-1})$, $b_i = \text{tf}(s_i - s_{i-1}) + (1-\text{tf})b_{i-1}$; returns $s_{n-1}$.
- **Histogram:**
  - `histogram_quantile(phi, v)`: computes classic histogram quantile over series grouped by all labels except `le` (dropping `__name__` and `le`). Handles `phi < 0` (`-Inf`), `phi > 1` (`+Inf`), `phi = NaN` (`NaN`), `< 2` buckets (`NaN`), missing `+Inf` bucket (`NaN`), zero total count (`NaN`), `NaN` bucket values (`NaN`), non-monotonic buckets (forced monotonic), and ignores series without a valid numeric `le` label (returning empty or `NaN` per Prometheus behavior when no valid buckets exist).
- **Math, trigonometric, hyperbolic & clamp functions** (element-wise, drop `__name__`):
  - `abs`, `ceil`, `floor`, `round(v[, to_nearest])` (rounds to nearest multiple of `to_nearest`, default `1`, ties toward `+Inf`), `exp`, `sqrt`, `ln`, `log2`, `log10`, `sgn` (`1` for `> 0`, `-1` for `< 0`, `0` for `0`, `NaN` for `NaN`).
  - `clamp(v, min, max)` (if `min > max` returns empty vector; if `min` or `max` is `NaN` returns `NaN`), `clamp_min(v, min)` (returns `NaN` if input or `min` is `NaN`), `clamp_max(v, max)` (returns `NaN` if input or `max` is `NaN`).
  - `pi()` (scalar `π`), `deg(v)`, `rad(v)`, `sin(v)`, `cos(v)`, `tan(v)`, `asin(v)`, `acos(v)`, `atan(v)`, `sinh(v)`, `cosh(v)`, `tanh(v)`, `asinh(v)`, `acosh(v)`, `atanh(v)` (out-of-domain inputs return `NaN`).
- **Sorting** (preserve all labels including `__name__`):
  - `sort(v)`, `sort_desc(v)`: sort vector elements by sample value ascending / descending.
  - `sort_by_label(v[, label1, ...])`, `sort_by_label_desc(v[, label1, ...])`: sort vector elements by the listed label values (natural/lexicographical order); zero label arguments is valid and sorts by all labels.
- **Label manipulation** (preserve `__name__` unless modified):
  - `label_replace(v, dst_label, replacement, src_label, regex)`: full-string anchored regex match on `src_label` (empty string if missing); if matched, expands `$1`/`${1}` capture groups into `dst_label`; setting `dst_label` to `""` removes the label; if not matched, leaves series unchanged. Rejects invalid regex, invalid UTF-8 destination label names (valid non-empty UTF-8 label names such as `"~valid"` MUST be accepted per Prometheus 3.x), or duplicate output label sets with an error.
  - `label_join(v, dst_label, separator, src_label_1, ...)`: joins values of source labels (empty string if missing) with `separator` into `dst_label` (empty result drops label). Same destination label validation as `label_replace`.
- **Time & date functions** (all UTC; optional vector argument defaults to `vector(time())`; drop `__name__`):
  - `time()` -> scalar Unix timestamp in seconds of the evaluation point.
  - `timestamp(v)` -> timestamp in seconds of each sample in `v`.
  - `day_of_month([v])`, `day_of_week([v])` (0 = Sunday .. 6 = Saturday), `days_in_month([v])`, `hour([v])`, `minute([v])`, `month([v])`, `year([v])`.
- **Type & existence:**
  - `scalar(v)` -> returns the single sample value if `len(v) == 1`, otherwise `NaN`.
  - `vector(s)` -> returns a 1-element instant vector with empty label set `{}` and value `s`.
  - `absent(v)` -> returns empty vector if `v` is non-empty; otherwise returns a 1-element vector with value `1` and labels from exact `=` matchers in the argument selector (excluding `__name__`).
