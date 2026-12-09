# TH-125: Monotonic Compiled Spec + Executable Prior-Checkpoint Prose Fixtures + Cross-Family RepoAudit (`TH-124 v2`)

- **Theory ID:** `TH-125`
- **Status:** `inconclusive` (exact HL `REJECT` on both benchmarks; `SIGNIFICANT HARM` vs `TH-123`)
- **Owner:** `Q2`
- **Reference Citation:** Revises `TH-124` (Monotonic Compiled Spec + Cross-Family RepoAudit) based on Q2W22 forensic smoke diagnosis (`experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily/SMOKE_DIAGNOSIS.md`, `b23aad3`)
- **Relevant Benchmarks:** `scb-file_backup`, `scb-dag_execution`
- **Declared Scope:** Multi-checkpoint discrete conformance systems (`scb-file_backup`, `scb-dag_execution`) where evolving requirements risk breaking prior-checkpoint invariants.

## Hypothesis

In Q2W22 v1 smoke testing, `TH-124` (frozen `SPEC_cp{1..k}.toml` + Stage-2 Claude Sonnet 5.5 RepoAudit) lost **29/29** prior-checkpoint regression tests on `scb-file_backup` (`36/89` vs `62/89` CONTROL; `scb-dag_execution` `43/51` vs `44/51`). Forensic diagnosis (`SMOKE_DIAGNOSIS.md`, `b23aad3`) proved this was NOT a harness bug, but a **lossy prose→TOML compilation + missing executable legacy fixture** failure:
- CP1/CP2 prose examples included `destination: ignored://sink` (unused in CP1/CP2, with `--backup` omitted).
- The compiled TOMLs dropped those concrete prose examples, and CP3's compiled TOML encoded `destination` as `format = "backup://[relative_path]"` without stating when the new validation applies.
- CP3 Stage-1 build validated `destination` eagerly in `load_schedule()` before checking `args.backup`, rejecting every CP1/CP2 invocation; Stage-2 Sonnet 5.5 made `no_code_changes` because local tests had no legacy fixture.

`TH-125` directly repairs that mechanism failure:
1. **Stage 1 (Monotonic Compiled Spec + Executable Prior-Checkpoint Prose Fixtures, `gemini-4-hydrogen-medium`):**
   - At each checkpoint `k`, freeze all prior `SPEC_cp1.toml .. SPEC_cp{k-1}.toml` AND all prior executable fixture files `legacy_fixtures_cp1.py .. legacy_fixtures_cp{k-1}.py` as read-only (`chmod 0444`).
   - During the checkpoint-`k` compile step, compile BOTH `SPEC_cp{k}.toml` (explicitly stating backward-compatibility scope whenever a later checkpoint narrows an accepted field — e.g., when a new validation applies vs when a prior invocation omits a new flag) AND an executable CLI fixture file `legacy_fixtures_cp{k}.py` capturing every concrete prose example (exact YAML/CLI inputs + exit code + stdout/JSONL assertions) from checkpoint `k`'s specification.
   - After every checkpoint-`k` build, **mandatory replay**: run ALL frozen prior-checkpoint fixture suites (`legacy_fixtures_cp1..cp{k-1}.py`) plus `legacy_fixtures_cp{k}.py` against the CLI before finishing checkpoint `k`.
2. **Stage 2 (Cross-Family Stage-2 Auditor, `claude-sonnet-5-5`, reusing `TH-123` gate):**
   - Copy frozen `stage1/` (including `SPEC_cp*.toml` and `legacy_fixtures_cp*.py`) → `stage2/`.
   - Claude Sonnet 5.5 audits against prose + frozen `SPEC_cp*.toml` + frozen `legacy_fixtures_cp*.py`, replaying all prior-checkpoint executable fixtures as part of its verification and gate (`SPEC_cp*.toml` and `legacy_fixtures_cp*.py` excluded from `find_modified_code_files()`).
3. **Attribution (in `jeffreys_net_bits`):**
   - Compare `TH-125` against interleaved `CONTROL` (`scb-file_backup` `delta_min = 11.4 bits`; `scb-dag_execution` `delta_min = 4.6 bits`), plus reused `TH-116` (`BoN-2`) and `TH-123` (cross-family auditor without monotonic specs/fixtures).

## Empirical Results (`Q2W22R2`, `N = 6` per arm, `24/24` archived)

Full report: [`experiments/2026-12-09-q2w22r2-th125-executable-fixtures/RESULTS.md`](../experiments/2026-12-09-q2w22r2-th125-executable-fixtures/RESULTS.md)

- **`scb-file_backup` (`delta_min = 11.4 bits`):** `TH-125` med `-1.35 bits` (`56–64/89`, `0` catastrophic regressions vs `TH-124`'s `36/89`, `857k` tok).
  - vs `CONTROL` (`n=6v33`, med `+10.47`): exact HL `-5.04 [-13.09, +2.01]` (**`REJECT`**), `p=0.171`, `δ=-0.36`, `3.29×` tok.
  - vs `TH-123` (`n=6v12`, med `+10.47`): exact HL **`-10.55 [-15.25, -2.00]`** (**`SIGNIFICANT HARM`**), `p=0.067`, `δ=-0.56`, `1.49×` tok.
- **`scb-dag_execution` (`delta_min = 4.6 bits`):** `TH-125` med `-0.17 bits` (`43–48/51`, `1.005M` tok).
  - vs `CONTROL` (`n=6v23`, med `+3.07`): exact HL `-1.06 [-6.37, +2.02]` (**`REJECT`**), `p=0.546`, `δ=-0.17`, `2.16×` tok.
  - vs `TH-123` (`n=6v12`, med `+5.09`): exact HL **`-6.37 [-9.40, -2.13]`** (**`SIGNIFICANT HARM`**), `p=0.032`, `δ=-0.64`, `1.03×` tok.
- **Verdict:** Executable prior-checkpoint fixtures eliminated `TH-124`'s regression cliff, but per-checkpoint `SPEC.toml` compilation still degrades multi-checkpoint system performance relative to both `CONTROL` and plain cross-family RepoAudit (`TH-123`). Status updated `testing → inconclusive` (matching Theorycraft `rule-advice`); do not invest further in compiled specs for evolving systems.
