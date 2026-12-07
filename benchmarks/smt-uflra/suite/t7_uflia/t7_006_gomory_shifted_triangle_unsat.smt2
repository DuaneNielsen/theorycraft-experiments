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
