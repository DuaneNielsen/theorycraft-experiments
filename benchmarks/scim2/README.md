# `scim2`

- **Version:** `v1`
- **Status:** `saturated` (100.0% control pass rate across N=10 Hydrogen controls)
- **Type:** `oracle_conformance`
- **Official Scorer:** `oracle_pass_rate`

## What It Measures

Build an RFC 7643/7644 SCIM 2.0 identity provisioning HTTP server (Users, Groups, PATCH operations, filter expressions, bulk, ETags). Scored by oracle_pass_rate: fraction of 342 conformance tests passed (0.0–1.0, higher is better).

## Directory Contents

Harness, task specification, scorer glue, and reference/gold artifacts for this benchmark.
Raw run outputs and evidence are archived on archive-disk (`/data/archive/research-evidence/`), not committed to git.
Scored run records live in Theorycraft (`http://devhost:4190/`).
