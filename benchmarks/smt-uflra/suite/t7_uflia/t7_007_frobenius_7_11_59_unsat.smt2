(set-logic QF_UFLIA)
(declare-const x Int) (declare-const y Int)
; Frobenius number of (7, 11) is 7*11 - 7 - 11 = 59
(assert (>= x 0))
(assert (>= y 0))
(assert (= (+ (* 7 x) (* 11 y)) 59))
(check-sat)
(exit)
