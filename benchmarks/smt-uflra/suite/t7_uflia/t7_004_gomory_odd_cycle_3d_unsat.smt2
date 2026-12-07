(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
; LP-feasible at (1/2, 1/2, 1/2) since 2*(3/2)=3, but in Int: x+y+z <= 1 => 2(x+y+z) <= 2 < 3!
(assert (<= (+ x y) 1))
(assert (<= (+ y z) 1))
(assert (<= (+ z x) 1))
(assert (>= (* 2 (+ x y z)) 3))
(check-sat)
(exit)
