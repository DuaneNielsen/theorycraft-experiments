(set-logic QF_AUFLIA)
(declare-const a (Array Int Int)) (declare-const b (Array Int Int))
(declare-const i Int)
(declare-fun h ((Array Int Int)) Int)
; b = store(a, i, a[i]) => b = a by extensionality => h(b) = h(a) by UF!
(assert (= b (store a i (select a i))))
(assert (distinct (h a) (h b)))
(check-sat)
(exit)
