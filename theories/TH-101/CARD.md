# TH-101: Agent-Self-Compiled Typed TOML (Prose -> SPEC.toml -> Clean Build)

- **Theory ID:** `TH-101`
- **Status:** `accepted`
- **Relevant Benchmarks:** `frontier-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`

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
