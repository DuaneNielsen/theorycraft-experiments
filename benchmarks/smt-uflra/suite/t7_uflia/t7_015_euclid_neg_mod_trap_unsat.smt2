(set-logic QF_UFLIA)
(declare-const x Int)
; Truncating remainder would give -1, but SMT-LIB2 Euclidean mod is always in [0, c-1]
(assert (= x (- 7)))
(assert (= (mod x 3) (- 1)))
(check-sat)
(exit)
