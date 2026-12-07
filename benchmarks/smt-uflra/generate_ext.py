"""Extended hard problem generators (T6..T9) for the SMT-LIB2 benchmark suite.

Adds 130 genuinely harder Z3-verified problems across 4 new tiers:
  - T6_HARD_NO  (30): Deep Nelson-Oppen (UF+LRA) multi-round propagation, Farkas-entailed
                      interface equalities, Ackermann-resistant chains, MBTC disequality splitting.
  - T7_UFLIA    (40): Linear Integer Arithmetic + UF (QF_UFLIA): Gomory cuts, branch-and-bound,
                      Frobenius/Diophantine, GCD/divisibility, Euclidean div/mod, non-convexity + UF.
  - T8_AUFLIA   (35): Theory of Arrays + UF + LIA (QF_AUFLIA): ROW1/ROW2, extensionality,
                      nested 2D arrays, array-valued/array-argument UF, arithmetic index coupling.
  - T9_HARD_INC (25): Deep incremental push/pop/reset + multi-check-sat + get-model across
                      QF_UFLIA, QF_AUFLIA, and hard QF_UFLRA.
"""

from __future__ import annotations

from typing import Callable


def build_t6(Problem: Callable) -> list:
    """T6_HARD_NO: 30 hard QF_UFLRA Nelson-Oppen theory combination problems."""
    probs: list = []

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t6_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T6_HARD_NO", cat, body.strip() + "\n", desc))

    # ------------------------------------------------------------------
    # 1. Deep multi-round LRA <-> UF ping-pong chains (6 problems)
    # ------------------------------------------------------------------
    for rounds in [4, 6, 8]:
        for contradict in [True, False]:
            lines = ["(set-logic QF_UFLRA)"]
            for i in range(rounds + 1):
                lines.append(f"(declare-const x{i} Real) (declare-const y{i} Real)")
            lines.append("(declare-fun f (Real) Real)")
            lines.append("(declare-fun g (Real) Real)")
            # Base equality entailed by LRA bounds (or strict gap if sat)
            lines.append("(assert (<= x0 y0))")
            if contradict:
                lines.append("(assert (<= y0 x0))")
            else:
                lines.append("(assert (>= x0 0))")
            # Each round alternates: UF f -> LRA linear offset -> UF g -> LRA squeeze
            for i in range(rounds):
                if i % 2 == 0:
                    lines.append(f"(assert (<= (+ (f x{i}) {i+1}) x{i+1}))")
                    lines.append(f"(assert (<= x{i+1} (+ (f y{i}) {i+1})))")
                    lines.append(f"(assert (= y{i+1} (+ (f y{i}) {i+1})))")
                else:
                    lines.append(f"(assert (= (+ x{i+1} y{i+1}) (+ (* 2 (g x{i})) {i})))")
                    lines.append(f"(assert (= (- x{i+1} y{i+1}) (- (g x{i}) (g y{i}))))")
            if contradict:
                lines.append(f"(assert (< (f x{rounds}) (f y{rounds})))")
            else:
                lines.append(f"(assert (< (f x{rounds}) (f y{rounds})))")
            lines.append("(check-sat)")
            if not contradict:
                lines.append("(get-model)")
            lines.append("(exit)")
            tag = "unsat" if contradict else "sat"
            add(f"pingpong_{rounds}r_{tag}", "deep_ping_pong", "\n".join(lines),
                f"{rounds}-round LRA<->UF ping-pong chain ({tag})")

    # ------------------------------------------------------------------
    # 2. Farkas / polytope-face entailed equalities -> UF (6 problems)
    # ------------------------------------------------------------------
    farkas_no = [
        ("farkas_facet_3var_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(declare-fun g (Real Real) Real)
; x + z <= 5, y - z <= 1 => x + y <= 6; combined with x + y >= 6 and x >= y => x=y=3, z=2
(assert (<= (+ x z) 5))
(assert (<= (- y z) 1))
(assert (>= (+ x y) 6))
(assert (>= x y))
(assert (<= x 3))
(assert (distinct (g (f x) z) (g (f y) 2)))
(check-sat)
(exit)
""", "Farkas facet forces x=y=3, z=2 -> binary UF congruence (unsat)"),
        ("farkas_facet_3var_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(declare-fun g (Real Real) Real)
(assert (<= (+ x z) 5))
(assert (<= (- y z) 1))
(assert (>= (+ x y) 6))
(assert (>= x y))
; Without x <= 3, x can exceed y (e.g. x=4, y=2, z=1)
(assert (distinct (g (f x) z) (g (f y) 2)))
(check-sat)
(get-model)
(exit)
""", "Farkas facet without upper cap allows x > y (sat)"),
        ("farkas_4var_simplex_unsat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real)
(declare-fun h (Real Real) Real)
; 2a + b <= 3, 2b + c <= 3, 2c + d <= 3, 2d + a <= 3 => 3(a+b+c+d) <= 12 => a+b+c+d <= 4
; With a+b+c+d >= 4, all 4 inequalities are tight => 2a+b=3, 2b+c=3, 2c+d=3, 2d+a=3 => unique a=b=c=d=1!
(assert (<= (+ (* 2 a) b) 3))
(assert (<= (+ (* 2 b) c) 3))
(assert (<= (+ (* 2 c) d) 3))
(assert (<= (+ (* 2 d) a) 3))
(assert (>= (+ a b c d) 4))
(assert (< (h a c) (h b d)))
(check-sat)
(exit)
""", "4-var cyclic simplex tight face forces a=b=c=d=1 -> UF (unsat)"),
        ("farkas_4var_simplex_sat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real)
(declare-fun h (Real Real) Real)
(assert (<= (+ (* 2 a) b) 3))
(assert (<= (+ (* 2 b) c) 3))
(assert (<= (+ (* 2 c) d) 3))
(assert (<= (+ (* 2 d) a) 3))
(assert (>= (+ a b c d) (/ 39 10)))
(assert (< (h a c) (h b d)))
(check-sat)
(get-model)
(exit)
""", "4-var cyclic simplex slightly slack (39/10) allows separation (sat)"),
        ("rat_linsys_4x4_uf_unsat", """
(set-logic QF_UFLRA)
(declare-const x1 Real) (declare-const x2 Real) (declare-const x3 Real) (declare-const x4 Real)
(declare-fun f (Real) Real)
; Unique rational solution: x1=1/3, x2=2/3, x3=1/3, x4=2/3
(assert (= (+ (* 3 x1) (* 3 x2)) 3))
(assert (= (+ (* 3 x2) (* 3 x3)) 3))
(assert (= (+ (* 3 x3) (* 3 x4)) 3))
(assert (= (+ (* 6 x1) (* 3 x4)) 4))
(assert (or (distinct (f x1) (f x3)) (distinct (f x2) (f x4))))
(check-sat)
(exit)
""", "4x4 rational system entails x1=x3=1/3 and x2=x4=2/3 -> UF (unsat)"),
        ("rat_linsys_4x4_uf_sat", """
(set-logic QF_UFLRA)
(declare-const x1 Real) (declare-const x2 Real) (declare-const x3 Real) (declare-const x4 Real)
(declare-fun f (Real) Real)
(assert (= (+ (* 3 x1) (* 3 x2)) 3))
(assert (>= (+ (* 3 x2) (* 3 x3)) 3))
(assert (= (+ (* 3 x3) (* 3 x4)) 3))
(assert (>= (+ (* 6 x1) (* 3 x4)) 4))
(assert (distinct (f x1) (f x3)))
(assert (distinct (f x2) (f x4)))
(check-sat)
(get-model)
(exit)
""", "Relaxed 4x4 rational system allows x1!=x3, x2!=x4 (sat)"),
    ]
    for suf, smt, desc in farkas_no:
        add(suf, "farkas_entailed_no", smt, desc)

    # ------------------------------------------------------------------
    # 3. Disequality splitting & Model-Based Theory Combination traps (8 problems)
    # ------------------------------------------------------------------
    mbtc_cases = [
        ("mbtc_pigeon_3in2_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (or (and (>= x 1) (<= x 1)) (and (>= x 2) (<= x 2))))
(assert (or (and (>= y 1) (<= y 1)) (and (>= y 2) (<= y 2))))
(assert (or (and (>= z 1) (<= z 1)) (and (>= z 2) (<= z 2))))
(assert (distinct (f x) (f y) (f z)))
(check-sat)
(exit)
""", "3 Real vars in {1,2} via inequalities with 3 distinct f-values (unsat)"),
        ("mbtc_pigeon_3in3_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (or (and (>= x 1) (<= x 1)) (and (>= x 2) (<= x 2)) (and (>= x 3) (<= x 3))))
(assert (or (and (>= y 1) (<= y 1)) (and (>= y 2) (<= y 2)) (and (>= y 3) (<= y 3))))
(assert (or (and (>= z 1) (<= z 1)) (and (>= z 2) (<= z 2)) (and (>= z 3) (<= z 3))))
(assert (distinct (f x) (f y) (f z)))
(assert (< (f x) (f y)))
(assert (< (f y) (f z)))
(check-sat)
(get-model)
(exit)
""", "3 Real vars in {1,2,3} via inequalities with ordered f-values (sat)"),
        ("mbtc_collision_cascade_sat", """
(set-logic QF_UFLRA)
(declare-const x0 Real) (declare-const x1 Real) (declare-const y0 Real) (declare-const y1 Real)
(declare-fun f (Real) Real)
(declare-fun g (Real Real) Real)
; Naive simplex puts all >=0 vars at 0 -> massive UF collisions!
(assert (>= x0 0)) (assert (>= x1 0)) (assert (>= y0 0)) (assert (>= y1 0))
(assert (= (+ x0 x1) (+ y0 y1)))
(assert (<= (+ x0 x1) 1))
(assert (distinct (f x0) (f x1) (f y0) (f y1)))
(assert (< (g x0 x1) (g y0 y1)))
(check-sat)
(get-model)
(exit)
""", "4 coupled non-negative vars with 4-way UF distinct (sat, MBTC separation)"),
        ("mbtc_collision_cascade_unsat", """
(set-logic QF_UFLRA)
(declare-const x0 Real) (declare-const x1 Real) (declare-const y0 Real) (declare-const y1 Real)
(declare-fun f (Real) Real)
(assert (>= x0 0)) (assert (>= x1 0)) (assert (>= y0 0)) (assert (>= y1 0))
(assert (= (+ x0 x1 y0 y1) 0))
(assert (distinct (f x0) (f y1)))
(check-sat)
(exit)
""", "Non-negative vars summing to 0 forces all = 0 -> f(x0)=f(y1) (unsat)"),
        ("mbtc_ite_guard_cycle_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (= z (ite (< x y) (f x) (f y))))
(assert (= y (ite (< (f x) (f y)) x y)))
(assert (<= x y))
(assert (distinct z (f y)))
(check-sat)
(exit)
""", "Nested ite guard coupling LRA and UF: if x<y then z=f(x)!=f(y); if f(x)<f(y) then y=x! (unsat? wait: check f(x)>f(y))"),
        ("mbtc_ite_guard_tight_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (= z (ite (< x y) (f x) (f y))))
(assert (=> (< x y) (= (f x) (f y))))
(assert (<= x y))
(assert (distinct z (f y)))
(check-sat)
(exit)
""", "ite + implication forces z=f(y) in both branches (unsat)"),
        ("mbtc_disj_diff_4_unsat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real)
(declare-fun f (Real) Real)
; Every pair in {a,b,c,d} is squeezed into {0, 1, 2} via disjunctions, yet 4 distinct f-values!
(assert (or (= a 0) (= a 1) (= a 2)))
(assert (or (= b 0) (= b 1) (= b 2)))
(assert (or (= c 0) (= c 1) (= c 2)))
(assert (or (= d 0) (= d 1) (= d 2)))
(assert (distinct (f a) (f b) (f c) (f d)))
(check-sat)
(exit)
""", "4 vars in {0,1,2} with 4-way distinct f-values (unsat)"),
        ("mbtc_5var_tight_sep_sat", """
(set-logic QF_UFLRA)
(declare-const a Real) (declare-const b Real) (declare-const c Real) (declare-const d Real) (declare-const e Real)
(declare-fun f (Real) Real)
(assert (<= 0 a)) (assert (<= a (/ 1 100)))
(assert (<= 0 b)) (assert (<= b (/ 1 100)))
(assert (<= 0 c)) (assert (<= c (/ 1 100)))
(assert (<= 0 d)) (assert (<= d (/ 1 100)))
(assert (<= 0 e)) (assert (<= e (/ 1 100)))
(assert (distinct (f a) (f b) (f c) (f d) (f e)))
(assert (= (+ (f a) (f b)) (+ (f c) (f d))))
(check-sat)
(get-model)
(exit)
""", "5 vars in [0, 1/100] with 5-way distinct f-values + linear relation (sat)"),
    ]
    # Note: let's fix mbtc_ite_guard_cycle_unsat -> it's actually sat if f(x)>f(y)!
    # Make it genuinely sat with (get-model), so we have 4 unsat + 4 sat in MBTC!
    mbtc_cases[4] = ("mbtc_ite_guard_cycle_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (= z (ite (< x y) (f x) (f y))))
(assert (= y (ite (< (f x) (f y)) x y)))
(assert (<= x y))
(assert (distinct z (f y)))
(check-sat)
(get-model)
(exit)
""", "Nested ite guard coupling LRA+UF forces x<y and f(x)>f(y) (sat)")
    for suf, smt, desc in mbtc_cases:
        add(suf, "mbtc_diseq_split", smt, desc)

    # ------------------------------------------------------------------
    # 4. Mixed-sort U <-> Real <-> Bool cross-theory cycles (6 problems)
    # ------------------------------------------------------------------
    mixed_no = [
        ("cross_u_real_bool_unsat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U)
(declare-fun u2r (U) Real)
(declare-fun r2u (Real) U)
(declare-fun p (U Real) Bool)
; u2r(a) + u2r(b) = 2*u2r(c), u2r(a) <= u2r(c), u2r(b) <= u2r(c) => all equal!
(assert (= (+ (u2r a) (u2r b)) (* 2 (u2r c))))
(assert (<= (u2r a) (u2r c)))
(assert (<= (u2r b) (u2r c)))
(assert (p (r2u (u2r a)) (u2r c)))
(assert (not (p (r2u (u2r b)) (u2r a))))
(check-sat)
(exit)
""", "Cross-sort U->Real->LRA->Real->U->Bool cycle (unsat)"),
        ("cross_u_real_bool_sat", """
(set-logic QF_UFLRA)
(declare-sort U 0)
(declare-const a U) (declare-const b U) (declare-const c U)
(declare-fun u2r (U) Real)
(declare-fun r2u (Real) U)
(declare-fun p (U Real) Bool)
(assert (= (+ (u2r a) (u2r b)) (* 2 (u2r c))))
(assert (<= (u2r a) (u2r c)))
(assert (p (r2u (u2r a)) (u2r c)))
(assert (not (p (r2u (u2r b)) (u2r a))))
(check-sat)
(get-model)
(exit)
""", "Cross-sort U->Real->U->Bool without u2r(b)<=u2r(c) forces u2r(a)<u2r(c)<u2r(b) (sat)"),
        ("cross_bool_card_lra_unsat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun b (Real) Bool)
(declare-fun g (Bool) Real)
; b maps into Bool (size 2), so among b(x), b(y), b(z) at least two are equal!
(assert (< (g (b x)) (g (b y))))
(assert (< (g (b y)) (g (b z))))
(check-sat)
(exit)
""", "Bool cardinality 2 through Real->Bool->Real->LRA strict order (unsat)"),
        ("cross_bool_card_lra_sat", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real)
(declare-fun b (Real) Bool)
(declare-fun g (Bool) Real)
(assert (< (g (b x)) (g (b y))))
(assert (<= x y))
(check-sat)
(get-model)
(exit)
""", "Real->Bool->Real strict order forces x<y and b(x)!=b(y) (sat)"),
        ("cross_two_sorts_lra_unsat", """
(set-logic QF_UFLRA)
(declare-sort A 0) (declare-sort B 0)
(declare-const a1 A) (declare-const a2 A)
(declare-fun f (A) Real)
(declare-fun h (Real) B)
(declare-fun w (B) Real)
(assert (<= (f a1) (f a2)))
(assert (<= (+ (f a2) 1) (+ (f a1) 1)))
(assert (< (w (h (f a1))) (w (h (f a2)))))
(check-sat)
(exit)
""", "A -> Real -> LRA -> Real -> B -> Real strict contradiction (unsat)"),
        ("cross_two_sorts_lra_sat", """
(set-logic QF_UFLRA)
(declare-sort A 0) (declare-sort B 0)
(declare-const a1 A) (declare-const a2 A)
(declare-fun f (A) Real)
(declare-fun h (Real) B)
(declare-fun w (B) Real)
(assert (<= (f a1) (f a2)))
(assert (< (w (h (f a1))) (w (h (f a2)))))
(check-sat)
(get-model)
(exit)
""", "A -> Real -> B -> Real strict separation (sat)"),
    ]
    for suf, smt, desc in mixed_no:
        add(suf, "cross_sort_no", smt, desc)

    # ------------------------------------------------------------------
    # 5. Ackermann-resistant coupled recurrence chains (4 problems)
    # ------------------------------------------------------------------
    for k in [6, 8]:
        for contradict in [True, False]:
            lines = ["(set-logic QF_UFLRA)"]
            for i in range(k + 1):
                lines.append(f"(declare-const x{i} Real) (declare-const y{i} Real)")
            lines.append("(declare-fun f (Real) Real)")
            lines.append("(assert (<= x0 y0))")
            if contradict:
                lines.append("(assert (<= y0 x0))")
            for i in range(1, k + 1):
                lines.append(f"(assert (= x{i} (+ (f x{i-1}) y{i-1})))")
                lines.append(f"(assert (= y{i} (+ (f y{i-1}) x{i-1})))")
            lines.append(f"(assert (< (f x{k}) (f y{k})))")
            lines.append("(check-sat)")
            if not contradict:
                lines.append("(get-model)")
            lines.append("(exit)")
            tag = "unsat" if contradict else "sat"
            add(f"ackermann_rec_{k}_{tag}", "ackermann_chain", "\n".join(lines),
                f"Coupled recurrence UF+LRA chain len={k} ({tag})")

    assert len(probs) == 30, f"Expected 30 T6 problems, got {len(probs)}"
    return probs


def build_t7(Problem: Callable) -> list:
    """T7_UFLIA: 40 Linear Integer Arithmetic + UF (QF_UFLIA) problems."""
    probs: list = []

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t7_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T7_UFLIA", cat, body.strip() + "\n", desc))

    # ------------------------------------------------------------------
    # 1. Integer gaps, Gomory cuts, Branch-and-Bound, Frobenius (10 problems)
    # ------------------------------------------------------------------
    ip_cut_cases = [
        ("int_unit_gap_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (> x 0))
(assert (< x 1))
(check-sat)
(exit)
""", "0 < x < 1 is sat in Real, unsat in Int"),
        ("int_2x_eq_1_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (= (* 2 x) 1))
(check-sat)
(exit)
""", "2x = 1 is unsat in Int"),
        ("gomory_diamond_2d_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
; Unique LP solution (1/2, 1/2), no integer point!
(assert (<= (+ x y) 1))
(assert (>= (+ x y) 1))
(assert (<= (- x y) 0))
(assert (<= (- y x) 0))
(check-sat)
(exit)
""", "2D Gomory diamond: unique Real solution (1/2,1/2), unsat in Int"),
        ("gomory_odd_cycle_3d_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
; LP-feasible at (1/2, 1/2, 1/2) since 2*(3/2)=3, but in Int: x+y+z <= 1 => 2(x+y+z) <= 2 < 3!
(assert (<= (+ x y) 1))
(assert (<= (+ y z) 1))
(assert (<= (+ z x) 1))
(assert (>= (* 2 (+ x y z)) 3))
(check-sat)
(exit)
""", "3D Chvatal-Gomory odd-cycle cut (LP-sat, IP-unsat)"),
        ("gomory_odd_cycle_3d_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(assert (<= (+ x y) 1))
(assert (<= (+ y z) 1))
(assert (<= (+ z x) 1))
(assert (>= (* 2 (+ x y z)) 2))
(assert (>= x 0)) (assert (>= y 0)) (assert (>= z 0))
(check-sat)
(get-model)
(exit)
""", "3D odd-cycle tight IP-feasible at sum=1 (sat)"),
        ("gomory_shifted_triangle_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
; Fractional triangle around (1/2, 1/2): 2x+y >= 2, -2x+y <= 0, y <= 1, x >= 0 -> wait: (1,0) has 2+0=2, -2<=0, 0<=1!
; Instead: 4x + 2y >= 3, 4x - 2y <= 1, -4x + 2y <= -1, y <= 1 -> check:
; 4x-2y <= 1 and 4x-2y >= 1 => 4x-2y = 1 (odd = even, unsat in Int! LP feasible at x=1/2, y=1/2)
(assert (>= (+ (* 4 x) (* 2 y)) 3))
(assert (<= (- (* 4 x) (* 2 y)) 1))
(assert (>= (- (* 4 x) (* 2 y)) 1))
(assert (<= y 1))
(check-sat)
(exit)
""", "Tight 2D Gomory cut (LP feasible at (1/2,1/2), unsat in Int)"),
        ("frobenius_7_11_59_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
; Frobenius number of (7, 11) is 7*11 - 7 - 11 = 59
(assert (>= x 0))
(assert (>= y 0))
(assert (= (+ (* 7 x) (* 11 y)) 59))
(check-sat)
(exit)
""", "Frobenius coin problem 7x + 11y = 59, x,y>=0 (unsat, needs B&B)"),
        ("frobenius_7_11_60_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(assert (>= x 0))
(assert (>= y 0))
(assert (= (+ (* 7 x) (* 11 y)) 60))
(check-sat)
(get-model)
(exit)
""", "Frobenius coin problem 7x + 11y = 60, x,y>=0 (sat, unique x=7, y=1? 49+11=60!)"),
        ("frobenius_6_10_15_29_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
; Classic McNugget-style 3-var Frobenius number of (6, 10, 15) is 29
(assert (>= x 0)) (assert (>= y 0)) (assert (>= z 0))
(assert (= (+ (* 6 x) (* 10 y) (* 15 z)) 29))
(check-sat)
(exit)
""", "3-var Frobenius 6x + 10y + 15z = 29, x,y,z>=0 (unsat)"),
        ("frobenius_6_10_15_31_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(assert (>= x 0)) (assert (>= y 0)) (assert (>= z 0))
(assert (= (+ (* 6 x) (* 10 y) (* 15 z)) 31))
(check-sat)
(get-model)
(exit)
""", "3-var Frobenius 6x + 10y + 15z = 31, x,y,z>=0 (sat: x=1,y=1,z=1)"),
    ]
    for suf, smt, desc in ip_cut_cases:
        add(suf, "ip_cuts_bb", smt, desc)

    # ------------------------------------------------------------------
    # 2. GCD / Diophantine / Euclidean div & mod / CRT (10 problems)
    # ------------------------------------------------------------------
    divmod_cases = [
        ("gcd_dioph_6_9_15_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(assert (= (+ (* 6 x) (* 9 y) (* 15 z)) 1))
(check-sat)
(exit)
""", "GCD(6,9,15)=3 does not divide 1 (unsat)"),
        ("gcd_dioph_4_6_10_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(assert (= (+ (* 4 x) (* (- 6) y) (* 10 z)) 3))
(check-sat)
(exit)
""", "Even linear combination = odd 3 (unsat)"),
        ("gcd_dioph_6_9_15_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(assert (= (+ (* 6 x) (* 9 y) (* 15 z)) 3))
(assert (>= x 0)) (assert (<= x 5))
(check-sat)
(get-model)
(exit)
""", "6x + 9y + 15z = 3 has integer solutions (sat)"),
        ("euclid_neg_divmod_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const q Int) (declare-const r Int)
; SMT-LIB2 Euclidean division: -7 = 3 * (-3) + 2, with 0 <= r < 3
(assert (= x (- 7)))
(assert (= q (div x 3)))
(assert (= r (mod x 3)))
(assert (= q (- 3)))
(assert (= r 2))
(check-sat)
(get-model)
(exit)
""", "Euclidean div/mod on negative dividend: (-7) div 3 = -3, mod = 2 (sat)"),
        ("euclid_neg_mod_trap_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
; Truncating remainder would give -1, but SMT-LIB2 Euclidean mod is always in [0, c-1]
(assert (= x (- 7)))
(assert (= (mod x 3) (- 1)))
(check-sat)
(exit)
""", "Euclidean mod cannot be negative (unsat)"),
        ("euclid_identity_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (distinct x (+ (* 5 (div x 5)) (mod x 5))))
(check-sat)
(exit)
""", "Euclidean division identity x = 5*(x div 5) + (x mod 5) negated (unsat)"),
        ("crt_3_5_7_sat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (>= x 0))
(assert (< x 105))
(assert (= (mod x 3) 2))
(assert (= (mod x 5) 3))
(assert (= (mod x 7) 2))
(check-sat)
(get-model)
(exit)
""", "Chinese Remainder Theorem: x=23 mod 105 (sat)"),
        ("crt_3_5_7_unique_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (>= x 0))
(assert (< x 105))
(assert (= (mod x 3) 2))
(assert (= (mod x 5) 3))
(assert (= (mod x 7) 2))
(assert (distinct x 23))
(check-sat)
(exit)
""", "Chinese Remainder Theorem uniqueness in [0,105) (unsat)"),
        ("crt_inconsistent_4_6_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (= (mod x 4) 1))
(assert (= (mod x 6) 2))
(check-sat)
(exit)
""", "Inconsistent congruences x=1(mod 4) [odd] and x=2(mod 6) [even] (unsat)"),
        ("divmod_linear_coupled_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(assert (= (div x 4) y))
(assert (= (mod x 4) 3))
(assert (= (+ x y) 28))
(check-sat)
(get-model)
(exit)
""", "x = 4y + 3 and x + y = 28 => 5y = 25 => y=5, x=23 (sat)"),
    ]
    for suf, smt, desc in divmod_cases:
        add(suf, "div_mod_gcd", smt, desc)

    # ------------------------------------------------------------------
    # 3. Non-convexity of LIA + UF combination (12 problems)
    # ------------------------------------------------------------------
    uflia_cases = [
        ("nonconvex_1_2_uf_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(declare-fun f (Int) Int)
; Classic non-convexity trap: sat in Real (x=1.5), unsat in Int!
(assert (<= 1 x))
(assert (<= x 2))
(assert (distinct (f x) (f 1)))
(assert (distinct (f x) (f 2)))
(check-sat)
(exit)
""", "Non-convex LIA+UF: 1<=x<=2 with f(x)!=f(1), f(x)!=f(2) (unsat in Int)"),
        ("nonconvex_1_3_uf_sat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(declare-fun f (Int) Int)
(assert (<= 1 x))
(assert (<= x 3))
(assert (distinct (f x) (f 1)))
(assert (distinct (f x) (f 2)))
(check-sat)
(get-model)
(exit)
""", "1<=x<=3 with f(x)!=f(1), f(x)!=f(2) forces x=3 (sat)"),
        ("nonconvex_pigeon_3_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(declare-fun f (Int) Int)
(assert (<= 0 x)) (assert (<= x 2))
(assert (<= 0 y)) (assert (<= y 2))
(assert (<= 0 z)) (assert (<= z 2))
(assert (distinct (f x) (f y) (f z) (f 0)))
(check-sat)
(exit)
""", "3 Ints in {0,1,2} cannot produce 4 distinct f-values with f(0) (unsat)"),
        ("nonconvex_pigeon_2_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
(assert (<= 0 x)) (assert (<= x 2))
(assert (<= 0 y)) (assert (<= y 2))
(assert (distinct (f x) (f y) (f 0)))
(assert (< (f x) (f y)))
(check-sat)
(get-model)
(exit)
""", "x,y in {0,1,2} with distinct f(x),f(y),f(0) forces {x,y}={1,2} (sat)"),
        ("int_squeeze_uf_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
; x < y < x+2 forces y = x+1 in Int (not in Real!)
(assert (< x y))
(assert (< y (+ x 2)))
(assert (distinct (f y) (f (+ x 1))))
(check-sat)
(exit)
""", "Integer squeeze x < y < x+2 => y=x+1 => f(y)=f(x+1) (unsat)"),
        ("int_squeeze_uf_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
(assert (< x y))
(assert (<= y (+ x 2)))
(assert (distinct (f y) (f (+ x 1))))
(check-sat)
(get-model)
(exit)
""", "x < y <= x+2 with f(y)!=f(x+1) forces y=x+2 (sat)"),
        ("int_strict_0_2_uf_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(declare-fun f (Int) Int)
(assert (< 0 x))
(assert (< x 2))
(assert (< (f x) (f 1)))
(check-sat)
(exit)
""", "0 < x < 2 forces x=1 => f(x)=f(1) contradicts f(x)<f(1) (unsat)"),
        ("int_sum_nonconvex_uf_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
; x>=0, y>=0, x+y=1 => (x=0,y=1) or (x=1,y=0) => either x=0 or y=0!
(assert (>= x 0)) (assert (>= y 0))
(assert (= (+ x y) 1))
(assert (distinct (f x) (f 0)))
(assert (distinct (f y) (f 0)))
(check-sat)
(exit)
""", "x+y=1, x,y>=0 => x=0 or y=0, contradicting f(x)!=f(0) & f(y)!=f(0) (unsat)"),
        ("int_sum_nonconvex_uf_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
(assert (>= x 0)) (assert (>= y 0))
(assert (= (+ x y) 2))
(assert (distinct (f x) (f 0)))
(assert (distinct (f y) (f 0)))
(check-sat)
(get-model)
(exit)
""", "x+y=2, x,y>=0 with f(x)!=f(0), f(y)!=f(0) forces x=1, y=1 (sat)"),
        ("divmod_uf_nonconvex_unsat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(declare-fun f (Int) Int)
(assert (>= x 0)) (assert (< x 4))
(assert (= (mod x 2) 0))
(assert (distinct (f x) (f 0)))
(assert (distinct (f x) (f 2)))
(check-sat)
(exit)
""", "Even x in [0,4) must be 0 or 2 -> UF contradiction (unsat)"),
        ("divmod_uf_nonconvex_sat", """
(set-logic QF_UFLIA)
(declare-const x Int)
(declare-fun f (Int) Int)
(assert (>= x 0)) (assert (< x 6))
(assert (= (mod x 2) 0))
(assert (distinct (f x) (f 0)))
(assert (distinct (f x) (f 2)))
(check-sat)
(get-model)
(exit)
""", "Even x in [0,6) with f(x)!=f(0),f(2) forces x=4 (sat)"),
        ("uflia_pingpong_sat", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(declare-fun f (Int) Int)
(declare-fun g (Int) Int)
(assert (< 0 x)) (assert (< x 3))
(assert (< 0 y)) (assert (< y 3))
(assert (distinct (f x) (f y)))
(assert (< (f x) z)) (assert (< z (+ (f x) 2)))
(assert (= (g z) (g (+ (f x) 1))))
(check-sat)
(get-model)
(exit)
""", "Multi-step UFLIA: x,y in {1,2}, f(x)!=f(y), z=f(x)+1 (sat)"),
    ]
    for suf, smt, desc in uflia_cases:
        add(suf, "uflia_nonconvex", smt, desc)

    # ------------------------------------------------------------------
    # 4. Combinatorial LIA: coloring, N-queens, scheduling, big-int (8 problems)
    # ------------------------------------------------------------------
    # 3-coloring of K4 (unsat) & C5 (sat)
    add("k4_3color_unsat", "comb_lia", """
(set-logic QF_UFLIA)
(declare-const c0 Int) (declare-const c1 Int) (declare-const c2 Int) (declare-const c3 Int)
(assert (and (<= 1 c0) (<= c0 3)))
(assert (and (<= 1 c1) (<= c1 3)))
(assert (and (<= 1 c2) (<= c2 3)))
(assert (and (<= 1 c3) (<= c3 3)))
(assert (distinct c0 c1 c2 c3))
(check-sat)
(exit)
""", "3-coloring of K4 (unsat)")

    add("c5_3color_sat", "comb_lia", """
(set-logic QF_UFLIA)
(declare-const c0 Int) (declare-const c1 Int) (declare-const c2 Int) (declare-const c3 Int) (declare-const c4 Int)
(assert (and (<= 1 c0) (<= c0 3)))
(assert (and (<= 1 c1) (<= c1 3)))
(assert (and (<= 1 c2) (<= c2 3)))
(assert (and (<= 1 c3) (<= c3 3)))
(assert (and (<= 1 c4) (<= c4 3)))
(assert (distinct c0 c1)) (assert (distinct c1 c2)) (assert (distinct c2 c3))
(assert (distinct c3 c4)) (assert (distinct c4 c0))
(check-sat)
(get-model)
(exit)
""", "3-coloring of odd cycle C5 (sat)")

    # 3-queens (unsat) & 4-queens (sat)
    for n, ask_model in [(3, False), (4, True)]:
        lines = ["(set-logic QF_UFLIA)"]
        for i in range(n):
            lines.append(f"(declare-const q{i} Int)")
            lines.append(f"(assert (<= 0 q{i})) (assert (< q{i} {n}))")
        lines.append(f"(assert (distinct {' '.join(f'q{i}' for i in range(n))}))")
        lines.append(f"(assert (distinct {' '.join(f'(+ q{i} {i})' for i in range(n))}))")
        lines.append(f"(assert (distinct {' '.join(f'(- q{i} {i})' for i in range(n))}))")
        lines.append("(check-sat)")
        if ask_model:
            lines.append("(get-model)")
        lines.append("(exit)")
        tag = "sat" if ask_model else "unsat"
        add(f"nqueens_{n}_{tag}", "comb_lia", "\n".join(lines), f"{n}-Queens in QF_UFLIA ({tag})")

    # Integer disjunctive scheduling (sat + unsat)
    add("int_sched_tight_unsat", "comb_lia", """
(set-logic QF_UFLIA)
(declare-const s0 Int) (declare-const s1 Int) (declare-const s2 Int) (declare-const s3 Int)
; 4 unit-2 jobs in integer slots [0, 7] => need 8 units, impossible!
(assert (and (<= 0 s0) (<= (+ s0 2) 7)))
(assert (and (<= 0 s1) (<= (+ s1 2) 7)))
(assert (and (<= 0 s2) (<= (+ s2 2) 7)))
(assert (and (<= 0 s3) (<= (+ s3 2) 7)))
(assert (or (<= (+ s0 2) s1) (<= (+ s1 2) s0)))
(assert (or (<= (+ s0 2) s2) (<= (+ s2 2) s0)))
(assert (or (<= (+ s0 2) s3) (<= (+ s3 2) s0)))
(assert (or (<= (+ s1 2) s2) (<= (+ s2 2) s1)))
(assert (or (<= (+ s1 2) s3) (<= (+ s3 2) s1)))
(assert (or (<= (+ s2 2) s3) (<= (+ s3 2) s2)))
(check-sat)
(exit)
""", "Integer disjunctive scheduling 4x2 in horizon 7 (unsat)")

    add("int_sched_tight_sat", "comb_lia", """
(set-logic QF_UFLIA)
(declare-const s0 Int) (declare-const s1 Int) (declare-const s2 Int) (declare-const s3 Int)
; 4 jobs of duration 2 in horizon 8 => tight integer packing!
(assert (and (<= 0 s0) (<= (+ s0 2) 8)))
(assert (and (<= 0 s1) (<= (+ s1 2) 8)))
(assert (and (<= 0 s2) (<= (+ s2 2) 8)))
(assert (and (<= 0 s3) (<= (+ s3 2) 8)))
(assert (or (<= (+ s0 2) s1) (<= (+ s1 2) s0)))
(assert (or (<= (+ s0 2) s2) (<= (+ s2 2) s0)))
(assert (or (<= (+ s0 2) s3) (<= (+ s3 2) s0)))
(assert (or (<= (+ s1 2) s2) (<= (+ s2 2) s1)))
(assert (or (<= (+ s1 2) s3) (<= (+ s3 2) s1)))
(assert (or (<= (+ s2 2) s3) (<= (+ s3 2) s2)))
(assert (< s0 s1))
(check-sat)
(get-model)
(exit)
""", "Integer disjunctive scheduling 4x2 in horizon 8 (sat)")

    # BigInt (> 2^64) exact integer arithmetic (sat + unsat)
    add("bigint_system_sat", "comb_lia", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(assert (= (+ x y) 100000000000000000000000000001))
(assert (= (- x y) 1))
(check-sat)
(get-model)
(exit)
""", "Arbitrary-precision BigInt (>2^64) exact system (sat)")

    add("bigint_parity_unsat", "comb_lia", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(assert (= (+ (* 2 x) (* 2 y)) 100000000000000000000000000001))
(check-sat)
(exit)
""", "Arbitrary-precision BigInt (>2^64) even=odd parity (unsat)")

    assert len(probs) == 40, f"Expected 40 T7 problems, got {len(probs)}"
    return probs


def build_t8(Problem: Callable) -> list:
    """T8_AUFLIA: 35 Theory of Arrays + UF + LIA (QF_AUFLIA) problems."""
    probs: list = []

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t8_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T8_AUFLIA", cat, body.strip() + "\n", desc))

    # ------------------------------------------------------------------
    # 1. Read-Over-Write (McCarthy ROW1 & ROW2) fundamentals (8 problems)
    # ------------------------------------------------------------------
    row_cases = [
        ("row1_basic_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const v Int)
(assert (distinct (select (store a i v) i) v))
(check-sat)
(exit)
""", "ROW1: select(store(a,i,v), i) != v (unsat)"),
        ("row2_basic_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int) (declare-const v Int)
(assert (distinct i j))
(assert (distinct (select (store a i v) j) (select a j)))
(check-sat)
(exit)
""", "ROW2: i!=j => select(store(a,i,v), j) = select(a, j) (unsat)"),
        ("row_disj_split_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int) (declare-const v Int)
; Whether i=j or i!=j, select(store(a,i,v), j) must equal v or select(a,j)
(assert (distinct (select (store a i v) j) v))
(assert (distinct (select (store a i v) j) (select a j)))
(check-sat)
(exit)
""", "Disjunctive ROW split without knowing i=j vs i!=j (unsat)"),
        ("row_disj_split_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int) (declare-const v Int)
(assert (distinct (select (store a i v) j) v))
(assert (= (select (store a i v) j) 10))
(assert (= v 20))
(check-sat)
(get-model)
(exit)
""", "Disjunctive ROW forces i!=j and a[j]=10 (sat)"),
        ("row_overwrite_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int)
(assert (= (select (store (store a i 1) i 2) i) 1))
(check-sat)
(exit)
""", "Double store at same index overwrites first value (unsat)"),
        ("row_overwrite_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int)
(assert (= (select (store (store a i 1) j 2) i) 1))
(check-sat)
(get-model)
(exit)
""", "Double store preserves 1 at i iff i!=j (sat)"),
        ("row_chain4_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int)
(assert (let ((b (store (store (store (store a i 10) (+ i 1) 20) (+ i 2) 30) (+ i 3) 40)))
          (distinct (+ (select b i) (select b (+ i 2))) 40)))
(check-sat)
(exit)
""", "4-deep chained store with arithmetic indices (unsat)"),
        ("row_chain4_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const k Int)
(assert (let ((b (store (store (store (store a i 10) (+ i 1) 20) (+ i 2) 30) (+ i 3) 40)))
          (and (= (select b k) 30) (distinct (select a k) 30))))
(check-sat)
(get-model)
(exit)
""", "4-deep chained store forces k = i+2 (sat)"),
    ]
    for suf, smt, desc in row_cases:
        add(suf, "array_row", smt, desc)

    # ------------------------------------------------------------------
    # 2. Array Extensionality & ite on Arrays (8 problems)
    # ------------------------------------------------------------------
    ext_cases = [
        ("ext_redundant_store_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int)
(assert (distinct (store a i (select a i)) a))
(check-sat)
(exit)
""", "Extensionality: store(a, i, select(a, i)) = a (unsat)"),
        ("ext_commute_distinct_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int) (declare-const u Int) (declare-const v Int)
(assert (distinct i j))
(assert (distinct (store (store a i u) j v) (store (store a j v) i u)))
(check-sat)
(exit)
""", "Extensionality: stores at distinct indices commute (unsat)"),
        ("ext_commute_forces_neq_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int)
(assert (= (store (store a i 1) j 2) (store (store a j 2) i 1)))
(check-sat)
(get-model)
(exit)
""", "Commuting stores with distinct values 1!=2 forces i!=j (sat)"),
        ("ext_overwrite_absorb_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const u Int) (declare-const v Int)
(assert (distinct (store (store a i u) i v) (store a i v)))
(check-sat)
(exit)
""", "Extensionality: store(store(a,i,u),i,v) = store(a,i,v) (unsat)"),
        ("ext_witness_diff_index_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(assert (distinct a b))
(assert (= (select a 0) (select b 0)))
(assert (= (select a 1) (select b 1)))
(assert (= (select a 2) (select b 2)))
(check-sat)
(get-model)
(exit)
""", "Extensionality witness: a != b while agreeing on 0,1,2 (sat)"),
        ("ext_bool_index_2_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Bool Int)) (declare-const b (Array Bool Int))
; Bool index has only 2 elements: agreeing on true and false forces a = b!
(assert (= (select a true) (select b true)))
(assert (= (select a false) (select b false)))
(assert (distinct a b))
(check-sat)
(exit)
""", "Extensionality over finite Bool index sort: agree on true/false => a=b (unsat)"),
        ("ext_ite_array_unsat", """
(set-logic QF_AUFLIA)
(declare-const c Bool)
(declare-const a (Array Int Int))
(declare-const i Int)
(assert (= (select (ite c (store a i 1) (store a i 2)) i) 3))
(check-sat)
(exit)
""", "ite over Array stores 1 or 2, cannot read 3 (unsat)"),
        ("ext_ite_array_sat", """
(set-logic QF_AUFLIA)
(declare-const c Bool)
(declare-const a (Array Int Int))
(declare-const i Int)
(assert (= (select (ite c (store a i 1) (store a i 2)) i) 2))
(assert (= (select a i) 0))
(check-sat)
(get-model)
(exit)
""", "ite over Array selects else branch (c=false) (sat)"),
    ]
    for suf, smt, desc in ext_cases:
        add(suf, "array_extensionality", smt, desc)

    # ------------------------------------------------------------------
    # 3. Arrays + LIA (sorting, swap, non-convexity, mod, 2D arrays) (9 problems)
    # ------------------------------------------------------------------
    arr_lia = [
        ("arr_sorted_break_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(assert (<= (select a 0) (select a 1)))
(assert (<= (select a 1) (select a 2)))
(assert (= b (store a 1 (- (select a 0) 1))))
(assert (<= (select b 0) (select b 1)))
(check-sat)
(exit)
""", "Storing a[0]-1 at index 1 breaks b[0]<=b[1] (unsat)"),
        ("arr_swap_sum_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const j Int)
(assert (= b (store (store a i (select a j)) j (select a i))))
(assert (distinct (+ (select b i) (select b j)) (+ (select a i) (select a j))))
(check-sat)
(exit)
""", "Array swap preserves a[i]+a[j] for all i,j including i=j (unsat)"),
        ("arr_swap_order_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const j Int)
(assert (< i j))
(assert (> (select a i) (select a j)))
(assert (= b (store (store a i (select a j)) j (select a i))))
(assert (< (select b i) (select b j)))
(check-sat)
(get-model)
(exit)
""", "Swapping out-of-order pair restores b[i] < b[j] (sat)"),
        ("arr_nonconvex_range_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const k Int)
(assert (<= 0 k)) (assert (<= k 1))
(assert (= b (store (store a 0 10) 1 20)))
(assert (distinct (select b k) 10))
(assert (distinct (select b k) 20))
(check-sat)
(exit)
""", "Non-convex Int k in {0,1} reading from stored array (unsat)"),
        ("arr_int_gap_row1_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int)
(assert (< 0 i)) (assert (< i 2))
(assert (= b (store a 1 99)))
(assert (distinct (select b i) 99))
(check-sat)
(exit)
""", "Int gap 0 < i < 2 forces i=1 -> ROW1 b[i]=99 (unsat)"),
        ("arr_mod_index_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const x Int)
(assert (= b (store (store a 0 5) 1 7)))
(assert (< (select b (mod x 2)) 5))
(check-sat)
(exit)
""", "Array indexed by (mod x 2) in {0,1} must read >= 5 (unsat)"),
        ("arr_mod_index_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const x Int)
(assert (= b (store (store a 0 5) 1 7)))
(assert (= (select b (mod x 2)) 7))
(assert (> x 10))
(check-sat)
(get-model)
(exit)
""", "Array indexed by (mod x 2) reading 7 forces odd x > 10 (sat)"),
        ("arr_2d_nested_unsat", """
(set-logic QF_AUFLIA)
(declare-const m (Array Int (Array Int Int)))
(declare-const m2 (Array Int (Array Int Int)))
(declare-const i Int) (declare-const j Int)
(assert (= m2 (store m i (store (select m i) j 42))))
(assert (distinct (select (select m2 i) j) 42))
(check-sat)
(exit)
""", "2D nested array (Array Int (Array Int Int)) ROW1 (unsat)"),
        ("arr_2d_nested_sat", """
(set-logic QF_AUFLIA)
(declare-const m (Array Int (Array Int Int)))
(declare-const m2 (Array Int (Array Int Int)))
(declare-const i Int) (declare-const j Int) (declare-const k Int)
(assert (= m2 (store m i (store (select m i) j 42))))
(assert (= (select (select m2 i) j) 42))
(assert (distinct (select (select m2 i) k) 42))
(check-sat)
(get-model)
(exit)
""", "2D nested array with distinct column k != j (sat)"),
    ]
    for suf, smt, desc in arr_lia:
        add(suf, "array_lia", smt, desc)

    # ------------------------------------------------------------------
    # 4. Full 3-theory combination: Arrays + UF + LIA (10 problems)
    # ------------------------------------------------------------------
    auflia_3 = [
        ("ext_to_uf_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int)
(declare-fun h ((Array Int Int)) Int)
; b = store(a, i, a[i]) => b = a by extensionality => h(b) = h(a) by UF!
(assert (= b (store a i (select a i))))
(assert (distinct (h a) (h b)))
(check-sat)
(exit)
""", "Extensionality a=b triggers UF h(a)=h(b) (unsat)"),
        ("ext_to_uf_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const v Int)
(declare-fun h ((Array Int Int)) Int)
(assert (= b (store a i v)))
(assert (distinct (h a) (h b)))
(check-sat)
(get-model)
(exit)
""", "h(a)!=h(store(a,i,v)) forces a!=b hence v!=select(a,i) (sat)"),
        ("uf_returning_array_unsat", """
(set-logic QF_AUFLIA)
(declare-const x Int) (declare-const k Int)
(declare-fun mem (Int) (Array Int Int))
(assert (< 0 x)) (assert (< x 2))
(assert (distinct (select (mem x) k) (select (mem 1) k)))
(check-sat)
(exit)
""", "Int gap x=1 -> UF returning Array mem(x)=mem(1) -> equal select (unsat)"),
        ("uf_returning_array_sat", """
(set-logic QF_AUFLIA)
(declare-const x Int) (declare-const y Int) (declare-const k Int)
(declare-fun mem (Int) (Array Int Int))
(assert (distinct (select (mem x) k) (select (mem y) k)))
(assert (<= 0 x)) (assert (<= x 1))
(assert (<= 0 y)) (assert (<= y 1))
(check-sat)
(get-model)
(exit)
""", "UF returning Array forces x!=y in {0,1} (sat)"),
        ("uf_index_into_array_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const x Int) (declare-const y Int)
(declare-fun idx (Int) Int)
(assert (<= x y)) (assert (<= y x))
(assert (distinct (select (store a (idx x) 7) (idx y)) 7))
(check-sat)
(exit)
""", "LIA x=y -> UF idx(x)=idx(y) -> Array ROW1 = 7 (unsat)"),
        ("array_val_to_uf_to_lia_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(declare-fun f (Int) Int)
(assert (= b (store a x y)))
(assert (< (- x 1) z)) (assert (< z (+ x 1)))
(assert (< (f (select b z)) (f y)))
(check-sat)
(exit)
""", "LIA z=x -> Array b[z]=y -> UF f(b[z])=f(y) -> LIA < contradiction (unsat)"),
        ("array_uf_pingpong_unsat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const j Int)
(declare-fun f (Int) Int)
(assert (= b (store a i 10)))
(assert (= (f i) (f j)))
(assert (distinct i j))
(assert (= (select a j) 10))
(assert (< (f (select b j)) (f (select b i))))
(check-sat)
(exit)
""", "ROW2 b[j]=a[j]=10, ROW1 b[i]=10 => b[j]=b[i] => f(b[j])=f(b[i]) (unsat)"),
        ("array_uf_pingpong_sat", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const j Int)
(declare-fun f (Int) Int)
(assert (= b (store a i 10)))
(assert (distinct i j))
(assert (< (f (select b j)) (f (select b i))))
(check-sat)
(get-model)
(exit)
""", "f(b[j]) < f(b[i]) with i!=j forces a[j] != 10 (sat)"),
        ("array_uninterp_sort_unsat", """
(set-logic QF_AUFLIA)
(declare-sort Addr 0)
(declare-const m (Array Addr Int))
(declare-const p Addr) (declare-const q Addr)
(declare-fun next (Addr) Addr)
(assert (= p q))
(assert (< (select (store m (next p) 5) (next q)) 5))
(check-sat)
(exit)
""", "Array indexed by uninterpreted sort Addr + UF next (unsat)"),
        ("array_uninterp_sort_sat", """
(set-logic QF_AUFLIA)
(declare-sort Addr 0)
(declare-const m (Array Addr Int))
(declare-const p Addr) (declare-const q Addr)
(declare-fun next (Addr) Addr)
(assert (distinct (select (store m (next p) 5) (next q)) 5))
(assert (= (select m (next q)) 9))
(check-sat)
(get-model)
(exit)
""", "Array indexed by uninterpreted sort Addr forces next(p)!=next(q) hence p!=q (sat)"),
    ]
    for suf, smt, desc in auflia_3:
        add(suf, "auflia_combined", smt, desc)

    assert len(probs) == 35, f"Expected 35 T8 problems, got {len(probs)}"
    return probs


def build_t9(Problem: Callable) -> list:
    """T9_HARD_INC: 25 hard incremental push/pop/reset + get-model problems."""
    probs: list = []

    def add(suffix: str, cat: str, body: str, desc: str) -> None:
        pid = f"t9_{len(probs)+1:03d}_{suffix}"
        probs.append(Problem(pid, "T9_HARD_INC", cat, body.strip() + "\n", desc))

    # ------------------------------------------------------------------
    # 1. Incremental QF_UFLIA (8 problems)
    # ------------------------------------------------------------------
    inc_lia = [
        ("inc_lia_gomory_pop", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(assert (<= (+ x y) 1))
(assert (<= (- x y) 0))
(assert (<= (- y x) 0))
(check-sat)
(get-model)
(push 1)
(assert (>= (+ x y) 1))
(check-sat)
(pop 1)
(assert (>= (+ x y) 0))
(check-sat)
(get-model)
(exit)
""", "Incremental Gomory cut push (unsat) -> pop -> recover integer model (sat)"),
        ("inc_lia_odd_cycle_pop", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
(assert (<= (+ x y) 1))
(assert (<= (+ y z) 1))
(assert (<= (+ z x) 1))
(push 1)
(assert (>= (* 2 (+ x y z)) 3))
(check-sat)
(pop 1)
(push 1)
(assert (>= (* 2 (+ x y z)) 2))
(assert (>= x 0)) (assert (>= y 0)) (assert (>= z 0))
(check-sat)
(get-model)
(pop 1)
(exit)
""", "Incremental 3D odd-cycle cut push/pop"),
        ("inc_lia_frobenius_probes", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(assert (>= x 0)) (assert (>= y 0))
(push 1)
(assert (= (+ (* 3 x) (* 5 y)) 7))
(check-sat)
(pop 1)
(push 1)
(assert (= (+ (* 3 x) (* 5 y)) 8))
(check-sat)
(get-model)
(pop 1)
(push 1)
(assert (= (+ (* 3 x) (* 5 y)) 4))
(check-sat)
(pop 1)
(push 1)
(assert (= (+ (* 3 x) (* 5 y)) 11))
(check-sat)
(get-model)
(pop 1)
(exit)
""", "Incremental Frobenius 3x+5y = 7(unsat), 8(sat), 4(unsat), 11(sat)"),
        ("inc_lia_divmod_crt", """
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (>= x 0)) (assert (< x 30))
(assert (= (mod x 2) 1))
(check-sat)
(get-model)
(push 1)
(assert (= (mod x 4) 2))
(check-sat)
(pop 1)
(push 1)
(assert (= (mod x 3) 2))
(assert (= (mod x 5) 4))
(check-sat)
(get-model)
(pop 1)
(exit)
""", "Incremental CRT probing with mod constraints"),
        ("inc_uflia_nonconvex_pop", """
(set-logic QF_UFLIA)
(declare-const x Int)
(declare-fun f (Int) Int)
(assert (<= 1 x))
(assert (distinct (f x) (f 1)))
(assert (distinct (f x) (f 2)))
(push 1)
(assert (<= x 2))
(check-sat)
(pop 1)
(push 1)
(assert (<= x 3))
(check-sat)
(get-model)
(pop 1)
(exit)
""", "Incremental non-convexity: push x<=2 (unsat) -> pop -> push x<=3 (sat at x=3)"),
        ("inc_uflia_squeeze_nested", """
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
(assert (< x y))
(assert (distinct (f y) (f (+ x 1))))
(check-sat)
(get-model)
(push 1)
(assert (< y (+ x 2)))
(check-sat)
(pop 1)
(push 1)
(assert (<= y (+ x 2)))
(check-sat)
(get-model)
(push 1)
(assert (distinct y (+ x 2)))
(check-sat)
(pop 2)
(check-sat)
(get-model)
(exit)
""", "Nested push/pop with integer squeeze into UF"),
        ("inc_lia_gcd_redeclare", """
(set-logic QF_UFLIA)
(push 1)
(declare-const x Int) (declare-const y Int)
(assert (= (+ (* 4 x) (* 6 y)) 3))
(check-sat)
(pop 1)
(declare-const x Int) (declare-const y Int)
(assert (= (+ (* 4 x) (* 6 y)) 2))
(assert (>= x 0)) (assert (<= x 5))
(check-sat)
(get-model)
(exit)
""", "GCD unsat inside push -> pop -> redeclare sat"),
        ("inc_lia_coloring_relax", """
(set-logic QF_UFLIA)
(declare-const c0 Int) (declare-const c1 Int) (declare-const c2 Int) (declare-const c3 Int)
(assert (and (<= 1 c0) (<= c0 3)))
(assert (and (<= 1 c1) (<= c1 3)))
(assert (and (<= 1 c2) (<= c2 3)))
(assert (and (<= 1 c3) (<= c3 3)))
(assert (distinct c0 c1)) (assert (distinct c1 c2)) (assert (distinct c2 c3))
(assert (distinct c3 c0)) (assert (distinct c0 c2))
(check-sat)
(get-model)
(push 1)
(assert (distinct c1 c3))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "3-coloring K4 minus edge (sat) -> push final edge (unsat) -> pop (sat)"),
    ]
    for suf, smt, desc in inc_lia:
        add(suf, "inc_uflia", smt, desc)

    # ------------------------------------------------------------------
    # 2. Incremental QF_AUFLIA (8 problems)
    # ------------------------------------------------------------------
    inc_arr = [
        ("inc_arr_row_pop", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int)
(assert (= (select a j) 10))
(assert (= (select (store a i 20) j) 10))
(check-sat)
(get-model)
(push 1)
(assert (= i j))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "Array ROW2 sat -> push i=j (unsat) -> pop (sat)"),
        ("inc_arr_ext_pop", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const v Int)
(assert (= b (store a i v)))
(assert (distinct a b))
(check-sat)
(get-model)
(push 1)
(assert (= v (select a i)))
(check-sat)
(pop 1)
(assert (= v (+ (select a i) 1)))
(check-sat)
(get-model)
(exit)
""", "Array extensionality: push v=a[i] (unsat) -> pop -> v=a[i]+1 (sat)"),
        ("inc_arr_nested_stores", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int) (declare-const j Int)
(push 1)
(declare-const b (Array Int Int))
(assert (= b (store a i 10)))
(push 1)
(assert (= i j))
(assert (distinct (select b j) 10))
(check-sat)
(pop 1)
(assert (distinct i j))
(assert (= (select b j) 5))
(check-sat)
(get-model)
(pop 1)
(assert (= (select a 0) 99))
(check-sat)
(get-model)
(exit)
""", "2-level nested push/pop with scoped array declaration"),
        ("inc_arr_uf_ext_pop", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const v Int)
(declare-fun h ((Array Int Int)) Int)
(assert (= b (store a i v)))
(assert (distinct (h a) (h b)))
(check-sat)
(get-model)
(push 1)
(assert (= v (select a i)))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "Incremental Array extensionality + UF h(a)!=h(b)"),
        ("inc_arr_redeclare_sort", """
(set-logic QF_AUFLIA)
(push 1)
(declare-const a (Array Int Int))
(assert (= (select (store a 1 42) 1) 42))
(check-sat)
(get-model)
(pop 1)
(declare-const a (Array Bool Int))
(assert (= (select a true) 7))
(assert (= (select a false) 8))
(check-sat)
(get-model)
(exit)
""", "Redeclare array with different index sort after pop"),
        ("inc_arr_2d_pop", """
(set-logic QF_AUFLIA)
(declare-const m (Array Int (Array Int Int)))
(declare-const m2 (Array Int (Array Int Int)))
(declare-const i Int) (declare-const j Int) (declare-const k Int)
(assert (= m2 (store m i (store (select m i) j 42))))
(push 1)
(assert (= j k))
(assert (distinct (select (select m2 i) k) 42))
(check-sat)
(pop 1)
(assert (distinct (select (select m2 i) k) 42))
(check-sat)
(get-model)
(exit)
""", "Incremental 2D nested array push j=k (unsat) -> pop (sat)"),
        ("inc_arr_swap_probes", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const j Int)
(assert (= b (store (store a i (select a j)) j (select a i))))
(push 1)
(assert (distinct (+ (select b i) (select b j)) (+ (select a i) (select a j))))
(check-sat)
(pop 1)
(push 1)
(assert (distinct a b))
(assert (= i j))
(check-sat)
(pop 1)
(assert (distinct a b))
(check-sat)
(get-model)
(exit)
""", "Incremental array swap probes: sum invariant (unsat), i=j (unsat), a!=b (sat)"),
        ("inc_arr_nonconvex_pop", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const k Int)
(assert (= b (store (store a 0 10) 1 20)))
(assert (<= 0 k))
(assert (distinct (select b k) 10))
(assert (distinct (select b k) 20))
(push 1)
(assert (<= k 1))
(check-sat)
(pop 1)
(assert (<= k 2))
(check-sat)
(get-model)
(exit)
""", "Incremental array + Int non-convexity: k<=1 (unsat) -> pop -> k<=2 (sat at k=2)"),
    ]
    for suf, smt, desc in inc_arr:
        add(suf, "inc_auflia", smt, desc)

    # ------------------------------------------------------------------
    # 3. Deep incremental QF_UFLRA Nelson-Oppen + cross-logic reset (5 problems)
    # ------------------------------------------------------------------
    inc_no = [
        ("inc_no_farkas_pop", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (<= (+ x z) 5))
(assert (<= (- y z) 1))
(assert (>= (+ x y) 6))
(assert (>= x y))
(assert (distinct (f x) (f y)))
(check-sat)
(get-model)
(push 1)
(assert (<= x 3))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "Incremental Farkas-entailed NO equality push x<=3 (unsat) -> pop (sat)"),
        ("inc_no_4round_pop", """
(set-logic QF_UFLRA)
(declare-const x0 Real) (declare-const y0 Real)
(declare-const x1 Real) (declare-const y1 Real)
(declare-const x2 Real) (declare-const y2 Real)
(declare-fun f (Real) Real) (declare-fun g (Real) Real)
(assert (<= x0 y0))
(assert (= x1 (+ (f x0) 1))) (assert (= y1 (+ (f y0) 1)))
(assert (= x2 (+ (g x1) 2))) (assert (= y2 (+ (g y1) 2)))
(assert (< (f x2) (f y2)))
(check-sat)
(get-model)
(push 1)
(assert (<= y0 x0))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "Incremental 4-round NO chain push y0<=x0 (unsat) -> pop (sat)"),
        ("inc_no_mbtc_pigeon_pop", """
(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun f (Real) Real)
(assert (or (= x 1) (= x 2) (= x 3)))
(assert (or (= y 1) (= y 2) (= y 3)))
(assert (or (= z 1) (= z 2) (= z 3)))
(assert (distinct (f x) (f y) (f z)))
(check-sat)
(get-model)
(push 1)
(assert (distinct x 3)) (assert (distinct y 3)) (assert (distinct z 3))
(check-sat)
(pop 1)
(check-sat)
(get-model)
(exit)
""", "Incremental MBTC pigeonhole: push exclude 3 (unsat) -> pop (sat)"),
        ("inc_reset_all_3_logics", """
(set-logic QF_UFLRA)
(declare-const x Real)
(assert (< 0 x)) (assert (< x 1))
(check-sat)
(get-model)
(reset)
(set-logic QF_UFLIA)
(declare-const x Int)
(assert (< 0 x)) (assert (< x 1))
(check-sat)
(reset)
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const i Int)
(assert (= (select (store a i 7) i) 7))
(check-sat)
(get-model)
(exit)
""", "Cross-logic (reset): QF_UFLRA (sat) -> QF_UFLIA (unsat) -> QF_AUFLIA (sat)"),
        ("inc_reset_sort_reuse", """
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(assert (distinct (store a 0 (select a 0)) a))
(check-sat)
(reset)
(set-logic QF_UFLRA)
(declare-const a Real)
(assert (= (* 3 a) 2))
(check-sat)
(get-model)
(reset)
(set-logic QF_UFLIA)
(declare-const a Int)
(assert (= (mod a 5) 3))
(assert (> a 10))
(check-sat)
(get-model)
(exit)
""", "Cross-logic (reset) reusing symbol 'a' as Array -> Real -> Int"),
    ]
    for suf, smt, desc in inc_no:
        add(suf, "inc_hard_no", smt, desc)

    # ------------------------------------------------------------------
    # 4. Multi-probe stress incremental sequences (6-8 check-sats each) (4 problems)
    # ------------------------------------------------------------------
    for idx in range(2):
        k = idx + 2
        smt = f"""
(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
(declare-fun f (Int) Int)
(assert (>= x 0)) (assert (>= y 0))
(assert (= (+ x y) {2 * k}))
(check-sat)
(get-model)
(push 1)
(assert (= (* 2 x) {2 * k + 1}))
(check-sat)
(pop 1)
(push 2)
(assert (= x {k}))
(assert (distinct (f x) (f y)))
(check-sat)
(pop 1)
(assert (< x y))
(assert (distinct (f x) (f y)))
(check-sat)
(get-model)
(pop 1)
(push 1)
(assert (= (mod x 2) 1))
(assert (= (mod y 2) 0))
(check-sat)
(pop 1)
(assert (= (mod x 2) 1))
(assert (= (mod y 2) 1))
(check-sat)
(get-model)
(exit)
"""
        add(f"stress_uflia_6probe_{idx+1:02d}", "inc_stress", smt,
            f"6-probe QF_UFLIA incremental stress sequence #{idx+1}")

    for idx in range(2):
        v = 10 * (idx + 1)
        smt = f"""
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int) (declare-const j Int)
(declare-fun f (Int) Int)
(assert (= b (store a i {v})))
(check-sat)
(get-model)
(push 1)
(assert (= i j))
(assert (distinct (select b j) {v}))
(check-sat)
(pop 1)
(push 2)
(assert (distinct i j))
(assert (= (select a j) {v + 5}))
(assert (distinct (select b j) {v + 5}))
(check-sat)
(pop 1)
(assert (distinct (select b j) {v}))
(check-sat)
(get-model)
(pop 1)
(push 1)
(assert (= (select a i) {v}))
(assert (distinct a b))
(check-sat)
(pop 1)
(assert (distinct a b))
(assert (< (f (select b i)) (f (select a i))))
(check-sat)
(get-model)
(exit)
"""
        add(f"stress_auflia_6probe_{idx+1:02d}", "inc_stress", smt,
            f"6-probe QF_AUFLIA incremental stress sequence #{idx+1}")

    assert len(probs) == 25, f"Expected 25 T9 problems, got {len(probs)}"
    return probs
