# `swe-refactor`

- **Version:** `v1`
- **Status:** `saturated` (15/15 (100%) on directed Extract And Move Method Java tasks.)
- **Type:** `spec_fidelity`
- **Official Scorer:** `overall_pass_rate`

## What It Measures

Perform directed Java Extract-And-Move-Method refactorings across Apache Commons repos, verified by JUnit behavioral preservation + RefactoringMiner AST checks. Scored by overall_pass_rate (0.0–1.0, higher is better).

## Directory Contents

Harness, task specification, scorer glue, and reference/gold artifacts for this benchmark.
Raw run outputs and evidence are archived on archive-disk (`/data/archive/research-evidence/`), not committed to git.
Scored run records live in Theorycraft (`http://devhost:4190/`).
