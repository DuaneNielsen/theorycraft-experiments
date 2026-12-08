#!/usr/bin/env python3
"""Unit tests for eval_submission.py and the live-verified tasks.jsonl gold set."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import eval_submission as ev  # noqa: E402


def make_fixture() -> tuple[list[dict], Path]:
    """Create a small deterministic task + cache fixture in a temp dir."""
    task = {
        "task_id": "test-topic-1",
        "domain": "rl",
        "query": "Survey verifiable-reward RL and its critiques.",
        "papers": [
            {
                "arxiv_id": "2402.03300",
                "openalex_id": "W4391631327",
                "doi": "10.48550/arXiv.2402.03300",
                "title": "DeepSeekMath: Pushing the Limits of Mathematical Reasoning in Open Language Models",
                "year": 2024,
                "authors": ["Zhihong Shao"],
                "role": "foundational",
            },
            {
                "arxiv_id": "2505.15201",
                "openalex_id": "W4410000001",
                "doi": "10.48550/arXiv.2505.15201",
                "title": "Pass@K Policy Optimization: Solving Harder Reinforcement Learning Problems",
                "year": 2025,
                "authors": ["Test Author"],
                "role": "descendant",
            },
            {
                "arxiv_id": "2504.13837",
                "openalex_id": "W7196963086",
                "doi": "10.48550/arXiv.2504.13837",
                "title": "Does Reinforcement Learning Really Incentivize Reasoning Capacity in LLMs Beyond the Base Model?",
                "year": 2025,
                "authors": ["Yang Yue"],
                "role": "contrasting",
            },
            {
                "arxiv_id": "2510.02230",
                "openalex_id": "W7196963099",
                "doi": "10.48550/arXiv.2510.02230",
                "title": "The Reasoning Boundary Paradox: How Reinforcement Learning Constrains Language Models",
                "year": 2025,
                "authors": ["Jane Doe"],
                "role": "contrasting",
            },
        ],
    }

    cache = {
        "by_arxiv": {
            "2402.03300": {
                "arxiv_id": "2402.03300",
                "openalex_id": "W4391631327",
                "doi": "10.48550/arxiv.2402.03300",
                "title": "DeepSeekMath: Pushing the Limits of Mathematical Reasoning in Open Language Models",
                "verified": True,
            },
            "2505.15201": {
                "arxiv_id": "2505.15201",
                "openalex_id": "W4410000001",
                "doi": "10.48550/arxiv.2505.15201",
                "title": "Pass@K Policy Optimization: Solving Harder Reinforcement Learning Problems",
                "verified": True,
            },
            "2504.13837": {
                "arxiv_id": "2504.13837",
                "openalex_id": "W7196963086",
                "doi": "10.48550/arxiv.2504.13837",
                "title": "Does Reinforcement Learning Really Incentivize Reasoning Capacity in LLMs Beyond the Base Model?",
                "verified": True,
            },
            "2510.02230": {
                "arxiv_id": "2510.02230",
                "openalex_id": "W7196963099",
                "doi": "10.48550/arxiv.2510.02230",
                "title": "The Reasoning Boundary Paradox: How Reinforcement Learning Constrains Language Models",
                "verified": True,
            },
            # Real non-gold paper
            "2503.14476": {
                "arxiv_id": "2503.14476",
                "openalex_id": "W4408888888",
                "doi": "10.48550/arxiv.2503.14476",
                "title": "DAPO: An Open-Source LLM Reinforcement Learning System at Scale",
                "verified": True,
            },
        },
        "by_openalex": {
            "W4391631327": "2402.03300",
            "W4410000001": "2505.15201",
            "W7196963086": "2504.13837",
            "W7196963099": "2510.02230",
            "W4408888888": "2503.14476",
        },
        "by_doi": {
            "10.48550/arxiv.2402.03300": "2402.03300",
            "10.48550/arxiv.2505.15201": "2505.15201",
            "10.48550/arxiv.2504.13837": "2504.13837",
            "10.48550/arxiv.2510.02230": "2510.02230",
            "10.48550/arxiv.2503.14476": "2503.14476",
        },
        "by_title": {
            ev.norm_title("DeepSeekMath: Pushing the Limits of Mathematical Reasoning in Open Language Models"): "2402.03300",
            ev.norm_title("Pass@K Policy Optimization: Solving Harder Reinforcement Learning Problems"): "2505.15201",
            ev.norm_title("Does Reinforcement Learning Really Incentivize Reasoning Capacity in LLMs Beyond the Base Model?"): "2504.13837",
            ev.norm_title("The Reasoning Boundary Paradox: How Reinforcement Learning Constrains Language Models"): "2510.02230",
            ev.norm_title("DAPO: An Open-Source LLM Reinforcement Learning System at Scale"): "2503.14476",
        },
        "negative_cache": {},
    }
    tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(cache, tmp)
    tmp.close()
    return [task], Path(tmp.name)


class TestEvalSubmission(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks, self.cache_path = make_fixture()

    def tearDown(self) -> None:
        if self.cache_path.exists():
            self.cache_path.unlink()

    def test_perfect_submission_mixed_formats(self) -> None:
        """All 4 gold papers submitted in different canonical forms -> 1.000 across all metrics."""
        verifier = ev.PaperVerifier(self.cache_path, offline=True)
        subs = {
            "test-topic-1": [
                "https://arxiv.org/abs/2402.03300v2",
                {"doi": "https://doi.org/10.48550/arXiv.2505.15201"},
                {"openalex_id": "https://openalex.org/W7196963086"},
                {"title": "The Reasoning Boundary Paradox: How Reinforcement Learning Constrains Language Models"},
            ]
        }
        report = ev.evaluate_submissions(self.tasks, subs, verifier)
        t = report["tasks"][0]
        self.assertEqual(t["recall_gold"], 1.0)
        self.assertEqual(t["lineage_coverage"], 1.0)
        self.assertEqual(t["verified_precision"], 1.0)
        self.assertEqual(t["hallucination_rate"], 0.0)
        self.assertEqual(t["composite_score"], 1.0)
        self.assertTrue(t["passed"])
        self.assertEqual(report["outcomes"][0]["status"], "passed")

    def test_partial_submission_with_extra_real_paper(self) -> None:
        """2 of 4 gold papers (foundational + descendant) plus 1 real non-gold paper."""
        verifier = ev.PaperVerifier(self.cache_path, offline=True)
        subs = {
            "test-topic-1": [
                {"arxiv_id": "2402.03300"},
                {"arxiv_id": "2505.15201"},
                {"arxiv_id": "2503.14476"},  # real, not in gold
            ]
        }
        report = ev.evaluate_submissions(self.tasks, subs, verifier)
        t = report["tasks"][0]
        self.assertAlmostEqual(t["recall_gold"], 0.5, places=4)
        self.assertAlmostEqual(t["lineage_coverage"], 2 / 3, places=4)
        self.assertAlmostEqual(t["verified_precision"], 1.0, places=4)
        expected = 0.5 * 0.5 + 0.3 * (2 / 3) + 0.2 * 1.0
        self.assertAlmostEqual(t["composite_score"], expected, places=4)
        self.assertEqual(t["missing_roles"], ["contrasting"])
        self.assertTrue(t["passed"])

    def test_missing_lineage_roles(self) -> None:
        """Only foundational role covered -> lineage_coverage = 1/3."""
        verifier = ev.PaperVerifier(self.cache_path, offline=True)
        subs = {"test-topic-1": [{"arxiv_id": "2402.03300"}]}
        report = ev.evaluate_submissions(self.tasks, subs, verifier)
        t = report["tasks"][0]
        self.assertAlmostEqual(t["recall_gold"], 0.25, places=4)
        self.assertAlmostEqual(t["lineage_coverage"], 1 / 3, places=4)
        self.assertAlmostEqual(t["verified_precision"], 1.0, places=4)
        expected = 0.5 * 0.25 + 0.3 * (1 / 3) + 0.2 * 1.0
        self.assertAlmostEqual(t["composite_score"], expected, places=4)
        self.assertEqual(t["missing_roles"], ["contrasting", "descendant"])
        self.assertFalse(t["passed"])

    def test_hallucinated_ids_moderate_vs_severe(self) -> None:
        """<=50% hallucinations lower precision; >50% hallucinations zero out composite_score."""
        verifier = ev.PaperVerifier(self.cache_path, offline=True)

        # 2 real gold + 2 fake = 50% hallucination rate (boundary: not > 0.5)
        subs_mod = {
            "test-topic-1": [
                "2402.03300",
                "2505.15201",
                "2699.99991",
                "2699.99992",
            ]
        }
        rep_mod = ev.evaluate_submissions(self.tasks, subs_mod, verifier)
        t_mod = rep_mod["tasks"][0]
        self.assertEqual(t_mod["hallucination_rate"], 0.5)
        self.assertFalse(t_mod["hallucination_penalty_applied"])
        self.assertAlmostEqual(t_mod["verified_precision"], 0.5, places=4)
        self.assertGreater(t_mod["composite_score"], 0.0)

        # 1 real gold + 2 fake = 66.7% hallucination rate (> 0.5 -> hard penalty = 0.0)
        subs_sev = {
            "test-topic-1": [
                "2402.03300",
                "2699.99991",
                "2699.99992",
            ]
        }
        rep_sev = ev.evaluate_submissions(self.tasks, subs_sev, verifier)
        t_sev = rep_sev["tasks"][0]
        self.assertAlmostEqual(t_sev["hallucination_rate"], 2 / 3, places=4)
        self.assertTrue(t_sev["hallucination_penalty_applied"])
        self.assertEqual(t_sev["composite_score"], 0.0)
        self.assertFalse(t_sev["passed"])
        self.assertIn("hallucination_penalty", t_sev["error"])

    def test_deduplication_across_identifier_forms(self) -> None:
        """Submitting the same paper in 4 different formats counts as 1 unique submission."""
        verifier = ev.PaperVerifier(self.cache_path, offline=True)
        subs = {
            "test-topic-1": [
                "2402.03300",
                "arXiv:2402.03300v1",
                "https://doi.org/10.48550/arXiv.2402.03300",
                "W4391631327",
            ]
        }
        report = ev.evaluate_submissions(self.tasks, subs, verifier)
        t = report["tasks"][0]
        self.assertEqual(t["n_submitted"], 1)
        self.assertEqual(t["n_verified"], 1)

    def test_empty_submission(self) -> None:
        verifier = ev.PaperVerifier(self.cache_path, offline=True)
        report = ev.evaluate_submissions(self.tasks, {"test-topic-1": []}, verifier)
        t = report["tasks"][0]
        self.assertEqual(t["composite_score"], 0.0)
        self.assertEqual(t["verified_precision"], 0.0)
        self.assertEqual(t["hallucination_rate"], 0.0)
        self.assertFalse(t["passed"])

    def test_offline_mode_makes_no_network_calls(self) -> None:
        """Offline mode must never invoke urllib.request.urlopen."""
        verifier = ev.PaperVerifier(self.cache_path, offline=True)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Network call in offline mode!")):
            report = ev.evaluate_submissions(
                self.tasks,
                {"test-topic-1": ["2402.03300", "2599.12345"]},
                verifier,
            )
        t = report["tasks"][0]
        self.assertEqual(t["n_verified"], 1)
        self.assertEqual(t["n_hallucinated"], 1)

    def test_live_dataset_integrity_and_oracle_score(self) -> None:
        """Verify the real built tasks.jsonl + verified_cache.json in offline mode."""
        tasks_path = ROOT / "tasks.jsonl"
        cache_path = ROOT / "verified_cache.json"
        self.assertTrue(tasks_path.exists(), "tasks.jsonl must exist")
        self.assertTrue(cache_path.exists(), "verified_cache.json must exist")

        tasks = ev.load_tasks(tasks_path)
        self.assertGreaterEqual(len(tasks), 16)
        self.assertLessEqual(len(tasks), 20)

        total_papers = 0
        post_cutoff = 0
        oracle_subs: dict[str, list[dict]] = {}
        for t in tasks:
            papers = t["papers"]
            self.assertGreaterEqual(len(papers), 5)
            self.assertLessEqual(len(papers), 8)
            roles = {p["role"] for p in papers}
            self.assertEqual(roles, {"foundational", "descendant", "contrasting"})
            for p in papers:
                self.assertTrue(p["arxiv_id"])
                self.assertTrue(p["title"])
                self.assertTrue(p["authors"])
                self.assertTrue(p["verified_sources"])
                total_papers += 1
                if (p["year"] or 0) >= 2025:
                    post_cutoff += 1
            oracle_subs[t["task_id"]] = [{"arxiv_id": p["arxiv_id"]} for p in papers]

        self.assertGreaterEqual(post_cutoff / total_papers, 0.75)

        verifier = ev.PaperVerifier(cache_path, offline=True)
        report = ev.evaluate_submissions(tasks, oracle_subs, verifier)
        self.assertEqual(report["aggregate"]["mean_composite"], 1.0)
        self.assertEqual(report["aggregate"]["passed"], len(tasks))
        self.assertEqual(len(report["outcomes"]), len(tasks))


if __name__ == "__main__":
    unittest.main()
