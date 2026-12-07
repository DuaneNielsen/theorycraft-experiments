#!/usr/bin/env python3
"""Unit tests for eval_submission.py (AutoResearchBench deterministic scorer).

Run via testq:
  testq python3 -m unittest projects/efficient-mcp/benchmarks/autoresearch-bench/test_eval.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import eval_submission as ev  # noqa: E402


SAMPLE_TASKS = [
    {
        "task_id": "t-deep-pos",
        "type": "deep",
        "category": "Computer Vision",
        "question": "Find the token reduction ViT paper.",
        "answer": ["Which Tokens to Use? Investigating Token Reduction in Vision Transformers"],
        "arxiv_id": ["2308.04657"],
        "is_none": False,
    },
    {
        "task_id": "t-deep-none",
        "type": "deep",
        "category": "Machine Learning",
        "question": "Find a non-existent lineage paper.",
        "answer": ["None"],
        "arxiv_id": [""],
        "is_none": True,
    },
    {
        "task_id": "t-wide-1",
        "type": "wide",
        "category": "NLP & Language Models",
        "question": "Find compact Transformer LM papers.",
        "answer": [
            "Primer: Searching for Efficient Transformers for Language Modeling",
            "Merino: Entropy-driven Design for Generative Language Models on IoT Devices",
            "Lightweight Transformers for Clinical Natural Language Processing",
            "TinyLlama: An Open-Source Small Language Model",
        ],
        "arxiv_id": ["2109.08668", "2505.18166", "2407.11722", "2401.02385"],
        "is_none": False,
    },
]


class TestNormalizationAndMatching(unittest.TestCase):
    def test_arxiv_normalization_and_validation(self) -> None:
        self.assertEqual(ev.normalize_arxiv_id("arXiv:2308.04657v2"), "2308.04657")
        self.assertEqual(ev.normalize_arxiv_id("https://arxiv.org/abs/2109.08668v1"), "2109.08668")
        self.assertEqual(ev.normalize_arxiv_id("https://arxiv.org/pdf/2401.02385.pdf"), "2401.02385")
        self.assertEqual(ev.normalize_arxiv_id("hep-th/9901001v3"), "hep-th/9901001")

        self.assertTrue(ev.is_valid_arxiv_id("2308.04657"))
        self.assertTrue(ev.is_valid_arxiv_id("0704.0001"))
        self.assertTrue(ev.is_valid_arxiv_id("hep-th/9901001"))
        # Hallucinated / impossible YYMM dates
        self.assertFalse(ev.is_valid_arxiv_id("9999.99999"))
        self.assertFalse(ev.is_valid_arxiv_id("2313.04657"))  # month 13
        self.assertFalse(ev.is_valid_arxiv_id("0501.12345"))  # year 2005 (pre-new-style)
        self.assertFalse(ev.is_valid_arxiv_id("0703.12345"))  # March 2007 (pre-April 2007)

    def test_doi_normalization(self) -> None:
        self.assertEqual(ev.normalize_doi("https://doi.org/10.48550/arXiv.2308.04657."), "10.48550/arxiv.2308.04657")
        self.assertEqual(ev.normalize_doi("doi:10.1145/1234567.1234568"), "10.1145/1234567.1234568")

    def test_title_matching_rules(self) -> None:
        gt = "The effects of external planets on inner systems: multiplicities, inclinations, and pathways to eccentric warm Jupiters"
        # Exact with different case/punctuation
        self.assertTrue(ev.titles_match(gt, gt.upper().replace(":", " -")))
        # Official truncated-title rule
        self.assertTrue(ev.titles_match(gt, "The effects of external planets on inner systems: multiplicities ..."))
        # Subtitle omission
        self.assertTrue(ev.titles_match(gt, "The effects of external planets on inner systems"))
        # Unrelated paper must not match
        self.assertFalse(ev.titles_match(gt, "Attention Is All You Need"))


class TestSubmissionScoring(unittest.TestCase):
    def test_perfect_submission(self) -> None:
        subs = [
            {
                "task_id": "t-deep-pos",
                "state": "found",
                "papers": [{"title": "Which Tokens to Use? Investigating Token Reduction in Vision Transformers", "arxiv_id": "https://arxiv.org/abs/2308.04657v2"}],
            },
            {
                "task_id": "t-deep-none",
                "state": "none",
                "papers": [],
            },
            {
                "task_id": "t-wide-1",
                "state": "found",
                "papers": [
                    {"title": "Primer: Searching for Efficient Transformers for Language Modeling", "arxiv_id": "2109.08668"},
                    {"title": "Merino: Entropy-driven Design for Generative Language Models on IoT Devices", "arxiv_id": "2505.18166"},
                    {"title": "Lightweight Transformers for Clinical Natural Language Processing", "arxiv_id": "2407.11722"},
                    {"title": "TinyLlama: An Open-Source Small Language Model", "arxiv_id": "2401.02385"},
                ],
            },
        ]
        report = ev.evaluate_submissions(SAMPLE_TASKS, subs)
        m = report["metrics"]
        self.assertEqual(m["composite_score"], 1.0)
        self.assertEqual(m["deep_score"], 1.0)
        self.assertEqual(m["wide_score"], 1.0)
        self.assertEqual(m["recall"], 1.0)
        self.assertEqual(m["precision"], 1.0)
        self.assertEqual(m["f1"], 1.0)
        self.assertEqual(m["verified_id_rate"], 1.0)
        self.assertEqual(m["overall_pass_rate"], 1.0)
        self.assertEqual(len(report["outcomes"]), 3)
        self.assertTrue(all(o["status"] == "passed" for o in report["outcomes"]))

    def test_partial_wide_and_rank2_deep(self) -> None:
        subs = [
            # Deep positive has wrong paper at rank 0 and right paper at rank 1 -> Accuracy@1 must be 0.0
            {
                "task_id": "t-deep-pos",
                "state": "found",
                "papers": [
                    {"title": "Wrong Paper", "arxiv_id": "2001.00001"},
                    {"title": "Which Tokens to Use? Investigating Token Reduction in Vision Transformers", "arxiv_id": "2308.04657"},
                ],
            },
            # Deep none correctly abstained -> 1.0
            {
                "task_id": "t-deep-none",
                "state": "none",
                "papers": [],
            },
            # Wide: 2 hits out of 4 GT, plus 1 false positive (3 pred, 4 GT, 2 hits -> union=5, IoU=0.4, R=0.5, P=2/3)
            {
                "task_id": "t-wide-1",
                "state": "found",
                "papers": [
                    {"title": "Primer: Searching for Efficient Transformers for Language Modeling", "arxiv_id": "2109.08668"},
                    {"title": "TinyLlama: An Open-Source Small Language Model", "arxiv_id": "2401.02385"},
                    {"title": "Unrelated Extra Paper", "arxiv_id": "2201.00001"},
                    # Duplicate of Primer should be deduplicated
                    {"title": "Primer: Searching for Efficient Transformers for Language Modeling", "arxiv_id": "arXiv:2109.08668v1"},
                ],
            },
        ]
        report = ev.evaluate_submissions(SAMPLE_TASKS, subs)
        m = report["metrics"]
        self.assertAlmostEqual(m["deep_score"], 0.5, places=6)
        self.assertAlmostEqual(m["wide_score"], 0.4, places=6)
        self.assertAlmostEqual(m["composite_score"], 0.45, places=6)

        wide_pt = [p for p in report["per_task"] if p["task_id"] == "t-wide-1"][0]
        self.assertEqual(wide_pt["pred_count"], 3)
        self.assertEqual(wide_pt["hit_count"], 2)
        self.assertAlmostEqual(wide_pt["recall"], 0.5, places=6)
        self.assertAlmostEqual(wide_pt["precision"], 2 / 3, places=5)
        self.assertAlmostEqual(wide_pt["iou"], 0.4, places=6)
        self.assertFalse(wide_pt["passed"])  # 0.4 < 0.5 threshold

    def test_wrong_and_missing_submissions(self) -> None:
        subs = [
            # Abstains on a positive Deep task
            {"task_id": "t-deep-pos", "state": "none", "papers": []},
            # Emits a paper on a None Deep task
            {"task_id": "t-deep-none", "state": "found", "papers": [{"title": "Some Paper", "arxiv_id": "2205.12345"}]},
            # t-wide-1 is completely missing
        ]
        report = ev.evaluate_submissions(SAMPLE_TASKS, subs)
        m = report["metrics"]
        self.assertEqual(m["composite_score"], 0.0)
        self.assertEqual(m["deep_score"], 0.0)
        self.assertEqual(m["wide_score"], 0.0)
        self.assertEqual(m["passed_tasks"], 0)
        self.assertTrue(all(o["status"] == "failed" for o in report["outcomes"]))

    def test_hallucinated_ids_and_unverified_titles(self) -> None:
        subs = [
            # Hallucinated arXiv ID (9999.99999) + fabricated title
            {
                "task_id": "t-deep-pos",
                "state": "found",
                "papers": [{"title": "Hallucinated Vision Paper", "arxiv_id": "9999.99999"}],
            },
            # Hallucinated paper with no ID on None task
            {
                "task_id": "t-deep-none",
                "state": "found",
                "papers": [{"title": "Made Up Paper Without ID"}],
            },
            # Wide: 1 valid ID hit + 1 hallucinated invalid YYMM ID + 1 title-only (no ID)
            {
                "task_id": "t-wide-1",
                "state": "found",
                "papers": [
                    {"title": "Primer: Searching for Efficient Transformers for Language Modeling", "arxiv_id": "2109.08668"},
                    {"title": "Fake Paper 1", "arxiv_id": "2515.99999"},
                    {"title": "TinyLlama: An Open-Source Small Language Model"},
                ],
            },
        ]
        report = ev.evaluate_submissions(SAMPLE_TASKS, subs)
        m = report["metrics"]
        # 5 submitted papers total across tasks, only 1 (2109.08668) has a valid canonical ID -> 0.2
        self.assertAlmostEqual(m["verified_id_rate"], 0.2, places=6)
        self.assertEqual(m["deep_score"], 0.0)
        # Wide matched 2 papers (Primer by ID, TinyLlama by title), 3 pred, 4 GT -> IoU = 2/5 = 0.4
        self.assertAlmostEqual(m["wide_score"], 0.4, places=6)

    def test_real_tasks_slice_oracle_roundtrip(self) -> None:
        tasks_path = ROOT / "tasks.jsonl"
        self.assertTrue(tasks_path.exists(), "tasks.jsonl must exist")
        tasks = ev.load_jsonl_or_json(tasks_path)
        self.assertEqual(len(tasks), 40)

        deep = [t for t in tasks if t["type"] == "deep"]
        wide = [t for t in tasks if t["type"] == "wide"]
        self.assertEqual(len(deep), 20)
        self.assertEqual(len(wide), 20)
        self.assertEqual(sum(1 for t in deep if t["is_none"]), 2)
        self.assertEqual(len({t["category"] for t in deep}), 8)
        self.assertEqual(len({t["category"] for t in wide}), 8)

        # Build oracle submissions from ground truth
        oracle_subs = []
        for t in tasks:
            if t["is_none"]:
                oracle_subs.append({"task_id": t["task_id"], "state": "none", "papers": []})
            else:
                papers = [
                    {"title": title, "arxiv_id": aid}
                    for title, aid in zip(t["answer"], t["arxiv_id"])
                ]
                oracle_subs.append({"task_id": t["task_id"], "state": "found", "papers": papers})

        report = ev.evaluate_submissions(tasks, oracle_subs)
        m = report["metrics"]
        self.assertEqual(m["composite_score"], 1.0)
        self.assertEqual(m["deep_score"], 1.0)
        self.assertEqual(m["wide_score"], 1.0)
        self.assertEqual(m["verified_id_rate"], 1.0)
        self.assertEqual(m["overall_pass_rate"], 1.0)
        self.assertEqual(len(report["outcomes"]), 40)


if __name__ == "__main__":
    unittest.main()
