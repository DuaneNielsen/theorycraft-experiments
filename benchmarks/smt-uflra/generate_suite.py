#!/usr/bin/env python3
"""Deterministic generator and Z3 verifier for the SMT-LIB2 QF_UFLRA benchmark suite.

Generates 260 tiered .smt2 problems across T1..T5, runs the local Z3 binary on every
problem to verify ground-truth sat/unsat verdicts and speed (<100ms), and writes:
  - suite/<tier>/<id>.smt2
  - suite.json
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SUITE_DIR = ROOT / "suite"
SUITE_JSON = ROOT / "suite.json"
Z3_BIN = ROOT / ".venv" / "bin" / "z3"


@dataclass
class Problem:
    id: str
    tier: str
    category: str
    smt2: str
    description: str


def fmt_rat(num: int, den: int = 1) -> str:
    if den == 1:
        return f"(- {abs(num)})" if num < 0 else str(num)
    if num < 0:
        return f"(- (/ {abs(num)} {den}))"
    return f"(/ {num} {den})"


# ---------------------------------------------------------------------------
# T1: Pure Boolean / CDCL (45 problems)
# ---------------------------------------------------------------------------

def gen_t1() -> list[Problem]:
    probs: list[Problem] = []
    rng = random.Random(1001)

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t1_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T1_BOOL", cat, body.strip() + "\n", desc))

    # 1. Pigeonhole principle: PHP(p, h)
    for p, h, with_model in [(3, 2, False), (4, 3, False), (5, 4, False), (3, 3, True), (4, 4, True)]:
        lines = ["(set-logic QF_UFLRA)"]
        for i in range(p):
            for j in range(h):
                lines.append(f"(declare-const p_{i}_{j} Bool)")
        # Each pigeon in at least one hole
        for i in range(p):
            lits = " ".join(f"p_{i}_{j}" for j in range(h))
            lines.append(f"(assert (or {lits}))")
        # At most one pigeon per hole
        for j in range(h):
            for i1 in range(p):
                for i2 in range(i1 + 1, p):
                    lines.append(f"(assert (or (not p_{i1}_{j}) (not p_{i2}_{j})))")
        lines.append("(check-sat)")
        if with_model:
            lines.append("(get-model)")
        lines.append("(exit)")
        add(f"php_{p}_{h}", "pigeonhole", "\n".join(lines), f"Pigeonhole principle {p} pigeons, {h} holes")

    # 2. Random 3-SAT near phase transition (16 problems)
    configs = [
        (12, 46, True), (12, 54, False), (14, 54, True), (14, 62, False),
        (16, 62, True), (16, 72, False), (18, 70, True), (18, 82, False),
        (20, 78, True), (20, 92, False), (22, 86, True), (22, 100, False),
        (15, 64, False), (15, 60, True), (17, 74, False), (19, 80, True),
    ]
    for idx, (n, m, ask_model) in enumerate(configs):
        lines = ["(set-logic QF_UFLRA)"]
        for i in range(n):
            lines.append(f"(declare-const b{i} Bool)")
        for _ in range(m):
            vs = rng.sample(range(n), 3)
            lits = [f"(not b{v})" if rng.random() < 0.5 else f"b{v}" for v in vs]
            lines.append(f"(assert (or {' '.join(lits)}))")
        lines.append("(check-sat)")
        if ask_model:
            # We'll only keep get-model if Z3 says sat; handled in build_and_verify
            lines.append("__MAYBE_GET_MODEL__")
        lines.append("(exit)")
        add(f"3sat_{idx+1:02d}", "random_3sat", "\n".join(lines), f"Random 3-SAT n={n} m={m}")

    # 3. XOR parity chains & contradictions (8 problems)
    for k in [4, 6, 8, 10]:
        for contradict in [False, True]:
            lines = ["(set-logic QF_UFLRA)"]
            for i in range(k):
                lines.append(f"(declare-const x{i} Bool)")
            # Chain x0 xor x1 = true, x1 xor x2 = true, ..., closing loop
            for i in range(k - 1):
                lines.append(f"(assert (xor x{i} x{i+1}))")
            # For even k, x0 and x_{k-1} have opposite parity (k-1 is odd)
            # So (xor x0 x_{k-1}) is implied; (not (xor x0 x_{k-1})) is unsat!
            if contradict:
                lines.append(f"(assert (not (xor x0 x{k-1})))")
            else:
                lines.append(f"(assert (xor x0 x{k-1}))")
                lines.append(f"(assert (xor x0 x1 x2))")
            lines.append("(check-sat)")
            if not contradict:
                lines.append("(get-model)")
            lines.append("(exit)")
            tag = "unsat" if contradict else "sat"
            add(f"xor_chain_{k}_{tag}", "xor_parity", "\n".join(lines), f"XOR parity cycle len={k} ({tag})")

    # 4. Operator semantics: right-assoc =>, left-assoc xor, chainable =, distinct on Bool, ite on Bool (8 problems)
    op_cases = [
        ("impl_rassoc_sat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const a Bool)
(declare-const b Bool)
(declare-const c Bool)
; (=> a b c) is right-associative: (=> a (=> b c))
; When a=false, b=true, c=false: right-assoc is TRUE, left-assoc ((a=>b)=>c) is FALSE!
(assert (not a))
(assert b)
(assert (not c))
(assert (=> a b c))
(check-sat)
(get-model)
(exit)
""", "Right-associativity of =>"),
        ("impl_rassoc_unsat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const a Bool)
(declare-const b Bool)
(declare-const c Bool)
(assert (not a))
(assert b)
(assert (not c))
(assert (not (=> a b c)))
(check-sat)
(exit)
""", "Right-associativity of => negation unsat"),
        ("bool_distinct_3_unsat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const a Bool)
(declare-const b Bool)
(declare-const c Bool)
(assert (distinct a b c))
(check-sat)
(exit)
""", "3-way distinct on Bool is unsat"),
        ("bool_distinct_2_sat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const a Bool)
(declare-const b Bool)
(assert (distinct a b))
(assert a)
(check-sat)
(get-model)
(exit)
""", "2-way distinct on Bool is sat"),
        ("bool_chain_eq", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const a Bool)
(declare-const b Bool)
(declare-const c Bool)
(declare-const d Bool)
(assert (= a b c d))
(assert (or a (not d)))
(assert (not b))
(assert d)
(check-sat)
(exit)
""", "Chainable = on Bool"),
        ("bool_ite_nested_sat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const c1 Bool)
(declare-const c2 Bool)
(declare-const a Bool)
(declare-const b Bool)
(assert (ite c1 (ite c2 a (not b)) (ite (not c2) (and a b) false)))
(assert (not c1))
(check-sat)
(get-model)
(exit)
""", "Nested ite on Bool (sat)"),
        ("bool_ite_nested_unsat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const c1 Bool)
(declare-const c2 Bool)
(declare-const a Bool)
(declare-const b Bool)
(assert (= (ite c1 a b) (not (ite c1 a b))))
(check-sat)
(exit)
""", "Contradictory ite on Bool"),
        ("bool_nary_xor_sat", "operator_semantics", """
(set-logic QF_UFLRA)
(declare-const a Bool)
(declare-const b Bool)
(declare-const c Bool)
(declare-const d Bool)
(declare-const e Bool)
(assert (xor a b c d e))
(assert (not (xor a b c)))
(assert (= d e))
(check-sat)
(exit)
""", "N-ary xor parity contradiction"),
    ]
    for suf, cat, smt, desc in op_cases:
        add(suf, cat, smt, desc)

    # 5. Deep shared let-DAG formulas + parallel let shadowing (8 problems)
    for depth in [12, 18, 24]:
        for contradict in [False, True]:
            lines = ["(set-logic QF_UFLRA)", "(declare-const p Bool)", "(declare-const q Bool)"]
            expr = "(xor p q)"
            # Build nested let where each v_i references v_{i-1} twice (exponential without DAG sharing!)
            open_lets = []
            open_lets.append("(let ((v0 (xor p q)))")
            for i in range(1, depth):
                open_lets.append(f"(let ((v{i} (ite v{i-1} (not v{i-1}) (or v{i-1} p))))")
            body = f"(= v{depth-1} (not v{depth-1}))" if contradict else f"v{depth-1}"
            full = " ".join(open_lets) + f" {body}" + ")" * depth
            lines.append(f"(assert {full})")
            lines.append("(check-sat)")
            if not contradict:
                lines.append("(get-model)")
            lines.append("(exit)")
            tag = "unsat" if contradict else "sat"
            add(f"let_dag_{depth}_{tag}", "let_dag", "\n".join(lines), f"Shared let-DAG depth={depth} ({tag})")

    # Parallel let shadowing traps (2 problems)
    add("let_parallel_sat", "let_dag", """
(set-logic QF_UFLRA)
(declare-const x Bool)
(declare-const y Bool)
(assert x)
(assert (not y))
; Parallel let: inner y binds to OUTER x (true), inner x binds to OUTER y (false)
(assert (let ((x y) (y x)) (and (not x) y)))
(check-sat)
(get-model)
(exit)
""", "Parallel let binding semantics (sat)")

    add("let_parallel_unsat", "let_dag", """
(set-logic QF_UFLRA)
(declare-const x Bool)
(declare-const y Bool)
(assert x)
(assert (not y))
; If someone implements sequential let* instead of parallel let, y would become false!
(assert (let ((x y) (y x)) (not y)))
(check-sat)
(exit)
""", "Parallel let binding semantics (unsat)")

    assert len(probs) == 45, f"Expected 45 T1 problems, got {len(probs)}"
    return probs


# ---------------------------------------------------------------------------
# T2: QF_UF — Congruence Closure (55 problems)
# ---------------------------------------------------------------------------

def gen_t2() -> list[Problem]:
    probs: list[Problem] = []
    rng = random.Random(2002)

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t2_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T2_UF", cat, body.strip() + "\n", desc))

    # 1. Deep congruence chains (10 problems)
    for depth in [3, 5, 7, 10, 14]:
        for contradict in [True, False]:
            lines = [
                "(set-logic QF_UFLRA)",
                "(declare-sort U 0)",
                "(declare-const a U)",
                "(declare-const b U)",
                "(declare-fun f (U) U)",
                "(assert (= a b))",
            ]
            fa, fb = "a", "b"
            for _ in range(depth):
                fa = f"(f {fa})"
                fb = f"(f {fb})"
            if contradict:
                lines.append(f"(assert (distinct {fa} {fb}))")
            else:
                lines.append(f"(assert (= {fa} {fb}))")
                lines.append(f"(assert (distinct a (f a)))")
            lines.append("(check-sat)")
            if not contradict and depth <= 7:
                lines.append("(get-model)")
            lines.append("(exit)")
            tag = "unsat" if contradict else "sat"
            add(f"cong_chain_{depth}_{tag}", "congruence_chain", "\n".join(lines), f"Congruence chain depth={depth} ({tag})")

    # 2. Multi-argument congruence & cycles (10 problems)
    multi_cases = [
        ("f3_eq_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun f (U) U)
(assert (= (f (f (f a))) a))
(assert (= (f (f (f (f (f a))))) a))
(assert (distinct (f a) a))
(check-sat)
(exit)
""", "gcd(3,5)=1 cycle forces f(a)=a (unsat)"),
        ("f4_f6_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U)
(declare-fun f (U) U)
(assert (= (f (f (f (f a)))) a))
(assert (= (f (f (f (f (f (f a)))))) a))
(assert (distinct (f a) a))
(check-sat)
(get-model)
(exit)
""", "gcd(4,6)=2 cycle allows f(a)!=a (sat)"),
        ("f4_f6_f2_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U)
(declare-fun f (U) U)
(assert (= (f (f (f (f a)))) a))
(assert (= (f (f (f (f (f (f a)))))) a))
(assert (distinct (f (f a)) a))
(check-sat)
(exit)
""", "gcd(4,6)=2 forces f(f(a))=a (unsat)"),
        ("binary_cong_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U) (declare-const d U)
(declare-fun g (U U) U)
(assert (= a b))
(assert (= c d))
(assert (distinct (g a c) (g b d)))
(check-sat)
(exit)
""", "Binary function congruence (unsat)"),
        ("ternary_nested_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U) (declare-const d U)
(declare-fun h (U U U) U)
(declare-fun f (U) U)
(assert (= (f a) b))
(assert (= (f b) c))
(assert (= a b))
(assert (= d c))
(assert (distinct (h a b c) (h b c d)))
(check-sat)
(exit)
""", "Ternary nested congruence (unsat)"),
        ("ternary_nested_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U) (declare-const d U)
(declare-fun h (U U U) U)
(declare-fun f (U) U)
(assert (= (f a) b))
(assert (= (f b) c))
(assert (= d c))
(assert (distinct (h a b c) (h b c d)))
(check-sat)
(get-model)
(exit)
""", "Ternary nested without a=b (sat)"),
        ("diamond_chain_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const x0 U) (declare-const x1 U) (declare-const x2 U) (declare-const x3 U)
(declare-const y0 U) (declare-const y1 U) (declare-const y2 U) (declare-const y3 U)
(declare-fun f (U) U) (declare-fun g (U) U)
(assert (= x0 y0))
(assert (= (f x0) x1)) (assert (= (f y0) y1))
(assert (= (g x1) x2)) (assert (= (g y1) y2))
(assert (= (f x2) x3)) (assert (= (f y2) y3))
(assert (distinct x3 y3))
(check-sat)
(exit)
""", "Diamond congruence chain (unsat)"),
        ("trans_sym_chain_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U) (declare-const d U) (declare-const e U)
(assert (= b a))
(assert (= c b))
(assert (= c d))
(assert (= e d))
(assert (distinct a e))
(check-sat)
(exit)
""", "Equality transitivity & symmetry (unsat)"),
        ("comm_non_assumed_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun g (U U) U)
(assert (distinct (g a b) (g b a)))
(check-sat)
(get-model)
(exit)
""", "Uninterpreted binary function is not commutative (sat)"),
        ("comm_forced_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun g (U U) U)
(assert (= a b))
(assert (distinct (g a b) (g b a)))
(check-sat)
(exit)
""", "Binary function with equal args (unsat)"),
    ]
    for suf, smt, desc in multi_cases:
        add(suf, "multi_arg_uf", smt, desc)

    # 3. Disjunctive UF (CDCL + Congruence Closure backtracking) (15 problems)
    for idx in range(15):
        n = 5 + (idx % 4)
        lines = ["(set-logic QF_UFLRA)", "(declare-sort U 0)"]
        for i in range(n):
            lines.append(f"(declare-const u{i} U)")
        lines.append("(declare-fun f (U) U)")
        lines.append("(declare-fun g (U U) U)")
        if idx % 2 == 0:
            # Unsat disjunctive diamond: every path merges u0 and u_{n-1}
            for i in range(n - 1):
                lines.append(f"(assert (or (= u{i} u{i+1}) (= (f u{i}) (f u{i+1}))))")
            # Force f-images equal at each step => f(u0) = f(u_{n-1})
            lines.append(f"(assert (distinct (f u0) (f u{n-1})))")
            desc = f"Disjunctive congruence diamond n={n} (unsat)"
        else:
            # Sat disjunctive with distinct constraints
            for i in range(n - 1):
                lines.append(f"(assert (or (= u{i} u{i+1}) (distinct (f u{i}) (f u{i+1}))))")
            lines.append(f"(assert (distinct u0 u{n-1}))")
            lines.append(f"(assert (= (g u0 u1) (g u{n-1} u1)))")
            desc = f"Disjunctive UF with distinct n={n} (sat)"
        lines.append("(check-sat)")
        if idx % 2 == 1 and idx < 10:
            lines.append("(get-model)")
        lines.append("(exit)")
        add(f"disj_uf_{idx+1:02d}", "disjunctive_uf", "\n".join(lines), desc)

    # 4. Mixed-sort UF (Bool <-> U, multiple sorts U/V, ite over U) (12 problems)
    mixed_cases = [
        ("bool_arg_pigeonhole_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-fun f (Bool) U)
(declare-const a Bool) (declare-const b Bool) (declare-const c Bool)
(assert (distinct (f a) (f b) (f c)))
(check-sat)
(exit)
""", "Bool domain has cardinality 2 => 3 distinct f(Bool) is unsat"),
        ("bool_arg_2_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-fun f (Bool) U)
(declare-const a Bool) (declare-const b Bool)
(assert (distinct (f a) (f b)))
(check-sat)
(get-model)
(exit)
""", "2 distinct f(Bool) values is sat"),
        ("pred_congruence_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-fun p (U) Bool)
(declare-const a U) (declare-const b U)
(assert (= a b))
(assert (p a))
(assert (not (p b)))
(check-sat)
(exit)
""", "Predicate congruence (unsat)"),
        ("pred_congruence_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-fun p (U) Bool)
(declare-const a U) (declare-const b U)
(assert (p a))
(assert (not (p b)))
(check-sat)
(get-model)
(exit)
""", "Predicate forces a != b (sat)"),
        ("ite_u_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const c Bool)
(declare-const a U) (declare-const b U)
(declare-fun f (U) U)
(assert (= (f a) (f b)))
(assert (distinct (f (ite c a b)) (f a)))
(check-sat)
(exit)
""", "ite over U with equal f-images (unsat)"),
        ("ite_u_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const c Bool)
(declare-const a U) (declare-const b U)
(declare-fun f (U) U)
(assert (distinct (f (ite c a b)) (f a)))
(assert (distinct (f a) (f b)))
(check-sat)
(get-model)
(exit)
""", "ite over U selects b when c=false (sat)"),
        ("two_sorts_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-sort V 0)
(declare-fun h (U) V)
(declare-fun k (V) U)
(declare-const u1 U) (declare-const u2 U)
(assert (= u1 u2))
(assert (distinct (k (h u1)) (k (h u2))))
(check-sat)
(exit)
""", "Cross-sort congruence U -> V -> U (unsat)"),
        ("two_sorts_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-sort V 0)
(declare-fun h (U) V)
(declare-fun k (V) U)
(declare-const u1 U) (declare-const u2 U)
(declare-const v1 V)
(assert (= (h u1) v1))
(assert (= (k v1) u2))
(assert (distinct u1 u2))
(check-sat)
(get-model)
(exit)
""", "Cross-sort U <-> V (sat)"),
        ("quoted_syms_sat", """
(set-logic QF_UFLRA)
(declare-sort |My Sort| 0)
(declare-const |elem 1| |My Sort|)
(declare-const |elem 2| |My Sort|)
(declare-fun |fn+1| (|My Sort|) |My Sort|)
(assert (distinct (|fn+1| |elem 1|) (|fn+1| |elem 2|)))
(check-sat)
(get-model)
(exit)
""", "Quoted symbols in UF"),
        ("quoted_syms_unsat", """
(set-logic QF_UFLRA)
(declare-sort |My Sort| 0)
(declare-const |elem 1| |My Sort|)
(declare-const |elem 2| |My Sort|)
(declare-fun |fn+1| (|My Sort|) |My Sort|)
(assert (= |elem 1| |elem 2|))
(assert (distinct (|fn+1| |elem 1|) (|fn+1| |elem 2|)))
(check-sat)
(exit)
""", "Quoted symbols congruence (unsat)"),
        ("distinct_5_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U) (declare-const d U) (declare-const e U)
(assert (distinct a b c d e))
(check-sat)
(get-model)
(exit)
""", "5-way distinct on U (sat)"),
        ("distinct_5_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U) (declare-const d U) (declare-const e U)
(assert (distinct a b c d e))
(assert (or (= a c) (= b d)))
(check-sat)
(exit)
""", "5-way distinct contradicted by disjunction (unsat)"),
    ]
    for suf, smt, desc in mixed_cases:
        add(suf, "mixed_sort_uf", smt, desc)

    # 5. Random UF equivalence-graph benchmarks (8 problems)
    for idx in range(8):
        n = 8
        lines = ["(set-logic QF_UFLRA)", "(declare-sort U 0)"]
        for i in range(n):
            lines.append(f"(declare-const a{i} U)")
        lines.append("(declare-fun f (U) U)")
        lines.append("(declare-fun g (U U) U)")
        for _ in range(10):
            i, j = rng.sample(range(n), 2)
            k, l = rng.sample(range(n), 2)
            if rng.random() < 0.5:
                lines.append(f"(assert (or (= a{i} a{j}) (= (f a{k}) a{l})))")
            else:
                lines.append(f"(assert (or (distinct a{i} a{j}) (= (g a{k} a{l}) a{i})))")
        lines.append("(assert (distinct (f a0) (f a1)))")
        lines.append("(check-sat)")
        lines.append("__MAYBE_GET_MODEL__")
        lines.append("(exit)")
        add(f"rand_uf_{idx+1:02d}", "random_uf", "\n".join(lines), f"Random disjunctive UF #{idx+1}")

    assert len(probs) == 55, f"Expected 55 T2 problems, got {len(probs)}"
    return probs


# ---------------------------------------------------------------------------
# T3: QF_LRA — Exact Rational Dual Simplex + Strict < (60 problems)
# ---------------------------------------------------------------------------

def gen_t3() -> list[Problem]:
    probs: list[Problem] = []
    rng = random.Random(3003)

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t3_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T3_LRA", cat, body.strip() + "\n", desc))

    # 1. Exact rational precision traps that break f64 (10 problems)
    exact_cases = [
        ("dec_01_02_03_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= x (+ 0.1 0.2)))
(assert (distinct x 0.3))
(check-sat)
(exit)
""", "Exact decimal 0.1 + 0.2 = 0.3 (unsat if distinct)"),
        ("dec_01_02_03_sat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= x (+ 0.1 0.2)))
(assert (= x 0.3))
(check-sat)
(get-model)
(exit)
""", "Exact decimal 0.1 + 0.2 = 0.3 (sat)"),
        ("tiny_gap_sat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (> x 1))
(assert (< x (/ 100000000000000000001 100000000000000000000)))
(check-sat)
(get-model)
(exit)
""", "Open interval of width 1e-20 (breaks f64, sat in Q)"),
        ("tiny_gap_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (>= x (/ 100000000000000000001 100000000000000000000)))
(assert (<= x 1))
(check-sat)
(exit)
""", "1 + 1e-20 <= x <= 1 (breaks f64, unsat in Q)"),
        ("big_denom_system_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= (+ (* 999999999999999999 x) y) 1))
(assert (= (+ (* 1000000000000000000 x) y) 2))
(check-sat)
(get-model)
(exit)
""", "Ill-conditioned 2x2 system (exact x=1, y=2-1e18)"),
        ("big_denom_system_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= (+ (* 999999999999999999 x) y) 1))
(assert (= (+ (* 1000000000000000000 x) y) 2))
(assert (distinct x 1))
(check-sat)
(exit)
""", "Ill-conditioned 2x2 system forces x=1 (unsat)"),
        ("exact_third_sat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= (* 3 x) 1))
(assert (= x (/ 1 3)))
(check-sat)
(get-model)
(exit)
""", "Exact 1/3 equality (sat)"),
        ("exact_third_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= (* 3 x) 1))
(assert (< x (/ 1 3)))
(check-sat)
(exit)
""", "3x = 1 and x < 1/3 (unsat)"),
        ("neg_div_ops_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= (- x y 2) (/ (- 3) 4)))
(assert (= (/ x (- 2)) (- (/ 1 8))))
(check-sat)
(get-model)
(exit)
""", "Left-assoc subtraction and negative scalar division (sat)"),
        ("neg_div_ops_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= (- 10 3 2) x))
(assert (distinct x 5))
(check-sat)
(exit)
""", "Left-assoc (- 10 3 2) = 5, not 9 (unsat)"),
    ]
    for suf, smt, desc in exact_cases:
        add(suf, "exact_rational", smt, desc)

    # 2. Strict < / > delta-infinitesimals (14 problems)
    strict_cases = [
        ("strict_squeeze_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (< x y))
(assert (<= y x))
(check-sat)
(exit)
""", "x < y and y <= x (unsat)"),
        ("strict_cycle_3_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(assert (<= x y))
(assert (<= y z))
(assert (< z x))
(check-sat)
(exit)
""", "3-var strict cycle (unsat)"),
        ("strict_open_triangle_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (> x 0))
(assert (> y 0))
(assert (< (+ x y) 1))
(check-sat)
(get-model)
(exit)
""", "Open triangle x>0, y>0, x+y<1 (sat)"),
        ("strict_boundary_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (>= x (/ 1 2)))
(assert (>= y (/ 1 2)))
(assert (< (+ x y) 1))
(check-sat)
(exit)
""", "x>=1/2, y>=1/2, x+y<1 (unsat)"),
        ("strict_boundary_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (>= x (/ 1 2)))
(assert (>= y (/ 1 2)))
(assert (<= (+ x y) 1))
(check-sat)
(get-model)
(exit)
""", "x>=1/2, y>=1/2, x+y<=1 (sat at 1/2, 1/2)"),
        ("strict_dense_chain_sat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real)
(assert (< 0 a b c d (/ 1 1000)))
(check-sat)
(get-model)
(exit)
""", "Chainable strict 0 < a < b < c < d < 1/1000 (sat)"),
        ("strict_chain_unsat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real)
(assert (< a b c a))
(check-sat)
(exit)
""", "Chainable strict a < b < c < a (unsat)"),
        ("strict_not_le_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (not (<= x y)))
(assert (not (<= y 0)))
(assert (< x 1))
(check-sat)
(get-model)
(exit)
""", "Negated <= becomes strict > (sat)"),
        ("strict_not_le_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (not (< x y)))
(assert (not (>= x y)))
(check-sat)
(exit)
""", "not(x<y) and not(x>=y) (unsat)"),
        ("strict_farkas_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(assert (< (+ x y) 3))
(assert (>= (+ x z) 2))
(assert (>= (- y z) 1))
(check-sat)
(exit)
""", "Farkas strict linear combination contradiction (unsat)"),
        ("strict_farkas_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(assert (< (+ x y) 3))
(assert (>= (+ x z) 2))
(assert (> (- y z) (/ 9 10)))
(check-sat)
(get-model)
(exit)
""", "Feasible strict linear combination (sat)"),
        ("strict_diseq_split_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (<= x y))
(assert (distinct x y))
(assert (< y 1))
(assert (> x 0))
(check-sat)
(get-model)
(exit)
""", "x <= y and x != y forces strict x < y (sat)"),
        ("strict_diseq_split_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (<= x y))
(assert (<= y x))
(assert (distinct x y))
(check-sat)
(exit)
""", "x <= y, y <= x, x != y (unsat)"),
        ("strict_3var_simplex_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(assert (< (+ (* 2 x) (* 3 y) (- z)) 5))
(assert (> (+ x (* 2 y) z) 4))
(assert (< (- x y) 0))
(assert (> z 0))
(check-sat)
(get-model)
(exit)
""", "3-var strict inequalities (sat)"),
    ]
    for suf, smt, desc in strict_cases:
        add(suf, "strict_delta", smt, desc)

    # 3. Multi-variable simplex polytopes & degenerate cycling-prone systems (16 problems)
    # Beale's classic LP cycling polytope (adapted to feasibility)
    add("beale_feasible", "simplex_polytope", """
(set-logic QF_UFLRA)
(declare-const x1 Real) (declare-const x2 Real) (declare-const x3 Real) (declare-const x4 Real)
(assert (>= x1 0)) (assert (>= x2 0)) (assert (>= x3 0)) (assert (>= x4 0))
(assert (<= (+ (* (/ 1 4) x1) (* (- 8) x2) (- x3) (* 9 x4)) 0))
(assert (<= (+ (* (/ 1 2) x1) (* (- 12) x2) (* (- (/ 1 2)) x3) (* 3 x4)) 0))
(assert (<= x3 1))
(assert (> (+ (* (/ 3 4) x1) (* (- 20) x2) (* (/ 1 2) x3) (* (- 6) x4)) 0))
(check-sat)
(get-model)
(exit)
""", "Beale degenerate LP cycling test (sat)")

    add("beale_infeasible", "simplex_polytope", """
(set-logic QF_UFLRA)
(declare-const x1 Real) (declare-const x2 Real) (declare-const x3 Real) (declare-const x4 Real)
(assert (>= x1 0)) (assert (>= x2 0)) (assert (>= x3 0)) (assert (>= x4 0))
(assert (<= (+ (* (/ 1 4) x1) (* (- 8) x2) (- x3) (* 9 x4)) 0))
(assert (<= (+ (* (/ 1 2) x1) (* (- 12) x2) (* (- (/ 1 2)) x3) (* 3 x4)) 0))
(assert (<= x3 1))
(assert (> (+ (* (/ 3 4) x1) (* (- 20) x2) (* (/ 1 2) x3) (* (- 6) x4)) (/ 5 4)))
(check-sat)
(exit)
""", "Beale degenerate LP above optimum 5/4 (unsat)")

    for idx in range(14):
        n = 4 + (idx % 4)  # 4..7 vars
        m = n + 4
        lines = ["(set-logic QF_UFLRA)"]
        for i in range(n):
            lines.append(f"(declare-const x{i} Real)")
        # Pick a witness point so half are guaranteed feasible and half perturbed infeasible
        witness = [rng.randint(-5, 5) for _ in range(n)]
        make_unsat = (idx % 2 == 1)
        sum_coeffs = [0] * n
        sum_rhs = 0
        for r in range(m - 1):
            coeffs = [rng.randint(-4, 4) for _ in range(n)]
            if all(c == 0 for c in coeffs):
                coeffs[0] = 1
            val = sum(c * w for c, w in zip(coeffs, witness))
            slack = rng.randint(0, 3) if not make_unsat else 0
            rhs = val + slack
            terms = " ".join(f"(* {fmt_rat(c)} x{i})" for i, c in enumerate(coeffs) if c != 0)
            op = "<=" if (r % 3 != 0 or make_unsat) else "<"
            if op == "<" and slack == 0:
                rhs += 1
            lines.append(f"(assert ({op} (+ {terms}) {fmt_rat(rhs)}))")
            if r < 3:
                for i in range(n):
                    sum_coeffs[i] += coeffs[i]
                sum_rhs += rhs
        if make_unsat:
            # Add a Farkas-contradictory constraint: sum of first 3 rows > sum_rhs
            if all(c == 0 for c in sum_coeffs):
                lines.append("(assert (< x0 x0))")
            else:
                terms = " ".join(f"(* {fmt_rat(c)} x{i})" for i, c in enumerate(sum_coeffs) if c != 0)
                lines.append(f"(assert (> (+ {terms}) {fmt_rat(sum_rhs)}))")
        lines.append("(check-sat)")
        if not make_unsat and idx < 8:
            lines.append("(get-model)")
        lines.append("(exit)")
        tag = "unsat" if make_unsat else "sat"
        add(f"polytope_{idx+1:02d}_{tag}", "simplex_polytope", "\n".join(lines), f"Random {n}-var linear polytope ({tag})")

    # 4. Disjunctive LRA, scheduling, & ite over Real (20 problems)
    # Job-shop / interval non-overlap scheduling (6 problems)
    for n_jobs, horizon, tight in [(3, 10, False), (3, 5, True), (4, 15, False), (4, 9, True), (5, 20, False), (5, 14, True)]:
        durs = [3] * n_jobs
        lines = ["(set-logic QF_UFLRA)"]
        for i in range(n_jobs):
            lines.append(f"(declare-const s{i} Real)")
            lines.append(f"(assert (>= s{i} 0))")
            lines.append(f"(assert (<= (+ s{i} {durs[i]}) {horizon}))")
        for i in range(n_jobs):
            for j in range(i + 1, n_jobs):
                lines.append(f"(assert (or (<= (+ s{i} {durs[i]}) s{j}) (<= (+ s{j} {durs[j]}) s{i})))")
        lines.append("(check-sat)")
        if not tight:
            lines.append("(get-model)")
        lines.append("(exit)")
        tag = "unsat" if tight else "sat"
        add(f"sched_{n_jobs}_{horizon}_{tag}", "disjunctive_lra", "\n".join(lines), f"Disjunctive scheduling {n_jobs} jobs in horizon {horizon}")

    # Piecewise-linear ite over Real (6 problems)
    ite_lra = [
        ("abs_triangle_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (let ((ax (ite (>= x 0) x (- x)))
              (ay (ite (>= y 0) y (- y)))
              (axy (ite (>= (+ x y) 0) (+ x y) (- (+ x y)))))
          (> axy (+ ax ay))))
(check-sat)
(exit)
""", "Triangle inequality |x+y| > |x|+|y| is unsat"),
        ("abs_eq_sat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= (ite (>= x 0) x (- x)) (/ 7 2)))
(assert (< x 0))
(check-sat)
(get-model)
(exit)
""", "|x| = 7/2 and x < 0 => x = -7/2 (sat)"),
        ("max_min_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (let ((mx (ite (>= x y) x y))
              (mn (ite (<= x y) x y)))
          (< mx mn)))
(check-sat)
(exit)
""", "max(x,y) < min(x,y) is unsat"),
        ("clamp_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= y (ite (< x 0) 0 (ite (> x 10) 10 x))))
(assert (= y 5))
(assert (> x 4))
(check-sat)
(get-model)
(exit)
""", "Piecewise clamp to [0,10] (sat)"),
        ("clamp_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= y (ite (< x 0) 0 (ite (> x 10) 10 x))))
(assert (or (< y 0) (> y 10)))
(check-sat)
(exit)
""", "Clamped value outside [0,10] is unsat"),
        ("nested_ite_real_sat", """
(set-logic QF_UFLRA)
(declare-const b1 Bool) (declare-const b2 Bool)
(declare-const x Real) (declare-const y Real)
(assert (= (+ (ite b1 x (* 2 x)) (ite b2 y (* 3 y))) 10))
(assert (= x 2))
(assert (= y 2))
(check-sat)
(get-model)
(exit)
""", "Nested ite coefficients on Real (sat)"),
    ]
    for suf, smt, desc in ite_lra:
        add(suf, "ite_lra", smt, desc)

    # Random DPLL(LRA) clause mixtures (8 problems)
    for idx in range(8):
        n = 4
        lines = ["(set-logic QF_UFLRA)"]
        for i in range(n):
            lines.append(f"(declare-const x{i} Real)")
        for _ in range(12):
            lits = []
            for _ in range(2):
                i, j = rng.sample(range(n), 2)
                c = rng.randint(-3, 3)
                op = rng.choice(["<", "<=", ">", ">="])
                lits.append(f"({op} (- x{i} x{j}) {fmt_rat(c)})")
            lines.append(f"(assert (or {' '.join(lits)}))")
        lines.append("(assert (>= x0 0))")
        lines.append("(assert (<= x0 5))")
        lines.append("(check-sat)")
        lines.append("__MAYBE_GET_MODEL__")
        lines.append("(exit)")
        add(f"dpll_lra_{idx+1:02d}", "disjunctive_lra", "\n".join(lines), f"Random disjunctive difference-logic LRA #{idx+1}")

    assert len(probs) == 60, f"Expected 60 T3 problems, got {len(probs)}"
    return probs


# ---------------------------------------------------------------------------
# T4: QF_UFLRA — Nelson-Oppen Theory Combination (60 problems)
# ---------------------------------------------------------------------------

def gen_t4() -> list[Problem]:
    probs: list[Problem] = []
    rng = random.Random(4004)

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t4_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T4_UFLRA", cat, body.strip() + "\n", desc))

    # 1. Classic LRA -> UF entailed equalities (12 problems)
    no_lra_to_uf = [
        ("classic_le_ge_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= x y))
(assert (<= y x))
(assert (distinct (f x) (f y)))
(check-sat)
(exit)
""", "x<=y & y<=x => x=y => f(x)=f(y) (unsat)"),
        ("classic_le_ge_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= x y))
(assert (distinct (f x) (f y)))
(check-sat)
(get-model)
(exit)
""", "x<=y & f(x)!=f(y) forces x<y in model (sat)"),
        ("shifted_le_ge_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= (+ x 1) (+ y 1)))
(assert (>= (- x 2) (- y 2)))
(assert (distinct (f x) (f y)))
(check-sat)
(exit)
""", "Shifted bounds entail x=y (unsat)"),
        ("linsys_2x2_to_uf_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (= (+ x y) 5))
(assert (= (- x y) 1))
(assert (= z 3))
(assert (distinct (f x) (f z)))
(check-sat)
(exit)
""", "2x2 linear system entails x=3=z => f(x)=f(z) (unsat)"),
        ("linsys_2x2_to_uf_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (= (+ x y) 5))
(assert (= (- x y) 1))
(assert (= z 2))
(assert (distinct (f x) (f z)))
(check-sat)
(get-model)
(exit)
""", "2x2 linear system gives x=3, z=2, f(x)!=f(z) (sat)"),
        ("linsys_3x3_to_uf_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (= (+ x y z) 6))
(assert (= (+ (* 2 x) (- y) z) 3))
(assert (= (+ x (* 2 y) (- z)) 2))
(assert (distinct (f y) (f 2)))
(check-sat)
(exit)
""", "3x3 linear system entails x=1, y=2, z=3 => f(y)=f(2) (unsat)"),
        ("rat_entail_uf_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= (* 3 x) 1))
(assert (>= (* 6 x) 2))
(assert (= (* 9 y) 3))
(assert (distinct (f x) (f y)))
(check-sat)
(exit)
""", "Rational bounds entail x = 1/3 = y (unsat)"),
        ("cycle_le_to_uf_unsat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real)
(declare-fun f (Real) Real)
(assert (<= a b))
(assert (<= b c))
(assert (<= c d))
(assert (<= d a))
(assert (distinct (f a) (f c)))
(check-sat)
(exit)
""", "4-var <= cycle entails a=b=c=d => f(a)=f(c) (unsat)"),
        ("cycle_le_to_uf_sat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real)
(declare-fun f (Real) Real)
(assert (<= a b))
(assert (<= b c))
(assert (<= c d))
(assert (distinct (f a) (f c)))
(check-sat)
(get-model)
(exit)
""", "Open <= chain with f(a)!=f(c) forces a<c (sat)"),
        ("binary_uf_lra_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const u Real) (declare-const v Real)
(declare-fun g (Real Real) Real)
(assert (<= x y)) (assert (<= y x))
(assert (= (+ u v) 4)) (assert (= (- u v) 0))
(assert (distinct (g x u) (g y v)))
(check-sat)
(exit)
""", "Binary UF with both args entailed equal by LRA (unsat)"),
        ("f_of_sum_entail_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (= x 2))
(assert (= y 3))
(assert (distinct (f (+ x y)) (f 5)))
(check-sat)
(exit)
""", "f(x+y) = f(5) when x=2, y=3 (unsat)"),
        ("f_of_sum_entail_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= x 2))
(assert (<= y 3))
(assert (distinct (f (+ x y)) (f 5)))
(check-sat)
(get-model)
(exit)
""", "f(x+y) != f(5) forces x+y < 5 (sat)"),
    ]
    for suf, smt, desc in no_lra_to_uf:
        add(suf, "lra_to_uf", smt, desc)

    # 2. UF -> LRA and multi-round Nelson-Oppen ping-pong (14 problems)
    ping_pong = [
        ("uf_to_strict_lra_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun f (U) Real)
(assert (= a b))
(assert (< (f a) (f b)))
(check-sat)
(exit)
""", "UF a=b => f(a)=f(b) contradicts f(a)<f(b) (unsat)"),
        ("uf_to_strict_lra_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun f (U) Real)
(assert (< (f a) (f b)))
(check-sat)
(get-model)
(exit)
""", "f(a)<f(b) forces a!=b in U (sat)"),
        ("pingpong_2round_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(declare-fun g (Real) Real)
(assert (<= x y))
(assert (<= y x))
(assert (<= (f x) z))
(assert (<= z (f y)))
(assert (< (g (f x)) (g z)))
(check-sat)
(exit)
""", "2-round ping-pong: LRA->UF->LRA->UF->LRA (unsat)"),
        ("pingpong_3round_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-const a Real) (declare-const b Real)
(declare-fun f (Real) Real)
(declare-fun g (Real) Real)
(assert (<= x y)) (assert (<= y x))
(assert (= a (+ (f x) 1)))
(assert (= b (+ (f y) 1)))
(assert (<= (g a) 5))
(assert (>= (g b) 6))
(check-sat)
(exit)
""", "3-round ping-pong with +1 offset (unsat)"),
        ("pingpong_3round_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-const a Real) (declare-const b Real)
(declare-fun f (Real) Real)
(declare-fun g (Real) Real)
(assert (<= x y))
(assert (= a (+ (f x) 1)))
(assert (= b (+ (f y) 1)))
(assert (<= (g a) 5))
(assert (>= (g b) 6))
(check-sat)
(get-model)
(exit)
""", "3-round ping-pong without y<=x forces x<y and f(x)!=f(y) (sat)"),
        ("nested_f_lra_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (= (f x) x))
(assert (= (f y) y))
(assert (<= x y))
(assert (<= y x))
(assert (< (f (f x)) (f y)))
(check-sat)
(exit)
""", "Nested f(f(x)) < f(y) contradiction (unsat)"),
        ("uf_sum_lra_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (= x y))
(assert (= (+ (f x) (f y)) 10))
(assert (> (f x) 5))
(check-sat)
(exit)
""", "x=y => f(x)+f(y)=2*f(x)=10 => f(x)=5, contradicts f(x)>5 (unsat)"),
        ("uf_sum_lra_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (= (+ (f x) (f y)) 10))
(assert (> (f x) 5))
(check-sat)
(get-model)
(exit)
""", "f(x)+f(y)=10 and f(x)>5 forces x!=y (sat)"),
        ("uf_farkas_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U)
(declare-fun w (U) Real)
(assert (= a b))
(assert (= b c))
(assert (> (+ (w a) (w b)) 4))
(assert (<= (w c) 2))
(check-sat)
(exit)
""", "a=b=c => w(a)+w(b)=2*w(c)>4 contradicts w(c)<=2 (unsat)"),
        ("uf_farkas_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U)
(declare-fun w (U) Real)
(assert (= a b))
(assert (> (+ (w a) (w b)) 4))
(assert (<= (w c) 2))
(check-sat)
(get-model)
(exit)
""", "a=b, w(a)>2, w(c)<=2 forces c!=a (sat)"),
        ("pred_real_lra_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun p (Real) Bool)
(assert (<= x y))
(assert (<= y x))
(assert (p x))
(assert (not (p y)))
(check-sat)
(exit)
""", "LRA x=y into Bool predicate p(Real)->Bool (unsat)"),
        ("pred_real_lra_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun p (Real) Bool)
(assert (<= x y))
(assert (p x))
(assert (not (p y)))
(check-sat)
(get-model)
(exit)
""", "p(x) and not p(y) with x<=y forces x<y (sat)"),
        ("ackermann_3_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (<= x y)) (assert (<= y z)) (assert (<= z x))
(assert (< (+ (f x) (f y)) (* 2 (f z))))
(check-sat)
(exit)
""", "3-var cycle into f(x)+f(y) < 2*f(z) (unsat)"),
        ("ackermann_3_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (<= x y)) (assert (<= y z))
(assert (< (+ (f x) (f y)) (* 2 (f z))))
(check-sat)
(get-model)
(exit)
""", "3-var open chain with f(x)+f(y) < 2*f(z) (sat)"),
    ]
    for suf, smt, desc in ping_pong:
        add(suf, "ping_pong", smt, desc)

    # 3. Disjunctive Nelson-Oppen & ite across UF + LRA (16 problems)
    disj_no = [
        ("disj_val_split_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (or (= x 1) (= x 2)))
(assert (= y 1))
(assert (= z 2))
(assert (distinct (f x) (f y)))
(assert (distinct (f x) (f z)))
(check-sat)
(exit)
""", "Disjunctive x in {1,2} with f(x)!=f(1) and f(x)!=f(2) (unsat)"),
        ("disj_val_split_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (or (= x 1) (= x 2) (= x 3)))
(assert (= y 1))
(assert (= z 2))
(assert (distinct (f x) (f y)))
(assert (distinct (f x) (f z)))
(check-sat)
(get-model)
(exit)
""", "Disjunctive x in {1,2,3} forces x=3 (sat)"),
        ("disj_le_split_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (or (and (<= x y) (<= y x)) (= x y)))
(assert (< (f x) (f y)))
(check-sat)
(exit)
""", "Both disjuncts entail x=y, contradicting f(x)<f(y) (unsat)"),
        ("ite_uf_lra_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= x y))
(assert (<= y x))
(assert (distinct (f (ite (< x y) 1 2)) (f 2)))
(check-sat)
(exit)
""", "x=y => not(x<y) => ite evaluates to 2 => f(2)=f(2) (unsat)"),
        ("ite_uf_lra_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= x y))
(assert (distinct (f (ite (< x y) 1 2)) (f 2)))
(check-sat)
(get-model)
(exit)
""", "ite must take then-branch => x < y (sat)"),
        ("mixed_u_real_ite_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun w (U) Real)
(declare-fun tag (Real) U)
(assert (= (w a) (w b)))
(assert (distinct (tag (w a)) (tag (w b))))
(check-sat)
(exit)
""", "U -> Real -> U congruence (unsat)"),
        ("mixed_u_real_ite_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun w (U) Real)
(declare-fun tag (Real) U)
(assert (<= (w a) (w b)))
(assert (distinct (tag (w a)) (tag (w b))))
(check-sat)
(get-model)
(exit)
""", "U -> Real -> U forces w(a) < w(b) and a != b (sat)"),
        ("model_collision_trap_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (>= x 0)) (assert (>= y 0)) (assert (>= z 0))
(assert (distinct (f x) (f y) (f z)))
(check-sat)
(get-model)
(exit)
""", "Simplex defaults x=y=z=0 collide! Must separate x,y,z for f(x),f(y),f(z) distinct (sat)"),
        ("model_collision_trap2_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= 0 x)) (assert (<= x 1))
(assert (<= 0 y)) (assert (<= y 1))
(assert (= (f x) 10))
(assert (= (f y) 20))
(check-sat)
(get-model)
(exit)
""", "f(x)=10, f(y)=20 forces x!=y in [0,1] (sat)"),
        ("model_collision_trap3_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= 1 x)) (assert (<= x 1))
(assert (<= 1 y)) (assert (<= y 1))
(assert (= (f x) 10))
(assert (= (f y) 20))
(check-sat)
(exit)
""", "x=1, y=1 with f(x)=10, f(y)=20 (unsat)"),
        ("interface_4_pigeon_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (or (= x 0) (= x 1)))
(assert (or (= y 0) (= y 1)))
(assert (distinct (f x) (f y)))
(assert (distinct (f x) (f 0)))
(assert (distinct (f y) (f 0)))
(check-sat)
(exit)
""", "x,y in {0,1} both != 0 => x=y=1 => f(x)=f(y) (unsat)"),
        ("interface_4_pigeon_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (or (= x 0) (= x 1) (= x 2)))
(assert (or (= y 0) (= y 1) (= y 2)))
(assert (distinct (f x) (f y)))
(assert (distinct (f x) (f 0)))
(assert (distinct (f y) (f 0)))
(check-sat)
(get-model)
(exit)
""", "x,y in {0,1,2} both !=0 and distinct => {1,2} (sat)"),
        ("scaled_arg_congruence_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (= (* 2 x) (+ y 4)))
(assert (= y 2))
(assert (distinct (f x) (f 3)))
(check-sat)
(exit)
""", "2x = y+4 & y=2 => x=3 => f(x)=f(3) (unsat)"),
        ("scaled_arg_congruence_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (>= (* 2 x) (+ y 4)))
(assert (= y 2))
(assert (distinct (f x) (f 3)))
(check-sat)
(get-model)
(exit)
""", "2x >= 6 & f(x) != f(3) forces x > 3 (sat)"),
        ("func_of_func_linear_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(declare-fun f (Real) Real)
(assert (= (f x) (+ x 1)))
(assert (= (f (+ x 1)) (+ x 2)))
(assert (distinct (f (f x)) (+ x 2)))
(check-sat)
(exit)
""", "f(x)=x+1 & f(x+1)=x+2 => f(f(x))=x+2 (unsat)"),
        ("func_of_func_linear_sat", """
(set-logic QF_UFLRA)
(declare-const x Real)
(declare-fun f (Real) Real)
(assert (= (f x) (+ x 1)))
(assert (= (f (f x)) (+ x 2)))
(assert (> x 0))
(check-sat)
(get-model)
(exit)
""", "f(x)=x+1, f(f(x))=x+2, x>0 (sat)"),
    ]
    for suf, smt, desc in disj_no:
        add(suf, "disjunctive_no", smt, desc)

    # 4. Parameterized Nelson-Oppen stress instances (18 problems)
    for idx in range(18):
        n = 4 + (idx % 3)  # 4..6 vars
        lines = ["(set-logic QF_UFLRA)"]
        for i in range(n):
            lines.append(f"(declare-const x{i} Real)")
        lines.append("(declare-fun f (Real) Real)")
        lines.append("(declare-fun g (Real Real) Real)")
        if idx % 2 == 0:
            # Chain x0 <= x1 <= ... <= x_{n-1} <= x0, plus linear offsets & UF contradiction
            for i in range(n):
                nxt = (i + 1) % n
                lines.append(f"(assert (<= x{i} x{nxt}))")
            lines.append(f"(assert (< (+ (f x0) (g x1 x2)) (+ (f x{n-1}) (g x0 x{n-1}))))")
            desc = f"Nelson-Oppen {n}-var tight cycle + binary UF (unsat)"
        else:
            # Satisfiable with forced separations
            for i in range(n - 1):
                lines.append(f"(assert (<= x{i} x{i+1}))")
            lines.append(f"(assert (distinct (f x0) (f x{n-1})))")
            lines.append(f"(assert (> (g x0 x1) (g x{n-2} x{n-1})))")
            lines.append(f"(assert (>= x0 0))")
            lines.append(f"(assert (<= x{n-1} 10))")
            desc = f"Nelson-Oppen {n}-var open chain + UF separation (sat)"
        lines.append("(check-sat)")
        if idx % 2 == 1:
            lines.append("(get-model)")
        lines.append("(exit)")
        add(f"no_chain_{idx+1:02d}", "nelson_oppen_chain", "\n".join(lines), desc)

    assert len(probs) == 60, f"Expected 60 T4 problems, got {len(probs)}"
    return probs


# ---------------------------------------------------------------------------
# T5: Incremental push/pop/reset + (get-model) (40 problems)
# ---------------------------------------------------------------------------

def gen_t5() -> list[Problem]:
    probs: list[Problem] = []

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t5_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T5_INCREMENTAL", cat, body.strip() + "\n", desc))

    # 1. Basic push/pop across Bool, UF, LRA, UFLRA (12 problems)
    inc_basic = [
        ("bool_push_pop_leak", """
(set-logic QF_UFLRA)
(declare-const a Bool) (declare-const b Bool)
(assert (or a b))
(check-sat)
(get-model)
(push 1)
(assert (not a))
(assert (not b))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "Bool sat -> push unsat -> pop sat"),
        ("uf_push_pop_leak", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U)
(declare-fun f (U) U)
(assert (distinct (f a) (f b)))
(check-sat)
(get-model)
(push 1)
(assert (= a b))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "UF sat -> push merge unsat -> pop sat (tests e-graph undo)"),
        ("lra_push_pop_leak", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (<= x y))
(assert (>= x 0))
(push 1)
(assert (< y 0))
(check-sat)
(pop 1)
(assert (<= y 1))
(check-sat)
(get-model)
(exit)
""", "LRA push unsat bound -> pop sat (tests simplex bound undo)"),
        ("lra_strict_push_pop", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (<= 0 x))
(assert (<= x 1))
(push 1)
(assert (> x 1))
(check-sat)
(pop 1)
(push 1)
(assert (< x 0))
(check-sat)
(pop 1)
(assert (< 0 x))
(assert (< x 1))
(check-sat)
(get-model)
(exit)
""", "LRA strict bounds push/pop"),
        ("uflra_push_pop_leak", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (<= x y))
(assert (distinct (f x) (f y)))
(check-sat)
(get-model)
(push 1)
(assert (<= y x))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "UFLRA Nelson-Oppen push unsat -> pop sat"),
        ("nested_push_2_pop_2", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (>= x 0))
(push 2)
(assert (<= x 5))
(push 1)
(assert (> x 5))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(pop 2)
(assert (= x 100))
(check-sat)
(get-model)
(exit)
""", "Nested push 2 / push 1 / pop 1 / pop 2"),
        ("push_0_pop_0_noop", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= x 42))
(push 0)
(check-sat)
(get-model)
(pop 0)
(assert (distinct x 42))
(check-sat)
(exit)
""", "push 0 / pop 0 are no-ops"),
        ("redeclare_after_pop", """
(set-logic QF_UFLRA)
(push 1)
(declare-const x Real)
(assert (= x (/ 3 2)))
(check-sat)
(get-model)
(pop 1)
(push 1)
(declare-const x Bool)
(assert x)
(check-sat)
(get-model)
(pop 1)
(exit)
""", "Re-declare x with different sort after pop"),
        ("redeclare_uf_after_pop", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(push 1)
(declare-fun f (Real) Real)
(declare-const a Real)
(assert (= (f a) 5))
(check-sat)
(get-model)
(pop 1)
(declare-fun f (U) Bool)
(declare-const u U)
(assert (f u))
(check-sat)
(get-model)
(exit)
""", "Re-declare function f with different signature after pop"),
        ("reset_clean_state", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (< x 0))
(assert (> x 1))
(check-sat)
(reset)
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= x 7))
(check-sat)
(get-model)
(exit)
""", "reset clears unsat state cleanly"),
        ("reset_change_sort", """
(set-logic QF_UFLRA)
(declare-sort A 0)
(declare-const x A)
(declare-const y A)
(assert (= x y))
(check-sat)
(get-model)
(reset)
(set-logic QF_UFLRA)
(declare-const x Real)
(declare-const y Real)
(assert (< x y))
(check-sat)
(get-model)
(exit)
""", "reset allows changing symbol sorts"),
        ("exit_ignores_trailing", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (= x 1))
(check-sat)
(get-model)
(exit)
(assert (= x 2))
(check-sat)
""", "(exit) terminates immediately and ignores trailing commands"),
    ]
    for suf, smt, desc in inc_basic:
        add(suf, "push_pop_basic", smt, desc)

    # 2. Multi-probe incremental sequences across LRA, UF, and UFLRA (16 problems)
    for idx in range(16):
        mode = idx % 4
        if mode == 0:
            # LRA binary-search style incremental probing
            lo, hi = idx, idx + 4
            smt = f"""
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (>= x {lo}))
(assert (<= y {hi}))
(assert (<= x y))
(push 1)
(assert (> x {hi}))
(check-sat)
(pop 1)
(push 1)
(assert (= (+ x y) {lo + hi}))
(assert (< x y))
(check-sat)
(get-model)
(pop 1)
(push 1)
(assert (= x {hi}))
(assert (< y {hi}))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
"""
            add(f"lra_probes_{idx+1:02d}", "incremental_probes", smt, f"LRA 4-probe incremental sequence #{idx+1}")
        elif mode == 1:
            # UF incremental congruence probes
            smt = f"""
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U)
(declare-fun f (U) U)
(assert (distinct (f a) (f c)))
(push 1)
(assert (= a b))
(check-sat)
(get-model)
(push 1)
(assert (= b c))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(pop 1)
(assert (= b c))
(check-sat)
(get-model)
(exit)
"""
            add(f"uf_probes_{idx+1:02d}", "incremental_probes", smt, f"UF nested push/pop congruence probes #{idx+1}")
        elif mode == 2:
            # UFLRA Nelson-Oppen incremental probes
            k = idx + 1
            smt = f"""
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (<= x y))
(assert (<= y z))
(assert (distinct (f x) (f z)))
(check-sat)
(get-model)
(push 1)
(assert (<= z x))
(check-sat)
(pop 1)
(push 1)
(assert (= x {k}))
(assert (= z {k + 1}))
(assert (= (f x) 10))
(assert (= (f z) 20))
(check-sat)
(get-model)
(pop 1)
(push 1)
(assert (= x {k}))
(assert (= z {k}))
(check-sat)
(pop 1)
(exit)
"""
            add(f"uflra_probes_{idx+1:02d}", "incremental_probes", smt, f"UFLRA 4-probe Nelson-Oppen sequence #{idx+1}")
        else:
            # Bool + LRA + UF combined incremental with let
            c = idx + 2
            smt = f"""
(set-logic QF_UFLRA)
(declare-const p Bool)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (=> p (= x y)))
(assert (=> (not p) (< x y)))
(push 1)
(assert p)
(assert (< (f x) (f y)))
(check-sat)
(pop 1)
(push 1)
(assert (not p))
(assert (< (f x) (f y)))
(assert (= y {c}))
(check-sat)
(get-model)
(pop 1)
(assert (let ((s (+ x y))) (and (> s {c}) (< (f x) (f y)))))
(check-sat)
(get-model)
(exit)
"""
            add(f"comb_probes_{idx+1:02d}", "incremental_probes", smt, f"Combined Bool+UF+LRA incremental probes #{idx+1}")

    # 3. Dedicated (get-model) witness stress tests (12 problems)
    model_tests = [
        ("model_neg_rationals", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (= (* 7 x) (- 3)))
(assert (= (* 5 y) (- 11)))
(check-sat)
(get-model)
(exit)
""", "Exact negative rational model witness"),
        ("model_open_tiny", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(assert (< (/ 1 3) x))
(assert (< x y))
(assert (< y (/ 1 2)))
(check-sat)
(get-model)
(exit)
""", "Strict rational ordering witness in (1/3, 1/2)"),
        ("model_multi_arg_uf", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun g (Real Real) Real)
(assert (= x 1))
(assert (= y 2))
(assert (= (g x y) 10))
(assert (= (g y x) 20))
(assert (= (g x x) 30))
(check-sat)
(get-model)
(exit)
""", "Multi-argument UF table witness"),
        ("model_bool_pred_uf", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun p (Real) Bool)
(assert (p x))
(assert (not (p y)))
(assert (p z))
(assert (< x y))
(assert (< y z))
(check-sat)
(get-model)
(exit)
""", "Bool-returning predicate over Real witness"),
        ("model_nested_uf_real", """
(set-logic QF_UFLRA)
(declare-const x Real)
(declare-fun f (Real) Real)
(assert (= (f x) (+ x 1)))
(assert (= (f (f x)) (+ x 3)))
(assert (= (f (f (f x))) 10))
(check-sat)
(get-model)
(exit)
""", "Nested f(f(f(x))) witness"),
        ("model_uninterp_and_real", """
(set-logic QF_UFLRA)
(declare-sort Node 0)
(declare-const n1 Node) (declare-const n2 Node) (declare-const n3 Node)
(declare-fun cost (Node) Real)
(declare-fun next (Node) Node)
(assert (distinct n1 n2 n3))
(assert (= (next n1) n2))
(assert (= (next n2) n3))
(assert (< (cost n1) (cost n2)))
(assert (< (cost n2) (cost n3)))
(assert (= (+ (cost n1) (cost n2) (cost n3)) 9))
(check-sat)
(get-model)
(exit)
""", "Graph nodes with Real costs witness"),
        ("model_ite_combined", """
(set-logic QF_UFLRA)
(declare-const flag Bool)
(declare-const x Real) (declare-const y Real)
(declare-fun f (Real) Real)
(assert (= (f (ite flag x y)) 42))
(assert (distinct (f x) 42))
(assert (< x y))
(check-sat)
(get-model)
(exit)
""", "ite + UF + LRA model witness"),
        ("model_let_witness", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real)
(assert (let ((s (+ a b)) (d (- a b)))
          (and (= s 7) (= d 2))))
(check-sat)
(get-model)
(exit)
""", "let-bound linear system witness (a=9/2, b=5/2)"),
        ("model_bool_func_witness", """
(set-logic QF_UFLRA)
(declare-fun h (Bool Bool) Real)
(assert (= (h true false) (/ 1 2)))
(assert (= (h false true) (- (/ 3 4))))
(assert (< (h true true) (h false false)))
(check-sat)
(get-model)
(exit)
""", "Function from (Bool, Bool) -> Real witness"),
        ("model_push_pop_multi", """
(set-logic QF_UFLRA)
(declare-const x Real)
(declare-fun f (Real) Real)
(assert (>= x 0))
(push 1)
(assert (= x 1))
(assert (= (f 1) 10))
(check-sat)
(get-model)
(pop 1)
(push 1)
(assert (= x 2))
(assert (= (f 2) 20))
(check-sat)
(get-model)
(pop 1)
(exit)
""", "Two independent models across push/pop"),
        ("model_reset_twice", """
(set-logic QF_UFLRA)
(declare-const a Real)
(assert (= a 1))
(check-sat)
(get-model)
(reset)
(set-logic QF_UFLRA)
(declare-const a Real)
(assert (= a 2))
(check-sat)
(get-model)
(reset)
(set-logic QF_UFLRA)
(declare-const a Bool)
(assert (not a))
(check-sat)
(get-model)
(exit)
""", "Three models across two resets"),
        ("model_all_connectives", """
(set-logic QF_UFLRA)
(declare-const p Bool) (declare-const q Bool) (declare-const r Bool)
(declare-const x Real) (declare-const y Real)
(assert (=> p q r))
(assert (xor p q))
(assert (distinct x y 0))
(assert (<= (+ x y) 1))
(assert (>= (+ x y) (- 1)))
(check-sat)
(get-model)
(exit)
""", "All connectives + LRA distinct witness"),
    ]
    for suf, smt, desc in model_tests:
        add(suf, "model_witness", smt, desc)

    assert len(probs) == 40, f"Expected 40 T5 problems, got {len(probs)}"
    return probs


def run_z3_verdicts(smt2_text: str) -> tuple[list[str], float]:
    """Run Z3 on smt2_text (with get-model stripped) and return check-sat verdicts + elapsed ms."""
    # Strip (get-model) for pure verdict check, or parse sat/unsat lines
    lines = [ln for ln in smt2_text.splitlines() if ln.strip() not in ("(get-model)", "__MAYBE_GET_MODEL__")]
    stripped = "\n".join(lines) + "\n"
    t0 = time.perf_counter()
    proc = subprocess.run(
        [str(Z3_BIN), "-in", "-smt2"],
        input=stripped,
        text=True,
        capture_output=True,
        timeout=5.0,
    )
    ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0:
        raise RuntimeError(f"Z3 failed (rc={proc.returncode}): {proc.stderr}\n{proc.stdout}")
    verdicts = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    for v in verdicts:
        if v not in ("sat", "unsat"):
            raise RuntimeError(f"Unexpected Z3 verdict: {v!r} (stderr={proc.stderr!r})")
    return verdicts, ms


def main() -> None:
    if not Z3_BIN.exists():
        sys.exit(f"Z3 binary not found at {Z3_BIN}")

    from generate_ext import build_t6, build_t7, build_t8, build_t9

    all_probs = (
        gen_t1() + gen_t2() + gen_t3() + gen_t4() + gen_t5()
        + build_t6(Problem) + build_t7(Problem) + build_t8(Problem) + build_t9(Problem)
    )
    assert len(all_probs) == 390, f"Expected 390 total problems, got {len(all_probs)}"

    SUITE_DIR.mkdir(parents=True, exist_ok=True)

    suite_entries = []
    tier_stats: dict[str, dict[str, int]] = {}
    max_ms = 0.0
    total_ms = 0.0

    for p in all_probs:
        verdicts, ms = run_z3_verdicts(p.smt2)
        max_ms = max(max_ms, ms)
        total_ms += ms
        if ms > 150.0:
            print(f"WARNING: slow problem {p.id}: {ms:.1f}ms", file=sys.stderr)

        # Resolve __MAYBE_GET_MODEL__ placeholder
        smt2_final = p.smt2
        if "__MAYBE_GET_MODEL__" in smt2_final:
            if verdicts == ["sat"]:
                smt2_final = smt2_final.replace("__MAYBE_GET_MODEL__", "(get-model)")
            else:
                smt2_final = smt2_final.replace("__MAYBE_GET_MODEL__\n", "").replace("__MAYBE_GET_MODEL__", "")

        # Verify expected check-sat count matches verdicts
        # Count check-sat before (exit)
        check_count = 0
        has_get_model = False
        for ln in smt2_final.splitlines():
            s = ln.strip()
            if s == "(exit)":
                break
            if s == "(check-sat)":
                check_count += 1
            if s == "(get-model)":
                has_get_model = True
        assert check_count == len(verdicts), f"{p.id}: check_count={check_count} != verdicts={verdicts}"

        tier_dir = SUITE_DIR / p.tier.lower()
        tier_dir.mkdir(parents=True, exist_ok=True)
        rel_path = f"suite/{p.tier.lower()}/{p.id}.smt2"
        (ROOT / rel_path).write_text(smt2_final, encoding="utf-8")

        suite_entries.append({
            "id": p.id,
            "tier": p.tier,
            "category": p.category,
            "file": rel_path,
            "expected": verdicts,
            "has_get_model": has_get_model,
            "z3_ms": round(ms, 2),
            "description": p.description,
        })

        st = tier_stats.setdefault(p.tier, {"total": 0, "sat": 0, "unsat": 0, "multi": 0, "with_model": 0})
        st["total"] += 1
        if len(verdicts) > 1:
            st["multi"] += 1
        elif verdicts[0] == "sat":
            st["sat"] += 1
        else:
            st["unsat"] += 1
        if has_get_model:
            st["with_model"] += 1

    z3_ver = subprocess.check_output([str(Z3_BIN), "--version"], text=True).strip()
    payload = {
        "benchmark": "smt-uflra",
        "version": "2.0",
        "oracle": z3_ver,
        "total_problems": len(suite_entries),
        "tier_summary": tier_stats,
        "problems": suite_entries,
    }
    SUITE_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(f"Generated and Z3-verified {len(suite_entries)} problems (total Z3 time={total_ms:.0f}ms, max={max_ms:.1f}ms)")
    for tier, st in tier_stats.items():
        print(f"  {tier:15s}: total={st['total']:3d}  sat={st['sat']:2d}  unsat={st['unsat']:2d}  multi={st['multi']:2d}  with_model={st['with_model']:2d}")


if __name__ == "__main__":
    main()
