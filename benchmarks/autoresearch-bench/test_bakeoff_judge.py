"""Tests for bakeoff_judge.py: score parsing/clamping, AUROC and gold-first, bootstrap, spend stop, cost."""
import threading

import bakeoff_judge as bj


def test_parse_score_plain_and_prefixed():
    assert bj.parse_score("summary\n7") == (7, False)
    assert bj.parse_score("summary\nScore: 4") == (4, False)


def test_parse_score_clamps_out_of_range_and_counts_it():
    # the 9B returned 202 in Stage 2; extract_score divides once (20) so the clamp must finish the job
    assert bj.parse_score("blah\n202") == (10, True)


def test_parse_score_not_applicable_is_zero():
    assert bj.parse_score("Not applicable\n\n1") == (0, False)


def test_parse_score_failure_is_none():
    assert bj.parse_score("no digits here at all") == (None, False)
    assert bj.parse_score("") == (None, False)


def test_auroc_ties_half():
    assert bj.auroc(5, [1, 2, 3, 4]) == 1.0
    assert bj.auroc(0, [1, 2]) == 0.0
    assert bj.auroc(3, [3, 3, 1, 5]) == (0.5 + 0.5 + 1.0 + 0.0) / 4


def test_first_credit_shares_ties():
    assert bj.first_credit(5, [1, 2]) == 1.0
    assert bj.first_credit(5, [5, 1]) == 0.5
    assert bj.first_credit(4, [5, 1]) == 0.0


def test_paper_score_is_max_chunk_and_unparsed_counts_zero():
    recs = {"t|p|1": {"score": 2}, "t|p|2": {"score": 8}, "t|q|1": {"score": None}}
    assert bj.paper_scores(recs) == {("t", "p"): 8, ("t", "q"): 0}


def test_bootstrap_deterministic_and_paired():
    v = [1.0, 0.0, 1.0, 1.0]
    assert bj.bootstrap_ci(v, n=500) == bj.bootstrap_ci(v, n=500)
    m, lo, hi = bj.bootstrap_ci(v, v, n=500)
    assert (m, lo, hi) == (0.0, 0.0, 0.0)


def test_spend_stop_refuses_before_cap():
    s = bj.Spend(cap=1.0)
    assert s.reserve(0.4) and s.reserve(0.4)
    assert not s.reserve(0.4)  # 0.8 in flight + 0.4 would pass 1.0
    s.settle(0.4, 0.1)
    s.settle(0.4, 0.1)
    assert abs(s.measured - 0.2) < 1e-9 and s.inflight < 1e-9
    assert s.reserve(0.4)


def test_spend_prior_counts_toward_cap():
    s = bj.Spend(cap=6.0, prior=5.9)
    assert not s.reserve(0.2)
    assert s.reserve(0.05)


def test_spend_thread_safe_never_exceeds_cap():
    s = bj.Spend(cap=1.0)
    granted = []

    def go():
        if s.reserve(0.1):
            granted.append(1)

    ts = [threading.Thread(target=go) for _ in range(50)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(granted) == 10


def _c(a, usd, wall):
    return {"auroc": (a, 0, 1), "usd_per_100": usd, "wall_per_100": wall}


def test_pick_local_within_tolerance_beats_paid():
    cands = {"haiku": _c(0.90, 0.1, 170), "local": _c(0.885, 0.0, 400), "weak": _c(0.70, 0.0, 10)}
    assert bj.pick(cands)[0] == "local"


def test_pick_outside_tolerance_takes_best():
    cands = {"haiku": _c(0.90, 0.1, 170), "local": _c(0.86, 0.0, 400)}
    assert bj.pick(cands)[0] == "haiku"


def test_pick_tie_breaks_on_wall():
    cands = {"a": _c(0.9, 0.0, 300), "b": _c(0.9, 0.0, 100)}
    assert bj.pick(cands)[0] == "b"


def test_codex_cost_cached_discount():
    c = bj.codex_cost({"input_tokens": 1_000_000, "cached_input_tokens": 1_000_000, "output_tokens": 0})
    assert abs(c - bj.LUNA_USD_PER_M["cached"]) < 1e-9
