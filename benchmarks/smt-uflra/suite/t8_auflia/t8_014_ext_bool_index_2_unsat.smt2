(set-logic QF_AUFLIA)
(declare-const a (Array Bool Int)) (declare-const b (Array Bool Int))
; Bool index has only 2 elements: agreeing on true and false forces a = b!
(assert (= (select a true) (select b true)))
(assert (= (select a false) (select b false)))
(assert (distinct a b))
(check-sat)
(exit)
