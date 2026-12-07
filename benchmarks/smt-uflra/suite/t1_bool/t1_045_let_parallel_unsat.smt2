(set-logic QF_UFLRA)
(declare-const x Bool)
(declare-const y Bool)
(assert x)
(assert (not y))
; If someone implements sequential let* instead of parallel let, y would become false!
(assert (let ((x y) (y x)) (not y)))
(check-sat)
(exit)
