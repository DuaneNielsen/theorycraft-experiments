(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int) (declare-const z Int)
; Classic McNugget-style 3-var Frobenius number of (6, 10, 15) is 29
(assert (>= x 0)) (assert (>= y 0)) (assert (>= z 0))
(assert (= (+ (* 6 x) (* 10 y) (* 15 z)) 29))
(check-sat)
(exit)
