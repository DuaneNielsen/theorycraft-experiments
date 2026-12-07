(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
; Unique LP solution (1/2, 1/2), no integer point!
(assert (<= (+ x y) 1))
(assert (>= (+ x y) 1))
(assert (<= (- x y) 0))
(assert (<= (- y x) 0))
(check-sat)
(exit)
