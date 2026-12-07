(set-logic QF_UFLRA)
(declare-const x Real) (declare-const y Real) (declare-const z Real)
(declare-fun b (Real) Bool)
(declare-fun g (Bool) Real)
; b maps into Bool (size 2), so among b(x), b(y), b(z) at least two are equal!
(assert (< (g (b x)) (g (b y))))
(assert (< (g (b y)) (g (b z))))
(check-sat)
(exit)
