# BITEMP-POLICY — Behavioral Specification

## 1. Overview & Deliverable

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

---

## 2. Time Model & Bitemporal Storage

### 2.1 Timestamps and Half-Open Intervals

- **Valid time** timestamps are signed 64-bit integers (`i64`, e.g., `-100`, `0`, `42`).
- Every valid-time interval is **half-open**: `[valid_from, valid_to)`.
  - `valid_from` is a finite integer (`i64`).
  - `valid_to` is either a finite integer strictly greater than `valid_from`, or JSON `null` representing $+\infty$.
  - A point `t` lies in `[valid_from, valid_to)` iff `valid_from <= t` and (`valid_to == null` or `t < valid_to`).
  - Any interval with integer `valid_to <= valid_from` is invalid and MUST be rejected with `INVALID_INTERVAL`.
- **Transaction time (`tx`)** is a monotonic non-negative integer clock managed by the engine:
  - Initial empty state is at `tx = 0`.
  - Every **successful** mutating command (`ASSERT_FACT`, `RETRACT_FACT`, `ADD_RULE`, `REVOKE_RULE`) increments `current_tx` by `1` and returns `"tx": <new_current_tx>`.
  - Any **failed** command (`"ok": false`) MUST leave all state unchanged and MUST NOT increment `current_tx`.
  - Read-only commands (`QUERY_AT`, `EXPLAIN`, `DIFF`) NEVER increment `current_tx`.
- Every stored record carries a bitemporal rectangle `[valid_from, valid_to) × [tx_from, tx_to)` where `tx_from >= 1` and `tx_to` is either an integer `> tx_from` or `null` (currently live).
- A record is **alive at transaction time `tx_t`** iff `tx_from <= tx_t` and (`tx_to == null` or `tx_t < tx_to`).
  - At `tx_t = 0`, no records are alive.
  - If `tx_t > current_tx`, all currently live records (those with `tx_to == null`) are alive, yielding the same view as `tx_t = current_tx`.
  - Negative `tx_t` (or negative `tx1` / `tx2`) MUST be rejected with `INVALID_INTERVAL`.

### 2.2 Base Facts and Retroactive Splits

A **base fact** is a ground tuple `(pred, args)`:
- `pred`: string matching `^[a-z][a-z0-9_]*$`.
- `args`: array of zero or more strings (constants; must NOT start with `?`).

At any transaction time `tx_t`, the valid-time set of `(pred, args)` is the union of `[vf, vt)` over all records of `(pred, args)` alive at `tx_t`.

- **`ASSERT_FACT(pred, args, valid_from, valid_to)`** at transaction time `tx`:
  - Makes `(pred, args)` true on `[valid_from, valid_to)` for all `tx_t >= tx`, without altering any view at `tx_t < tx`.
  - Implementations may either append `[valid_from, valid_to) × [tx, null)` or coalesce overlapping/adjacent live records by closing them at `tx_to = tx` and inserting the merged interval with `tx_from = tx`. Both produce identical valid-time unions at every `tx_t`.
- **`RETRACT_FACT(pred, args, valid_from, valid_to)`** at transaction time `tx`:
  - Removes `(pred, args)` on `[valid_from, valid_to)` for all `tx_t >= tx`, **preserving all historical `tx_t < tx` views**.
  - Specifically, for every currently live record `[vf, vt) × [tf, null)` of `(pred, args)` whose valid-time interval overlaps `[valid_from, valid_to)`:
    1. Close the existing record by setting `tx_to = tx`.
    2. If `vf < valid_from`, insert left remainder `[vf, valid_from) × [tx, null)`.
    3. If `valid_to != null` and (`vt == null` or `valid_to < vt`), insert right remainder `[valid_to, vt) × [tx, null)`.
  - Retracting a fact or window that has no live overlap is a valid no-op that still succeeds and increments `current_tx`.

### 2.3 Bitemporal Rules

Rules are also bitemporal:
- **`ADD_RULE`** registers a rule with unique string `id` on `[valid_from, valid_to) × [tx, null)`.
  - Rule `id` must be a non-empty string and must NEVER have been used before (even if previously revoked). Reusing an existing `id` MUST return `DUPLICATE_RULE_ID`.
- **`REVOKE_RULE(id, [valid_from, valid_to])`** at transaction time `tx`:
  - If `id` has never been added, return `UNKNOWN_RULE_ID`.
  - If `valid_from` and `valid_to` are both omitted: close all currently live valid-time intervals of rule `id` by setting `tx_to = tx`.
  - If `valid_from` is provided (`valid_to` must also be provided, as integer or `null`): retract `[valid_from, valid_to)` from the live valid-time intervals of rule `id` at `tx`, performing the exact same retroactive split as `RETRACT_FACT`.
  - Providing only one of `valid_from` / `valid_to` is an `INVALID_REQUEST`.

---

## 3. Rule Language, Safety & Stratification

### 3.1 Terms and Literals

- **Variable:** string matching `^\?[a-zA-Z_][a-zA-Z0-9_]*$` (e.g., `"?u"`, `"?doc"`).
- **Constant:** any string NOT starting with `?` (e.g., `"alice"`, `"read"`, `"doc-1"`).
  - A string starting with `?` that does not match the variable regex is an `INVALID_REQUEST`.
- **Body Literal:**
  ```json
  {"pred": "role", "args": ["?u", "admin"], "neg": false}
  ```
  - `"neg"` is optional and defaults to `false`.
  - `"pred"` must match `^[a-z][a-z0-9_]*$`.
  - `"args"` is an array of terms (variables or constants).

### 3.2 Rule Kinds

1. **Derive Rule (`"kind": "derive"`):**
   - `head`: `{"pred": "<pred>", "args": [<term>, ...]}`
   - `body`: array of body literals.
   - Derives ground facts `(pred, args)` into the fact relation `pred`.
2. **Policy Rule (`"kind": "policy"`):**
   - `effect`: `"ALLOW"` or `"DENY"`.
   - `priority`: signed 64-bit integer (`i64`). Higher integer = higher priority.
   - `head`: `{"subject": <term>, "action": <term>, "resource": <term>}`
   - `body`: array of body literals.
   - Produces a policy decision candidate `(effect, priority, specificity, rule_id)` for any ground `(subject, action, resource)` matching `head` under a satisfying substitution of `body`.

### 3.3 Safety (Range Restriction)

Every rule (both `derive` and `policy`) MUST be **range-restricted**:
- Every variable appearing in `head` MUST appear in at least one **positive** (`"neg": false`) literal in `body`.
- Every variable appearing in any **negative** (`"neg": true`) literal in `body` MUST appear in at least one **positive** (`"neg": false`) literal in `body`.
- Note: a rule with an empty `body` (or only negative ground literals) is safe iff `head` and all negative literals contain only constants (no variables).
- Violating safety MUST be rejected with `UNSAFE_RULE`.

### 3.4 Stratification

Consider the directed **predicate dependency graph** over all **currently live** `derive` rules (rules having at least one live valid-time interval at `current_tx`), plus the candidate new `derive` rule:
- For each `derive` rule with head predicate `H` and body literal `(P, neg)`:
  - Add a **positive** edge `H -> P` if `neg == false`.
  - Add a **negative** edge `H -> P` if `neg == true`.
- A rule set is **stratifiable** iff the dependency graph contains **no directed cycle with at least one negative edge**.
- Positive cycles (e.g., transitive closure `inherits(?a, ?c) :- inherits(?a, ?b), inherits(?b, ?c)`) ARE allowed and have a unique finite least fixpoint.
- If `ADD_RULE` (`"kind": "derive"`) would introduce a cycle containing a negative edge (including a self-loop `p(?x) :- base(?x), NOT p(?x)`), it MUST be rejected with `UNSTRATIFIABLE_RULE`.
- Note: Because revoking a rule only removes edges, checking stratification on `ADD_RULE` guarantees stratifiability at every `(valid_t, tx_t)`.

---

## 4. Evaluation Semantics (Elementary Intervals)

For any fixed transaction time `tx_t` and query window `[q_from, q_to)` (or point `valid_t`, which is equivalent to `[valid_t, valid_t + 1)`):

1. **Elementary Partition:** Collect all finite endpoints (`valid_from`, and `valid_to` when non-`null`) of:
   - all base fact records alive at `tx_t`,
   - all rule records alive at `tx_t`,
   - plus `q_from` (and `q_to` if non-`null`).
   Filter to endpoints lying strictly inside `(q_from, q_to)`, sort and deduplicate them as $e_1 < e_2 < \dots < e_k$.
   This partitions `[q_from, q_to)` into **elementary atomic intervals**:
   $$[q_{\text{from}}, e_1), [e_1, e_2), \dots, [e_k, q_{\text{to}})$$
   (if $k = 0$, the single interval $[q_{\text{from}}, q_{\text{to}})$).
   Across every point $t$ inside an elementary interval $I$, the set of active base facts and active rules is **identical**.

2. **Point / Atomic-Interval Stratified Fixpoint:** On each elementary interval $I$:
   - Partition predicates into strata $S_0, S_1, \dots, S_m$ respecting the dependency graph (if `H -> P` is positive, $\text{stratum}(P) \le \text{stratum}(H)$; if negative, $\text{stratum}(P) < \text{stratum}(H)$).
   - Start with `facts` = all base facts active on $I$ at `tx_t`.
   - For stratum $s = 0, 1, \dots, m$:
     - Repeatedly fire all active `derive` rules whose head predicate is in stratum $s$ until no new ground facts are added:
       - A substitution $\theta$ mapping the rule's variables to constants satisfies `body` iff every positive literal $\theta(L)$ is in `facts`, and every negative literal $\theta(L)$ is NOT in `facts`.
       - Add $\theta(\text{head})$ to `facts`.
   - Because all rules are range-restricted and base facts are finite, this fixpoint is finite and unique.
   - Note that interval-intersection joins (positive literals active on overlapping valid-time windows) and `NOT` interval subtraction (a negative literal punching a hole in the middle of a positive interval, splitting 1 interval into 2) arise automatically and exactly from this semantics.

3. **Policy Rule Firing:** On $I$, a live `policy` rule `r` fires for query `(subject, action, resource)` iff there exists a substitution $\theta$ such that $\theta(\text{r.head}) = (\text{subject}, \text{action}, \text{resource})$ and $\theta$ satisfies `r.body` against `facts`.

---

## 5. Three-Axis Conflict Resolution & Sub-Interval Coalescing

On an elementary interval $I$, let $F$ be the set of all active policy rules that fired for `(subject, action, resource)`.

- If $F = \emptyset$:
  - `decision = "DEFAULT_DENY"`
  - `winning_rules = []`
- Otherwise, rank every firing rule $r \in F$ by the following **3-axis precedence**:
  1. **Axis 1 — Priority:** Higher `r.priority` wins.
  2. **Axis 2 — Specificity:** Higher `(head_constants, body_literals)` wins lexicographically, where:
     - `head_constants` $\in \{0, 1, 2, 3\}$ is the number of **constant** (non-variable) terms among `[r.head.subject, r.head.action, r.head.resource]`.
     - `body_literals` $= |\text{r.body}|$ is the total number of literals (positive + negative) in `r.body`.
  3. **Axis 3 — Deny-Overrides:** Among all rules in $F$ tied for the maximum `(priority, head_constants, body_literals)`:
     - If at least one tied rule has `effect == "DENY"`:
       - `decision = "DENY"`
       - `winning_rules` = sorted (lexicographical ASCII order) list of `id`s of those tied `"DENY"` rules.
     - Otherwise (all tied top rules have `effect == "ALLOW"`):
       - `decision = "ALLOW"`
       - `winning_rules` = sorted list of `id`s of those tied `"ALLOW"` rules.

**Maximal Uniform Sub-Interval Coalescing:**
For window queries (`QUERY_AT` with `valid_from`/`valid_to`), adjacent elementary intervals $I_j = [a, b)$ and $I_{j+1} = [b, c)$ MUST be merged into $[a, c)$ iff they have the exact same `(decision, winning_rules)`. The output `segments` is thus the unique partition of `[valid_from, valid_to)` into maximal uniform sub-intervals in ascending time order.

---

## 6. NDJSON Command & Response Reference

### 6.1 `ASSERT_FACT`

Request:
```json
{"op": "ASSERT_FACT", "pred": "role", "args": ["alice", "admin"], "valid_from": 0, "valid_to": 100}
```
Response:
```json
{"ok": true, "tx": 1}
```

### 6.2 `RETRACT_FACT`

Request:
```json
{"op": "RETRACT_FACT", "pred": "role", "args": ["alice", "admin"], "valid_from": 30, "valid_to": 60}
```
Response:
```json
{"ok": true, "tx": 2}
```

### 6.3 `ADD_RULE`

Derive rule request:
```json
{
  "op": "ADD_RULE",
  "id": "d_eff_role",
  "kind": "derive",
  "valid_from": 0,
  "valid_to": null,
  "head": {"pred": "eff_role", "args": ["?u", "?r"]},
  "body": [
    {"pred": "role", "args": ["?u", "?r"]},
    {"pred": "suspended", "args": ["?u"], "neg": true}
  ]
}
```
Policy rule request:
```json
{
  "op": "ADD_RULE",
  "id": "p_admin_read",
  "kind": "policy",
  "effect": "ALLOW",
  "priority": 10,
  "valid_from": 0,
  "valid_to": null,
  "head": {"subject": "?u", "action": "read", "resource": "?d"},
  "body": [
    {"pred": "eff_role", "args": ["?u", "admin"]},
    {"pred": "doc", "args": ["?d"]}
  ]
}
```
Response:
```json
{"ok": true, "tx": 3}
```

### 6.4 `REVOKE_RULE`

Full revocation request:
```json
{"op": "REVOKE_RULE", "id": "p_admin_read"}
```
Partial valid-time revocation request:
```json
{"op": "REVOKE_RULE", "id": "p_admin_read", "valid_from": 40, "valid_to": 80}
```
Response:
```json
{"ok": true, "tx": 4}
```

### 6.5 `QUERY_AT`

**Point mode** (`valid_t` provided; `valid_from`/`valid_to` omitted):
```json
{"op": "QUERY_AT", "subject": "alice", "action": "read", "resource": "doc1", "valid_t": 10, "tx_t": 3}
```
Response:
```json
{"ok": true, "decision": "ALLOW", "winning_rules": ["p_admin_read"]}
```

**Window mode** (`valid_from` and `valid_to` provided; `valid_t` omitted):
```json
{"op": "QUERY_AT", "subject": "alice", "action": "read", "resource": "doc1", "valid_from": 0, "valid_to": 100, "tx_t": 3}
```
Response:
```json
{
  "ok": true,
  "segments": [
    {"valid_from": 0, "valid_to": 30, "decision": "ALLOW", "winning_rules": ["p_admin_read"]},
    {"valid_from": 30, "valid_to": 60, "decision": "DEFAULT_DENY", "winning_rules": []},
    {"valid_from": 60, "valid_to": 100, "decision": "ALLOW", "winning_rules": ["p_admin_read"]}
  ]
}
```
Providing both `valid_t` and `valid_from`/`valid_to` (or neither) returns `INVALID_REQUEST`.

### 6.6 `DIFF`

Compares the policy evaluation of `(subject, action, resource)` between `tx1` and `tx2`.

**Point mode** (`valid_t` provided):
```json
{"op": "DIFF", "subject": "alice", "action": "read", "resource": "doc1", "valid_t": 45, "tx1": 1, "tx2": 2}
```
Response:
```json
{
  "ok": true,
  "changed": true,
  "before": {"decision": "ALLOW", "winning_rules": ["p_admin_read"]},
  "after": {"decision": "DEFAULT_DENY", "winning_rules": []}
}
```

**Window mode** (`valid_from` and `valid_to` provided):
```json
{"op": "DIFF", "subject": "alice", "action": "read", "resource": "doc1", "valid_from": 0, "valid_to": 100, "tx1": 1, "tx2": 2}
```
Response:
```json
{
  "ok": true,
  "changes": [
    {
      "valid_from": 30,
      "valid_to": 60,
      "before": {"decision": "ALLOW", "winning_rules": ["p_admin_read"]},
      "after": {"decision": "DEFAULT_DENY", "winning_rules": []}
    }
  ]
}
```
- Only sub-intervals where `before != after` (comparing both `decision` and `winning_rules`) are included in `changes`.
- Adjacent sub-intervals with identical `(before, after)` MUST be coalesced into a single maximal change interval.
- If nothing changed across `[valid_from, valid_to)`, `"changes": []`.

### 6.7 `EXPLAIN`

Request (always point-in-time):
```json
{"op": "EXPLAIN", "subject": "alice", "action": "read", "resource": "doc1", "valid_t": 10, "tx_t": 3}
```
Response:
```json
{
  "ok": true,
  "decision": "ALLOW",
  "winning_rules": ["p_admin_read"],
  "proof": { ... }
}
```

---

## 7. Minimal Derivation & Conflict Witness Trees (`EXPLAIN`)

### 7.1 Proof Schema

1. If `decision == "DEFAULT_DENY"`:
   ```json
   {"kind": "default_deny"}
   ```
2. If `decision` is `"ALLOW"` or `"DENY"`:
   ```json
   {
     "kind": "policy_rule",
     "rule_id": "p_admin_read",
     "effect": "ALLOW",
     "priority": 10,
     "specificity": [1, 2],
     "bindings": {"?u": "alice", "?d": "doc1"},
     "premises": [ ... ],
     "overridden_rules": []
   }
   ```
   - `rule_id`: any rule in `winning_rules` (when multiple rules tie, **any** winning rule is accepted).
   - `specificity`: 2-element array `[head_constants, body_literals]`.
   - `bindings`: JSON object mapping **every variable appearing in the rule** (and NO other keys) to its bound constant string. (Empty `{}` if the rule has no variables.)
   - `premises`: array of the exact same length as `rule.body`, where `premises[i]` justifies `rule.body[i]` under `bindings`:
     - Positive literal instantiated to `(pred, args)`:
       - **Base fact:** `{"kind": "base_fact", "pred": pred, "args": args}`
       - **Derived fact:**
         ```json
         {
           "kind": "derived_fact",
           "pred": "eff_role",
           "args": ["alice", "admin"],
           "rule_id": "d_eff_role",
           "bindings": {"?u": "alice", "?r": "admin"},
           "premises": [
             {"kind": "base_fact", "pred": "role", "args": ["alice", "admin"]},
             {"kind": "negated_fact", "pred": "suspended", "args": ["alice"]}
           ]
         }
         ```
     - Negative literal (`neg: true`) instantiated to `(pred, args)`:
       - **Negated fact:** `{"kind": "negated_fact", "pred": pred, "args": args}`
   - `overridden_rules`: sorted (lexicographical ASCII) list of all active policy rule `id`s that **also fired** for `(subject, action, resource)` at `(valid_t, tx_t)` with the **opposite** effect of `decision` (i.e., `ALLOW` rules overridden by a winning `DENY`, or `DENY` rules overridden by a higher-ranked `ALLOW`).

### 7.2 Soundness & Minimality Requirements

Any proof returned by `EXPLAIN` is accepted iff it satisfies ALL of the following:

1. **Soundness:**
   - Every referenced `policy_rule` and `derived_fact` rule is alive at `(valid_t, tx_t)`.
   - Every `bindings` map contains the exact set of variables present in that rule and instantiates `head` to the claimed target/fact.
   - Every `base_fact` is active at `(valid_t, tx_t)`.
   - Every `negated_fact` is NOT derivable (neither base nor derived) at `(valid_t, tx_t)`.
   - `overridden_rules` matches the exact sorted list of firing opposing-effect policy rules.
2. **Acyclicity:** No `derived_fact` `(pred, args)` appears as an ancestor of itself anywhere in the proof tree.
3. **Base-over-Derived:** If a positive premise `(pred, args)` is directly active as a base fact at `(valid_t, tx_t)`, it MUST be justified as `{"kind": "base_fact", ...}`, NOT as a `derived_fact`.
4. **Minimum Derivation Depth:** Define node depth recursively:
   - `depth(base_fact) = 0`
   - `depth(negated_fact) = 0`
   - `depth(derived_fact) = 1 + max({depth(p) for p in premises}, default=0)`
   For every `derived_fact` node `(pred, args)` in the proof tree, its `depth` MUST equal the **minimum possible derivation depth** of `(pred, args)` at `(valid_t, tx_t)`.
   - Note: When multiple distinct rules or bindings achieve the same minimum depth, **any** of them is accepted.

---

## 8. Error Codes

Every failed command returns:
```json
{"ok": false, "error": "<CODE>", "message": "<description>"}
```

| Error Code | Condition |
| --- | --- |
| `INVALID_JSON` | Input line is not valid JSON or not a JSON object. |
| `UNKNOWN_OP` | Missing or unrecognized `"op"` field. |
| `INVALID_REQUEST` | Missing/wrong-type field, invalid predicate/variable name, invalid `kind`/`effect`, or invalid mode combination (`valid_t` vs `valid_from`/`valid_to`). |
| `INVALID_INTERVAL` | Integer `valid_to <= valid_from`, or negative `tx_t` / `tx1` / `tx2`. |
| `DUPLICATE_RULE_ID` | `ADD_RULE` with a rule `id` that was already registered. |
| `UNKNOWN_RULE_ID` | `REVOKE_RULE` with a rule `id` that does not exist. |
| `UNSAFE_RULE` | Rule violates range-restriction (variable in head or negative literal not bound by any positive literal). |
| `UNSTRATIFIABLE_RULE` | `ADD_RULE` (`derive`) introduces a dependency cycle containing a negative edge among live derive rules. |
