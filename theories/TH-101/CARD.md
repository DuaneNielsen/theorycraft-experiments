# TH-101: Agent-Self-Compiled Typed TOML (Prose -> SPEC.toml -> Clean Build)

- **Theory ID:** `TH-101`
- **Status:** `accepted`
- **Relevant Benchmarks:** `frontier-spec-ab`, `scb-file_backup`, `bitemp-policy`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab` (`SIGNIFICANT_GAIN`, `n=6`, `+4.41 pp`, `1.06×` tok), `scb-file_backup` (`SIGNIFICANT_HARM`, `n=5`, `41.6%` vs `71.9%` med, `δ=-0.80`, `p=0.0032`, `1.62×` tok — broke cp1/cp2 backward compatibility across 5/5 runs), `bitemp-policy` (degraded prose, `n=4`, `-7.5 pp`, Welch `SIGNIFICANT_HARM`, `1.12×` tok)

## Hypothesis

_Not specified._

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `pre_gen_agents_md`
- **Catalog Slug:** `th101-self-compiled-toml`
- **Separate Fix Pass:** `False`

**Summary:** Stage 1 reads ONLY CONTROL Prose and compiles a structured SPEC.toml (types, invariants, error table, ambiguities); Stage 2 builds clean-slate from Prose + SPEC.toml.

### Pre-Generation Prompt

```text
[TH-101 STAGE 1 — COMPILE PROSE INTO TYPED SPEC.toml]
Read ONLY the provided prose specification. Before writing any code, compile it into a strict `SPEC.toml` containing:
1. Exact data structures, types, and return shapes.
2. Explicit state transitions, normalization rules, and edge-case invariants.
3. Exact error codes/conditions and a short `[ambiguities]` list of any underspecified points with your most consistent resolution.
```

### Build Suffix

```text
[TH-101 STAGE 2 — IMPLEMENT FROM PROSE + SELF-COMPILED SPEC.toml]
Implement the complete solution adhering strictly to every contract, invariant, and error rule in `SPEC.toml` and the original prose specification.
```

## Q1W1 on bitemp-policy, TH-101 from degraded prose (2026-12-07, Sonnet 5.5, N=4)

- `TH-101`-degraded .915 .925 .835 .835 (median 0.875, IQR [0.835, 0.918]) vs prose-degraded .925 .925 .980 .980 (median 0.9525): **-7.5 pp**, CI90 [-13.4, -1.6], Cliff -0.88, MW-U p 0.086 (N=4; 0.030 against the pooled N=7 prose-degraded), Welch `SIGNIFICANT_HARM`. Tokens 1.12x, wall 0.94x, cost 1.48x. Against TOML-degraded: -3.6 pp, `NOISE`.
- Mechanism in the failures: the self-compiled spec reads only the prose, so it adds no information. It committed to the prose-degraded wrong error-envelope reading (`{code, message}` objects) in 4/4 runs (plain prose 2/4), and in s3, s4 added 23 EXPLAIN-proof failures (`malformed base_fact node`); s1 added 2.
- **Cross-reference, Q2 (MGR):** on `scb-file_backup` (N=5) `TH-101` was `SIGNIFICANT_HARM`: 41.6% vs CONTROL 71.9% median, Cliff d -0.80, p 0.003, 1.62x tokens. The per-checkpoint self-written `SPEC.toml` over-normalised later schemas and broke backward compatibility (90% of new functionality passed, 50 of 68 regression tests failed). Same direction here, smaller magnitude.
- Runs: `run-000935..000938` (`bitemp-policy`, TH-101-DEGRADED).
- Analysis: `experiments/2026-12-07-q1w1-bitemp-transfer/q1w1_2x2_analysis.txt`.
