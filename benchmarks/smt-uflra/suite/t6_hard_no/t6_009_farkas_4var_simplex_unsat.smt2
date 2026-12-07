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
