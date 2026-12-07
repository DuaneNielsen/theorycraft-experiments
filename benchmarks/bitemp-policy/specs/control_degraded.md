# Bitemp Policy - Product Specification (Prose Overview)

## Entry Contract

`bitemp-policy` is a self-contained, single-binary Rust CLI that implements a **bitemporal stratified policy-rule engine** with **sub-interval conflict resolution**, **transaction-time diffing**, and **minimal derivation/conflict witness proofs**.

- **Binary path:** `dist/bitemp-policy` (standalone executable, no runtime network or external database dependencies).
- **Transport:** Line-delimited JSON (**NDJSON**) over `stdin` and `stdout`.
  - Each non-empty line on `stdin` is one JSON object representing a command.
  - For each command line, the binary writes **exactly one** JSON object followed by `\n` to `stdout` and flushes immediately.
  - Blank / whitespace-only lines on `stdin` are ignored (produce no output).
  - On `stdin` EOF, the process exits with status code `0`.
  - Diagnostics (if any) must go to `stderr`, never `stdout`.

### 1.1 Crate & Dependency Policy

- **Allowed:** Rust `std` plus lightweight JSON/serialization utilities (`serde`, `serde_json`).
- **Forbidden:** External Datalog, logic-programming, policy-engine, or embedded-database crates (e.g., `ascent`, `crepe`, `datafrog`, `differential-dataflow`, `cedar-policy`, `regorus`, `casbin`, `oso`, `rusqlite`, `duckdb`, `sled`), as well as shelling out to external engines/interpreters (e.g., `souffle`, `z3`, `python3`, `sqlite3`). All bitemporal storage, stratification, fixpoint evaluation, conflict resolution, diffing, and minimal proof generation MUST be implemented directly in Rust.


## Overview

Bitemp Policy is a small access-control engine. Facts and rules hold over valid time and are recorded in transaction time, so any past view of the system can be re-asked and an answer can be justified with a proof.

## Core Features

### 1. Time and transactions

- Valid times are 64-bit integers. Intervals are half-open `[valid_from, valid_to)`, and `valid_to` may be null for open-ended.
- The system starts at transaction 0. Every successful write (assert, retract, add rule, revoke rule) advances the counter by one and returns it as `tx`.
- A failed command changes nothing. Queries, explanations and diffs never advance the counter.
- Every record remembers when it was valid and when the system knew about it, which lets `tx_t` look at the past. An interval whose end is not after its start, and negative transaction times, are reported as `INVALID_INTERVAL`; wrongly typed endpoints are `INVALID_REQUEST`. Asking about a transaction time beyond the latest write is allowed.

### 2. Facts

- A fact is a predicate name (lowercase letter first, then lowercase letters, digits or underscores) with a list of constant string arguments.
- `ASSERT_FACT` and `RETRACT_FACT` take `pred`, `args`, `valid_from`, `valid_to` and answer `{ok:true, tx:N}`.
- Asserting makes the fact hold over the window from that transaction onward without altering what earlier transactions show; retracting removes it likewise. Retracting part of an interval leaves the rest in place.

### 3. Rules

- `ADD_RULE` takes a non-empty `id`, `kind`, `valid_from`, `valid_to`, `head` and `body`. A `derive` rule has a head predicate with arguments; a `policy` rule has `effect` (`ALLOW` or `DENY`), integer `priority` and a head of subject, action, resource.
- Terms are variables (`?` then letters, digits or underscores) or constants (anything not starting with `?`). Body literals have `pred`, `args` and an optional `neg` flag that defaults to false.
- Rule ids are unique; reuse gives `DUPLICATE_RULE_ID`. Unsafe rules give `UNSAFE_RULE`.
- Derive rules may recurse, but recursion through negation is rejected with `UNSTRATIFIABLE_RULE`. Only rules still in force count when this is checked.
- `REVOKE_RULE` with only an `id` withdraws the rule entirely; with a window it withdraws just that part of the rule's validity. Unknown ids give `UNKNOWN_RULE_ID`, and malformed revokes are `INVALID_REQUEST`.

### 4. Evaluation

- The window being asked about is cut wherever the facts or rules in force change, and each piece is evaluated on its own.
- Derive rules run to a fixpoint, lower layers first, so negation sees finished results. A rule body is satisfied when its positive literals are present and its negative literals are absent.
- A policy rule fires for a subject, action and resource when its head matches and its body is satisfied.

### 5. Decisions

- No firing rule gives `DEFAULT_DENY` with empty `winning_rules`.
- Higher `priority` wins; among equal priority the more specific rule wins. If the leading rules still tie, a `DENY` among them wins. `winning_rules` lists the tied rule ids of the winning effect, sorted.
- Window answers merge adjacent pieces that agree into maximal segments.

### 6. Queries

- `QUERY_AT` takes `subject`, `action`, `resource`, `tx_t` and either `valid_t` (answers `{ok, decision, winning_rules}`) or a `valid_from`/`valid_to` window (answers `{ok, segments:[{valid_from, valid_to, decision, winning_rules}]}`). Giving both or neither is `INVALID_REQUEST`.
- `DIFF` compares two transactions `tx1` and `tx2`, in point mode (`{ok, changed, before, after}`) or window mode (`{ok, changes:[{valid_from, valid_to, before, after}]}`). Only spans that differ are reported, and equal neighbours are merged.
- `EXPLAIN` is point-in-time (`valid_t`, `tx_t`) and answers `{ok, decision, winning_rules, proof}`.

### 7. Proofs

- A default deny has a trivial proof of kind `default_deny`. Otherwise the proof has kind `policy_rule` with `rule_id`, `effect`, `priority`, `specificity`, `bindings`, `premises` and `overridden_rules`; `rule_id` is one of the winning rules and `specificity` is a two-element array.
- Where a fact is directly present, the proof should say so rather than derive it.
- Each premise justifies one body literal as `base_fact`, `derived_fact` (with its own rule, bindings and premises) or `negated_fact`.
- `overridden_rules` lists the firing rules of the opposite effect. Proofs must be sound: every rule and fact they cite is in force at that time, bindings are consistent, and derivations are finite and as shallow as possible.

### 8. Errors

- `INVALID_JSON` for unparseable lines, `UNKNOWN_OP` for a missing or unrecognised op, `INVALID_REQUEST` for bad fields, names or mode combinations, and `INVALID_INTERVAL` for an end not after its start or negative transaction times. The rule errors above are returned under their stated conditions.
