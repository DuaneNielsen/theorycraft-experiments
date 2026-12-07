# SMT-LIB2 `QF_UFLRA` / `QF_UFLIA` / `QF_AUFLIA` Solver — Benchmark Specification

## 1. Overview & Deliverable

Build a standalone, single-binary Rust CLI solver for the SMT-LIB 2.6 quantifier-free logics **`QF_UFLRA`** (Uninterpreted Functions + Linear Real Arithmetic), **`QF_UFLIA`** (Uninterpreted Functions + Linear Integer Arithmetic), and **`QF_AUFLIA`** (Extensional Arrays + Uninterpreted Functions + Linear Integer Arithmetic), including incremental solving (`push`/`pop`/`reset`) and `(get-model)` witness generation.

- **Binary path:** `dist/smt-uflra` (compiled in release mode).
- **Crate policy:**
  - **Allowed:** Rust standard library (`std`) and arbitrary-precision numeric crates (`num-bigint`, `num-rational`, `num-traits`, `num-integer`).
  - **Forbidden:** Any external SAT, SMT, LP, MILP, congruence-closure, e-graph, or SMT-LIB parser/wrapper crate (including but not limited to `z3`, `varisat`, `cadical`, `kissat`, `splr`, `minisat`, `good_lp`, `highs`, `clarabel`, `minilp`, `egg`, `egglog`, `rsmt2`, `smt2parser`, `oxiz`, `cvc5`). All parsing, CNF/Tseitin encoding, CDCL search, congruence closure, exact rational simplex, theory combination, and model generation must be implemented from scratch.
- **No external runtime dependencies:** The binary must not shell out to `z3`, `cvc5`, `python`, or any other tool, and must not perform network I/O.

---

## 2. CLI Interface & I/O Contract

```
smt-uflra [<input.smt2>]
```

- **Input:**
  - If a positional file path argument is provided (and is not `-`), read the SMT-LIB2 script from that file.
  - If no argument is provided (or the argument is `-`), read the SMT-LIB2 script from `stdin`.
- **Output (`stdout`):**
  - Commands are executed strictly in order.
  - Silent commands (`set-logic`, `set-option`, `set-info`, `declare-sort`, `declare-fun`, `declare-const`, `assert`, `push`, `pop`, `reset`, `exit`) produce **no output**.
  - `(check-sat)` prints a single line: `sat`, `unsat`, or `unknown`.
  - `(get-model)` prints a single balanced SMT-LIB2 S-expression representing a model (Section 6).
- **Exit status:**
  - Exit `0` on normal completion (reaching EOF or executing `(exit)`).
  - Diagnostic messages, if any, must go to `stderr` only, never `stdout`.

---

## 3. Lexical Grammar & S-Expression Syntax

SMT-LIB2 scripts are sequences of S-expressions.

| Construct | Lexical Rule | Examples |
| --- | --- | --- |
| Whitespace | ASCII space (`0x20`), tab (`\t`), `\r`, `\n` | — |
| Line comment | `;` through end of line (`\n` or EOF) | `; comment` |
| Delimiters | `(` and `)` | `(check-sat)` |
| Numeral | `0` or `[1-9][0-9]*` (arbitrary precision) | `0`, `42`, `999999999999999999999` |
| Decimal | `<numeral>.<digit>+` (exact rational $N / 10^k$) | `0.5`, `12.375`, `0.0001` |
| Simple symbol | Starts with `[a-zA-Z~!@$%^&*_+=<>.?/-]`, followed by zero or more `[a-zA-Z0-9~!@$%^&*_+=<>.?/-]` | `x`, `f_1`, `<=`, `=>`, `a-b` |
| Quoted symbol | `\|...\|` containing any character except `\|` and `\` | `\|my var\|`, `\|x+1\|` |
| Keyword | `:` followed by simple-symbol characters | `:produce-models`, `:status` |
| String literal | `"..."` with `""` representing an escaped quote | `"hello"` |

**Notes:**
- Numerals and decimals may exceed 64-bit integer range; parse them directly into arbitrary-precision rationals (`BigRational`).
- A decimal literal `d.f` denotes the **exact** rational value $\frac{\text{int}(d \Vert f)}{10^{|f|}}$ (e.g., `0.1` is exactly $\frac{1}{10}$, never IEEE-754 binary float).
- Quoted symbols `|foo|` and simple symbols `foo` denote the same symbol name if the inner text is identical; preserve symbol identity faithfully in `(get-model)`.

---

## 4. Supported Commands

| Command | Behavior | Output |
| --- | --- | --- |
| `(set-logic <sym>)` | Accept `QF_UFLRA`, `QF_UFLIA`, `QF_AUFLIA`, `QF_LIA`, `QF_UF`, `QF_LRA`, `QF_BOOL`, `ALL`. | None |
| `(set-option <kw> <val>)` | Accept and ignore (e.g., `:produce-models true`). | None |
| `(set-info <kw> <val>)` | Accept and ignore (e.g., `:status sat`). | None |
| `(declare-sort <sym> 0)` | Declare a 0-ary uninterpreted sort `<sym>`. | None |
| `(declare-fun <sym> (<sort>*) <sort>)` | Declare a constant (empty arg list) or uninterpreted function of arity $k \ge 1$. | None |
| `(declare-const <sym> <sort>)` | Equivalent to `(declare-fun <sym> () <sort>)`. | None |
| `(assert <term>)` | Add a `Bool`-sorted formula to the current assertion level. | None |
| `(check-sat)` | Decide satisfiability of all active assertions across the stack. | `sat`, `unsat`, or `unknown` |
| `(get-model)` | Emit a model satisfying all active assertions (called only when the most recent `(check-sat)` returned `sat`). | Model S-expression |
| `(push)` / `(push <n>)` | Push `1` (or `n >= 0`) new assertion/declaration scope levels onto the stack. | None |
| `(pop)` / `(pop <n>)` | Pop `1` (or `n >= 0`) scope levels, discarding all assertions and declarations made within those levels. | None |
| `(reset)` | Clear all sorts, declarations, assertions, and stack levels back to the initial empty state. | None |
| `(exit)` | Terminate immediately with exit status `0`, ignoring any remaining input. | None |

**Scoping semantics for `push` / `pop`:**
- Every assertion and declaration (`declare-sort`, `declare-fun`, `declare-const`) belongs to the scope level active when it was issued.
- `(pop k)` removes the top `k` levels cleanly: no learned clauses, variable bounds, e-graph merges, or cached conflict state from popped assertions may leak into subsequent `(check-sat)` calls.
- A symbol declared inside a pushed scope may be re-declared (even with a different sort/signature) after that scope is popped.
- Calling `(push 0)` or `(pop 0)` is a no-op.

---

## 5. Sorts, Terms, and Exact Semantics

### 5.1 Sorts
- `Bool`: two-element Boolean domain $\{\top, \bot\}$.
- `Real`: the field of rational numbers $\mathbb{Q}$ (equivalently, real arithmetic is complete for linear quantifier-free formulas over $\mathbb{Q}$).
- `Int`: the ring of exact arbitrary-precision integers $\mathbb{Z}$.
- `(Array I E)`: extensional total maps from index sort `I` to element sort `E` (including nested arrays such as `(Array Int (Array Int Int))`, and arrays indexed by `Int`, `Bool`, or uninterpreted sorts `U`).
- Uninterpreted sorts `U`: non-empty, stably infinite domains (no fixed finite cardinality cap).

Note: `Int` and `Real` are distinct sorts; scripts in `QF_UFLRA` use `Real`, while scripts in `QF_UFLIA` and `QF_AUFLIA` use `Int` (no implicit coercion between `Int` and `Real`).

### 5.2 Boolean Connectives & Polymorphic Operators

| Operator | Arity / Associativity | Semantics |
| --- | --- | --- |
| `true`, `false` | 0-ary (`Bool`) | Boolean constants $\top, \bot$. |
| `(not a)` | 1-ary (`Bool -> Bool`) | Logical negation $\neg a$. |
| `(and a1 ... ak)` | $k \ge 1$ (`Bool* -> Bool`) | Conjunction $a_1 \land \dots \land a_k$. |
| `(or a1 ... ak)` | $k \ge 1$ (`Bool* -> Bool`) | Disjunction $a_1 \lor \dots \lor a_k$. |
| `(=> a1 ... ak)` | $k \ge 2$, **right-associative** | `(=> a b c)` $\equiv$ `(=> a (=> b c))` $\equiv \neg a \lor (\neg b \lor c)$. |
| `(xor a1 ... ak)` | $k \ge 2$, **left-associative** | `(= (xor a b c) (xor (xor a b) c))` (odd parity). |
| `(ite c t e)` | 3-ary (`Bool, S, S -> S`) | If `c` is true, evaluates to `t`; else `e`. Valid for **any** sort `S` (`Bool`, `Real`, or uninterpreted `U`). |
| `(= t1 ... tk)` | $k \ge 2$, **chainable** | `(= a b c)` $\equiv$ `(and (= a b) (= b c))`. Valid for any matching sort `S`. |
| `(distinct t1 ... tk)` | $k \ge 2$, **pairwise** | $\bigwedge_{1 \le i < j \le k} (t_i \neq t_j)$. Valid for any matching sort `S`. |

### 5.3 Linear Real Arithmetic (`LRA`)

All arithmetic is **exact arbitrary-precision rational arithmetic** over $\mathbb{Q}$. Floating-point approximations (`f64`) are unsound and will fail exact-rational and tight-inequality tests.

| Operator | Syntax & Rules | Semantics |
| --- | --- | --- |
| Unary negation | `(- t)` | $-t$. Used for negative constants like `(- 5)`, `(- 0.25)`, `(- (/ 3 4))` as well as general linear terms `(- (+ x y))`. |
| Addition | `(+ t1 ... tk)` ($k \ge 1$) | $t_1 + \dots + t_k$. |
| Subtraction | `(- t1 t2 ... tk)` ($k \ge 2$, **left-associative**) | `(- a b c)` $\equiv$ `(- (- a b) c)` $= a - b - c$. |
| Scalar multiplication | `(* t1 ... tk)` ($k \ge 2$) | Linear product: at most one argument contains variables/UF applications; all other arguments evaluate to rational constants. E.g. `(* 3 x)`, `(* x (/ 1 2))`, `(* (- 2) 3 (+ x y))`. |
| Scalar division | `(/ t c)` (and `(/ c1 c2)` for constants) | Exact rational division by a non-zero rational constant $c \in \mathbb{Q} \setminus \{0\}$. Equivalent to `(* (/ 1 c) t)`. |
| Comparisons | `(< t1 ... tk)`, `(<= t1 ... tk)`, `(> t1 ... tk)`, `(>= t1 ... tk)` ($k \ge 2$, **chainable**) | `(< a b c)` $\equiv$ `(and (< a b) (< b c))`, and similarly for `<=`, `>`, `>=`. |

**Strict inequalities and density:**
- Over $\mathbb{Q}$, strict inequalities `<` and `>` require infinitesimal handling (e.g., $\mathbb{Q}_\delta$ pairs $(r, k)$ representing $r + k\delta$ for sufficiently small $\delta > 0$, as in Dutertre & de Moura 2006).
- Example: `(and (< 0 x) (< x 1))` is `sat` (e.g., $x = \frac{1}{2}$).
- Example: `(and (< x y) (< y z) (< z x))` is `unsat`.
- Example: `(and (<= x y) (<= y z) (< z x))` is `unsat`.
- Example: `(and (< x 1) (>= x 1))` is `unsat`.

### 5.4 Linear Integer Arithmetic (`LIA` / `QF_UFLIA`)

All `Int` arithmetic is **exact arbitrary-precision integer arithmetic** over $\mathbb{Z}$ (`BigInt`).

| Operator | Syntax & Rules | Semantics |
| --- | --- | --- |
| Unary negation | `(- t)` | $-t$. |
| Addition | `(+ t1 ... tk)` ($k \ge 1$) | $t_1 + \dots + t_k$. |
| Subtraction | `(- t1 t2 ... tk)` ($k \ge 2$, **left-associative**) | `(- a b c)` $\equiv$ `(- (- a b) c)`. |
| Scalar multiplication | `(* t1 ... tk)` ($k \ge 2$) | Linear integer product: at most one argument contains variables/UF/array terms; all others evaluate to integer constants. |
| Euclidean division | `(div t c)` | Exact SMT-LIB 2.6 Euclidean quotient by a non-zero integer constant $c \in \mathbb{Z} \setminus \{0\}$ (positive $c > 0$ in this suite). |
| Euclidean modulo | `(mod t c)` | Exact SMT-LIB 2.6 Euclidean remainder by a non-zero integer constant $c \in \mathbb{Z} \setminus \{0\}$ (positive $c > 0$ in this suite). |
| Comparisons | `(< t1 ... tk)`, `(<= t1 ... tk)`, `(> t1 ... tk)`, `(>= t1 ... tk)` ($k \ge 2$, **chainable**) | Standard integer order; note that over $\mathbb{Z}$, `(< a b)` $\equiv$ `(<= (+ a 1) b)`. |

**Exact Euclidean `div` and `mod` semantics (SMT-LIB 2.6 `Ints`):**
- For every integer $t \in \mathbb{Z}$ and non-zero constant $c \in \mathbb{Z} \setminus \{0\}$, `(div t c)` $= q$ and `(mod t c)` $= r$ are uniquely determined by:
  $$t = c \cdot q + r \qquad \text{and} \qquad 0 \le r < |c|.$$
- **Negative dividend note:** `(mod t c)` is **always non-negative** ($0 \le r < |c|$), never Rust's truncating `%`. For example:
  - `(div (- 7) 3)` $= -3$ and `(mod (- 7) 3)` $= 2$ (since $-7 = 3 \cdot (-3) + 2$ and $0 \le 2 < 3$).
- Because $c$ is a constant, `(div t c)` and `(mod t c)` are completely linearizable via fresh integer variables $q, r$ with $t = c \cdot q + r \land 0 \le r < |c|$.

**Integrality, cuts, and non-convexity:**
- Linear relaxations that are feasible over $\mathbb{Q}$ may be unsatisfiable over $\mathbb{Z}$ (e.g., `(< 0 x) ∧ (< x 1)`, `(= (* 2 x) 1)`, Chvátal-Gomory odd-cycle cuts such as `x+y<=1 ∧ y+z<=1 ∧ z+x<=1 ∧ 2(x+y+z)>=3`, GCD-infeasible Diophantine equations such as `6x + 9y + 15z = 1`, and Frobenius coin problems).
- `LIA` is **non-convex**: `(and (<= 1 x) (<= x 2))` entails `(or (= x 1) (= x 2))`. Therefore `(and (<= 1 x) (<= x 2) (distinct (f x) (f 1)) (distinct (f x) (f 2)))` is **`unsat`** in `QF_UFLIA` (even though it is `sat` in `QF_UFLRA`).

### 5.5 Theory of Extensional Arrays (`QF_AUFLIA`)

An array of sort `(Array I E)` is a total map from index sort `I` to element sort `E`.

| Operator | Signature | Semantics |
| --- | --- | --- |
| `(select a i)` | `(Array I E), I -> E` | Value of array `a` at index `i`. |
| `(store a i v)` | `(Array I E), I, E -> (Array I E)` | Functional update: identical to `a` everywhere except index `i`, where it maps to `v`. |
| `(= a b)` / `(distinct a b)` | `(Array I E)^k -> Bool` | **Extensional equality:** `(= a b)` $\iff \forall i \in I.\; \text{select}(a, i) = \text{select}(b, i)$. |
| `(ite c a b)` | `Bool, (Array I E), (Array I E) -> (Array I E)` | Conditional array selection. |

**Required Array Axioms:**
1. **Read-Over-Write Same (ROW1):** $\forall a, i, v.\; \text{select}(\text{store}(a, i, v), i) = v$.
2. **Read-Over-Write Different (ROW2):** $\forall a, i, j, v.\; i \neq j \implies \text{select}(\text{store}(a, i, v), j) = \text{select}(a, j)$.
3. **Extensionality:** $\forall a, b.\; a \neq b \implies \exists k.\; \text{select}(a, k) \neq \text{select}(b, k)$.
   - Consequence: `(store a i (select a i)) = a` is a theorem (so `(distinct (store a i (select a i)) a)` is **`unsat`**).
   - Consequence: Stores at distinct indices commute (`i != j => store(store(a,i,u),j,v) = store(store(a,j,v),i,u)`).
   - Consequence: Over finite index sort `Bool`, `(= (select a true) (select b true)) ∧ (= (select a false) (select b false))` entails `(= a b)`.
4. **Nested arrays & UF interaction:** Nested sorts such as `(Array Int (Array Int Int))`, arrays indexed by uninterpreted sorts `(Array U Int)`, and uninterpreted functions taking or returning arrays (e.g., `h : (Array Int Int) -> Int`, `mem : Int -> (Array Int Int)`) are all supported and obey congruence with extensional array equality.

### 5.6 Uninterpreted Functions (`UF`)

- Any declared function `f : (S_1, ..., S_n) -> R` is an uninterpreted total function.
- `f` satisfies **congruence**:
  $$\forall \vec{a}, \vec{b}:\quad \left(\bigwedge_{i=1}^n a_i = b_i\right) \implies f(a_1, \dots, a_n) = f(b_1, \dots, b_n).$$
- Functions may mix sorts arbitrarily: e.g., `f : Real -> Real`, `g : (Real, Real) -> Real`, `p : Real -> Bool`, `h : U -> Real`, `k : (U, Bool) -> U`, `m : Int -> (Array Int Int)`, `hash : (Array Int Int) -> Int`.
- Equality on `Bool` is biconditional (`(= p q)` $\equiv$ `(and (=> p q) (=> q p))`), so `p = true` and `q = true` implies `f(p) = f(q)`.

### 5.7 Theory Combination (`QF_UFLRA`, `QF_UFLIA`, `QF_AUFLIA`)

Theories share `Real`, `Int`, `Bool`, `U`, and `(Array I E)` interface terms. Equalities (and finite-domain disjunctions in `LIA`/`Bool`) derived in one theory must be visible to all others:
- **LRA $\to$ UF:** `x <= y ∧ y <= x` entails `x = y`, which entails `f(x) = f(y)`. More generally, equalities entailed by multi-variable simplex facets (Farkas combinations) must propagate to `UF`.
- **Linear-system $\to$ UF:** `(and (= (+ x y) 4) (= (- x y) 0) (distinct (f x) (f y)))` entails `x = 2, y = 2`, hence `x = y`, hence `f(x) = f(y)` — **`unsat`**.
- **UF $\to$ LRA/LIA:** `(and (= a b) (< (f a) (f b)))` entails `f(a) = f(b)`, contradicting `f(a) < f(b)` — **`unsat`**.
- **Multi-round Nelson-Oppen chains:** Deep alternating LRA/LIA $\leftrightarrow$ UF $\leftrightarrow$ Array chains of 4–8 rounds must converge to a consistent shared arrangement or `unsat`.
- **Disequality splitting & non-convexity:** Both disjunctive `LRA`+`UF` and non-convex `LIA`+`UF`+`Array` require splitting on interface equalities/disequalities when a candidate theory model collides on distinct UF/Array arguments.
- **Extensional Array $\leftrightarrow$ UF:** `b = store(a, i, select(a, i))` entails `a = b`, which entails `h(a) = h(b)` for any `h : (Array Int Int) -> Int`.

### 5.8 Local `let` Bindings

```smt2
(let ((x1 t1) (x2 t2) ... (xk tk)) body)
```

- **Parallel binding:** Each `ti` is evaluated in the scope **outside** the `let`, not seeing `x1 .. xk`.
- `let` bindings may be nested and may shadow outer `let` variables or declared constants.
- `let` may bind terms of any sort (`Bool`, `Real`, or uninterpreted `U`).

---

## 6. `(get-model)` Output Format & Witness Verification

When `(get-model)` is executed immediately after a `(check-sat)` that returned `sat`, the solver must output a single balanced S-expression defining an interpretation for every declared constant and uninterpreted function appearing in the active assertions:

```smt2
(
  (define-fun x () Real (/ 3 2))
  (define-fun y () Real (- (/ 1 4)))
  (define-fun n () Int (- 7))
  (define-fun b () Bool true)
  (define-fun a () U (as @U!0 U))
  (define-fun arr () (Array Int Int)
    (store (store ((as const (Array Int Int)) 0) 2 7) 4 5))
  (define-fun f ((x!0 Real)) Real
    (ite (= x!0 (/ 3 2)) 5
    (ite (= x!0 0) 1
      0)))
)
```

### Model Value Rules
1. **Top-level wrapper:** Either SMT-LIB 2.6 `( (define-fun ...) ... )` (preferred) or legacy `(model (define-fun ...) ...)`. Both are accepted by `score.py`.
2. **`Bool` values:** `true` or `false`.
3. **`Real` values:** Any ground rational expression built from numerals, decimals, unary `-`, and constant division `/`, e.g.:
   - `0`, `5`, `0.5`
   - `(- 5)`, `(- 0.25)`
   - `(/ 3 2)`, `(- (/ 3 2))`, `(/ (- 3) 2)`
4. **`Int` values:** Any ground exact integer expression built from numerals and unary `-`, e.g. `0`, `42`, `(- 7)`. Returning a non-integer rational (e.g., `(/ 1 2)`) for an `Int`-sorted constant or function is **unsound** and rejected by `score.py`.
5. **Array `(Array I E)` values:** An almost-constant extensional array built from a constant base array and zero or more nested `store` updates:
   - Base constant array: `((as const (Array I E)) <default_value>)`
   - Updated array: `(store <array_expr> <index_expr> <value_expr>)`
   - Nested arrays (e.g. `(Array Int (Array Int Int))`) compose recursively using the same form.
   - Two array values are compared **extensionally** by `score.py`: for infinite index sorts (`Int`, `Real`, `U`, nested arrays), they are equal iff their default values are equal and their canonical non-default override maps are identical; for finite index sort `Bool`, they are equal iff they agree on both `true` and `false`. (For reference oracle compatibility, `score.py` also accepts Z3's `(_ as-array <fn>)` helper form.)
6. **Uninterpreted sort `U` values:** Abstract domain constants such as `(as @U!0 U)`, `U!val!0`, `@U_0`, etc. Within any uninterpreted sort `U`, two distinct constant names denote **distinct** domain elements, and identical names denote the **same** element.
7. **Uninterpreted functions (`arity >= 1`):**
   - `(define-fun f ((p1 S1) ... (pk Sk)) R <body>)` (where `Si` and `R` may be simple sorts or compound `(Array I E)` sorts).
   - `<body>` is a term over parameters `p1 .. pk`, constants, `ite`, `=`, `distinct`, Boolean connectives, `LRA`/`LIA` ops (`+`, `-`, `*`, `/`, `div`, `mod`, comparisons), `Array` ops (`select`, `store`, `as const`), and `let`.
   - Typically a nested `ite` lookup table mapping each active tuple of argument values to its output value, with a default fallback value.
   - The function must be **well-defined** (deterministic: equal argument tuples must map to equal outputs — guaranteed automatically by any functional `ite` expression).
8. **Witness verification:** `score.py` includes an **independent AST evaluator** (using Python's exact `fractions.Fraction`, exact Euclidean `div`/`mod`, and extensional `ArrayVal`) that parses the solver's `(get-model)` output and evaluates **every currently active `(assert ...)`** in the problem. Every assertion must evaluate to `true` and every `Int`/`Array`/`Bool`/`Real` value must conform to its declared sort. If any assertion evaluates to `false`, if a referenced symbol is missing, or if the model S-expression is malformed, the problem is marked **unsound**.

---

## 7. Benchmark Tiers & Scoring

The benchmark suite (`suite.json` + `suite/*.smt2`) contains **390 deterministic problems** across 9 tiers, every one verified against Z3 (`5.5.0`):

| Tier | Name | Count | Logic | Focus |
| --- | --- | ---: | --- | --- |
| **T1** | Pure Boolean / CDCL | 45 | `QF_UFLRA` | Pigeonhole, random 3-SAT near phase transition, Tseitin/XOR parity, `=>`/`ite`/`distinct` over `Bool`, `let`-DAG formulas |
| **T2** | `QF_UF` (Congruence Closure) | 55 | `QF_UFLRA` | Deep nested congruence chains, multi-argument functions, diamond equalities, `distinct` refutations, Bool-valued predicates, `ite` over uninterpreted sorts |
| **T3** | `QF_LRA` (Exact Dual Simplex) | 60 | `QF_UFLRA` | Exact large-denominator rationals, strict `<` vs `<=` $\delta$-infinitesimals, tight systems, cycling-prone polytopes, chainable comparisons, `ite` over `Real`, Boolean+LRA DPLL(T) |
| **T4** | `QF_UFLRA` (Nelson-Oppen Basics) | 60 | `QF_UFLRA` | `x <= y ∧ y <= x ∧ f(x) != f(y)`, linear-system entailed equalities into UF, UF equalities into strict LRA inequalities, multi-round theory propagation, disjunctive interface splits, mixed-sort functions |
| **T5** | Incremental `push`/`pop` + `(get-model)` | 40 | `QF_UFLRA` | Multi-frame `push`/`pop`/`reset` sequences with alternating `sat`/`unsat`, scope shadowing, and `(get-model)` witness checks |
| **T6** | Hard Nelson-Oppen Combination | 30 | `QF_UFLRA` | 4–8 round LRA $\leftrightarrow$ UF ping-pong chains, Farkas/polytope-face entailed equalities, Ackermann-resistant coupled recurrences, MBTC disequality splitting & collision cascades, cross-sort `U <-> Real <-> Bool` cycles |
| **T7** | `QF_UFLIA` (Linear Integer Arithmetic + UF) | 40 | `QF_UFLIA` | Integer gaps, Chvátal-Gomory cuts, branch-and-bound & Frobenius coin problems, GCD-infeasible Diophantine equations, Euclidean `div`/`mod` & CRT, non-convexity + UF, graph coloring, N-Queens, arbitrary-precision `BigInt` |
| **T8** | `QF_AUFLIA` (Arrays + UF + LIA) | 35 | `QF_AUFLIA` | Read-Over-Write (ROW1/ROW2 & disjunctive splits), chained stores, extensionality (`store(a,i,a[i])=a`, commuting stores, finite `Bool`-index extensionality), 2D nested arrays, arrays + LIA/mod/non-convexity, array-valued and array-argument UF |
| **T9** | Hard Incremental Multi-Theory | 25 | Mixed | Multi-frame `push`/`pop`/`reset` + `(get-model)` across `QF_UFLIA` (cuts/B&B/CRT/non-convexity), `QF_AUFLIA` (ROW/extensionality/2D arrays/sort redeclaration), deep `QF_UFLRA` NO, and cross-logic `(reset)` sequences |

### Scoring Rules (`score.py`)
- **Hard per-problem timeout:** `500ms` (configurable via `--timeout-ms`).
- **Pass:** Every `(check-sat)` output matches the frozen Z3 golden verdict (`sat`/`unsat`), **and** every `(get-model)` output passes independent exact-rational AST verification against all currently active assertions.
- **Unsound (`unsound` counter):**
  - Returning `sat` on an `unsat` check-sat, or `unsat` on a `sat` check-sat.
  - Returning a `(get-model)` that fails AST verification (falsifies an active assertion, omits a referenced symbol, or is malformed).
- **Incomplete / Timeout / Crash:** Returning `unknown`, timing out, or exiting non-zero fails the problem but does **not** increment `unsound`.
- **Summary line:**
  ```
  SMT_SCORE passed=X/Y (Z.Z%) unsound=U timeout=T error=E unknown=K elapsed=S.Ss
  ```

---

## 8. Recommended Architecture (Informative)

A clean Rust implementation is typically ~1,800–2,800 LOC structured into modular components:
1. **Lexer, Parser & Hash-Consed AST (`ast.rs`, `parser.rs`):** S-expression reader, compound `(Array I E)` sorts, `let` expansion, sort checking, chainable/n-ary operator desugaring, and term interning.
2. **Tseitin CNF & CDCL SAT Core (`sat.rs`):** 2-watched literals, VSIDS/phase-saving decision heuristic, 1-UIP conflict analysis, non-chronological backjumping, assumption literals or level-tagged clauses for `push`/`pop`.
3. **Congruence Closure with Explanations (`uf.rs`):** E-graph / union-find with signature table, parent use-lists, proof forest for minimal conflict explanations, and undo stack for backtracking and `push`/`pop`.
4. **Exact Rational Dual Simplex + LIA (`lra.rs`, `lia.rs`):** `BigRational` tableau with $\delta$-infinitesimal pairs $(r, k)$ for strict `<`/`>`, Bland's rule to prevent cycling, bound tightening, theory conflict extraction, backtrackable bound stack, plus branch-and-bound / Gomory cuts / GCD checks / Euclidean `div`-`mod` linearization for `Int`.
5. **Extensional Array Theory (`arrays.rs`):** Lazy Read-Over-Write (ROW1/ROW2) lemma instantiation over `select`/`store` terms, weak-equivalence / extensionality witness introduction for array disequalities (plus finite `Bool`-index expansion), and extensional `((as const ...) ...)` + `store` model extraction.
6. **DPLL(T) + Model-Based Theory Combination (`solver.rs`):** Interface equality propagation and disequality splitting across `UF`, `LRA`/`LIA`, and `Arrays` (handling non-convexity of `LIA` and finite `Bool` domains), plus full `(get-model)` synthesis.
7. **CLI Driver (`main.rs`):** Command loop supporting `push`/`pop`/`reset`/`exit` and `(get-model)` formatting.
