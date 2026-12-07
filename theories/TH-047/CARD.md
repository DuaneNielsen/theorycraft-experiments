# TH-047: Executable-Proof Milestone Gate

- **Theory ID:** `TH-047`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Executable-Proof Milestone Gate (build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th047-exec-gate`
- **Separate Fix Pass:** `False`

**Summary:** Mandates writing and passing a runnable black-box verification script (>= 10 live assertions) before finishing.

### Build Suffix

```text
[EXECUTABLE-PROOF GATE REQUIREMENT]
Before you consider the task complete, you MUST write and execute a standalone black-box verification script (`/tmp/emcp_th047_verify.py`) that exercises the real public API, CLI, or runtime behavior end-to-end with at least 10 concrete assertions derived directly from the specification (covering core operations, edge cases, and error paths).
1. Run `/tmp/emcp_th047_verify.py` and verify it exits with code 0 and all assertions pass.
2. If any assertion fails, fix the implementation and re-run until exit code is 0.
3. Remove `/tmp/emcp_th047_verify.py` after it passes so no temporary files remain in the workspace.
```
