#!/usr/bin/env python3
"""Tests for run_bench.py's Q4 fair re-test harness: transcript sentinel check, mechanism fidelity,
per_task_score persistence, q5 workspaces, block-randomised wave order and the cost stop.
No agent is launched: run_sample is faked where a wave runs."""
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

import run_bench as rb  # noqa: E402
from mechanisms import trace as mt  # noqa: E402

ARMS = list(rb.ALL_ARMS)


def tool_result_event(content) -> str:
    return json.dumps({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t", "content": content}]}})


def assistant_event(text: str) -> str:
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "text", "text": text}]}})


class SentinelTests(unittest.TestCase):
    def test_only_tool_results_count(self) -> None:
        stream = "\n".join([
            tool_result_event("MECHANISM_OUTPUT deadbeef\n[...]\nMECHANISM_OUTPUT deadbeef"),
            tool_result_event([{"type": "text", "text": "head -3 shows MECHANISM_OUTPUT 0badf00d"}]),
            assistant_event("I will claim MECHANISM_OUTPUT 12345678"),
            "not json MECHANISM_OUTPUT 87654321",
        ])
        self.assertEqual(rb.delivered_sentinels(stream), {"deadbeef", "0badf00d"})

    def test_discarded_output_is_not_delivered(self) -> None:
        # python3 lit_search.py snowball ... > /dev/null: the tool_result is empty.
        self.assertEqual(rb.delivered_sentinels(tool_result_event("")), set())


class FidelityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.ws = Path(self.td.name)

    def tearDown(self) -> None:
        self.td.cleanup()

    def _lit(self, missing):
        class Lit:
            @staticmethod
            def check_mechanism(name, ws):
                n = len(mt.load_traces(ws, name))
                return {"mechanism": name, "traces": n, "missing": [] if n else ["no trace"]} if missing is None \
                    else {"mechanism": name, "traces": n, "missing": missing}
        return Lit

    def test_executed_needs_structure_and_delivery(self) -> None:
        _, sha = mt.write_trace("snowball", {"result": {"ranked": [1]}, "cost": {"openalex_calls": 30, "gpu_s": 1.5}},
                                self.ws)
        _, sha2 = mt.write_trace("snowball", {"result": {"ranked": [2]}, "cost": {"openalex_calls": 2}}, self.ws)
        f = rb.mechanism_fidelity("th111_snowball", self.ws, tool_result_event(f"MECHANISM_OUTPUT {sha}"),
                                  self._lit(None))
        self.assertTrue(f["executed"])
        self.assertEqual((f["delivered"], f["undelivered"]), ([sha], [sha2]))
        self.assertEqual((f["openalex_calls"], f["gpu_s"]), (32, 1.5))
        f = rb.mechanism_fidelity("th111_snowball", self.ws, tool_result_event(""), self._lit(None))
        self.assertFalse(f["executed"])
        f = rb.mechanism_fidelity("th111_snowball", self.ws, tool_result_event(f"MECHANISM_OUTPUT {sha}"),
                                  self._lit(["hop-2 expansions 3 < 8"]))
        self.assertFalse(f["executed"])
        self.assertFalse(f["structural_ok"])

    def test_control_has_no_mechanism(self) -> None:
        self.assertEqual(rb.mechanism_fidelity("control", self.ws, ""), {"mechanism": None, "executed": None})

    def test_real_stub_check_is_not_executed(self) -> None:
        # The real rerank structural_check (no longer a stub): a trace that scored no candidates with the
        # reranker fails it, so the session is delivered but not "executed".
        _, sha = mt.write_trace("rerank", {"result": {"ranked": [1]}}, self.ws)
        f = rb.mechanism_fidelity("th115_rerank_audit", self.ws, tool_result_event(f"MECHANISM_OUTPUT {sha}"))
        self.assertFalse(f["executed"])
        self.assertFalse(f["structural_ok"])
        self.assertEqual(f["delivered"], [sha])
        self.assertIn("rerank scored only 0 candidates", f["structural_missing"][0])


class PerTaskScoreTests(unittest.TestCase):
    def test_scores_come_from_numeric_value(self) -> None:
        outcomes = [{"item_id": "arb-deep-001", "numeric_value": 1.0, "status": "passed"},
                    {"item_id": "arb-wide-001", "numeric_value": 0.25, "status": "failed"}]
        self.assertEqual(rb.per_task_scores(outcomes), {"arb-deep-001": 1.0, "arb-wide-001": 0.25})

    def test_eval_outcomes_carry_numeric_value(self) -> None:
        # Guards the Q4 bug (per_task_score read a "score" key the outcomes never had -> all null).
        from eval_submission import evaluate_submissions
        task = {"task_id": "x-deep", "type": "deep", "category": "c", "question": "q",
                "answer": ["A Paper"], "arxiv_id": ["2401.00001"], "is_none": False}
        rep = evaluate_submissions([task], [{"task_id": "x-deep", "state": "empty", "papers": []}])
        scores = rb.per_task_scores(rep["outcomes"])
        self.assertEqual(list(scores), ["x-deep"])
        self.assertIsNotNone(scores["x-deep"])


class WorkspaceTests(unittest.TestCase):
    TASK = {"task_id": "arb-deep-001", "type": "deep", "category": "c", "question": "Which paper?",
            "answer": ["SECRET GOLD TITLE"], "arxiv_id": ["2401.99999"], "is_none": False}

    def test_q5_workspace_is_control_plus_one_mechanism(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            ctl = Path(d) / "ctl"
            trt = Path(d) / "trt"
            p_ctl = rb.setup_task_workspace("control", self.TASK, ctl, protocol="q5")
            p_trt = rb.setup_task_workspace("th111_snowball", self.TASK, trt, protocol="q5")
            self.assertIn(rb._arm_protocol_block("control"), p_trt)
            self.assertIn("lit_search.py snowball", p_trt)
            self.assertNotIn("snowball", p_ctl)
            self.assertNotIn("Hop 1", p_trt)  # the Q4 TH-111 prompt block is gone
            self.assertTrue((trt / "mechanisms" / "snowball.py").exists())
            self.assertFalse((trt / "mechanisms" / "__pycache__").exists())
            self.assertEqual(json.loads((trt / ".protocol.json").read_text()),
                             {"arm": "th111_snowball", "protocol": "q5", "mechanism": "snowball"})
            self.assertFalse((ctl / ".protocol.json").exists())
            for ws in (ctl, trt):
                task = json.loads((ws / "TASK.json").read_text())
                self.assertEqual(set(task), {"task_id", "type", "category", "question"})
                blob = "".join(p.read_text(errors="ignore") for p in ws.rglob("*") if p.is_file())
                self.assertNotIn("SECRET GOLD TITLE", blob)
                self.assertNotIn("2401.99999", blob)

    def test_q4_workspace_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = rb.setup_task_workspace("th111_snowball", self.TASK, Path(d) / "w")
            self.assertIn("Hop 1", p)
            self.assertEqual(json.loads((Path(d) / "w" / ".protocol.json").read_text()), {"arm": "th111_snowball"})

    def test_every_treatment_arm_maps_to_a_mechanism(self) -> None:
        self.assertIsNone(rb.arm_mechanism("control"))
        self.assertEqual({a: rb.arm_mechanism(a) for a in ARMS if a != "control"},
                         {"th111_snowball": "snowball", "th112_cocitation": "cocite-ppr",
                          "th113_genealogy": "lineage", "th114_rag_refine": "fulltext-rag",
                          "th115_rerank_audit": "rerank"})

    def test_agent_env_gets_mech_python_and_llm(self) -> None:
        env = rb.mechanism_env({"PATH": "/bin"})
        self.assertEqual(env["LIT_SEARCH_LLM_BASE"], "http://127.0.0.1:8095/v1")
        if rb.MECH_VENV_PYTHON.exists():
            self.assertEqual(env["LIT_SEARCH_MECH_PYTHON"], str(rb.MECH_VENV_PYTHON))
        self.assertEqual(rb.mechanism_env({"LIT_SEARCH_LLM_BASE": "http://x/v1"})["LIT_SEARCH_LLM_BASE"], "http://x/v1")


class WaveTests(unittest.TestCase):
    def test_block_order_is_seeded_permutation(self) -> None:
        o1 = rb.block_order(ARMS, 1)
        self.assertEqual(sorted(o1), sorted(ARMS))
        self.assertEqual(o1, rb.block_order(ARMS, 1))
        orders = {tuple(rb.block_order(ARMS, b)) for b in range(1, 5)}
        self.assertGreater(len(orders), 1)
        import random
        exp = list(ARMS)
        random.Random(20261207 + 3).shuffle(exp)
        self.assertEqual(rb.block_order(ARMS, 3), exp)

    def test_next_block_allowed(self) -> None:
        self.assertEqual(rb.next_block_allowed(0.0, [], 150.0), (True, rb.DEFAULT_EST_BLOCK_COST_USD))
        self.assertEqual(rb.next_block_allowed(100.0, [30.0, 34.0], 150.0), (True, 134.0))
        self.assertEqual(rb.next_block_allowed(120.0, [30.0, 34.0], 150.0), (False, 154.0))

    def _fake_run(self, cost_per_run, calls):
        def run(**kw):
            calls.append((kw["sample"], kw["arm"], kw["block"], kw["protocol"]))
            rec = {"run_id": f"{kw['arm']}-s{kw['sample']}", "arm": kw["arm"], "sample": kw["sample"],
                   "model": kw["model"], "wave": kw["wave"], "cost_usd": cost_per_run}
            with rb.LOCK:
                rb.upsert_result(kw["results"], rec)
            return rec
        return run

    def _wave(self, results, calls, cost, cap=150.0, blocks=4, d=None):
        return rb.run_wave(ARMS, blocks, [], "m", "claude", Path(d), 900, 3, False, results,
                           Path(d) / "out.json", None, "q5", cost_cap_usd=cap, run_fn=self._fake_run(cost, calls))

    def test_wave_runs_balanced_blocks_in_seeded_order(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            results, calls = [], []
            state = self._wave(results, calls, 5.5, d=d)
            self.assertIsNone(state["stopped"])
            self.assertEqual(len(calls), 24)
            for b in range(1, 5):
                blk = [c for c in calls if c[0] == b]
                self.assertEqual(sorted(c[1] for c in blk), sorted(ARMS))
                self.assertTrue(all(c[2] == b and c[3] == "q5" for c in blk))
            self.assertAlmostEqual(state["spent_usd"], 24 * 5.5)
            saved = json.loads((Path(d) / "wave-q5-state.json").read_text())
            self.assertEqual([x["order"] for x in saved["blocks"]], [rb.block_order(ARMS, b) for b in range(1, 5)])

    def test_cost_stop_at_block_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            results, calls = [], []
            state = self._wave(results, calls, 8.0, d=d)  # 48 per block: 48, 96, 144 -> 4th would be 192
            self.assertEqual(state["stopped"]["before_block"], 4)
            self.assertEqual(len(calls), 18)
            self.assertEqual({c[0] for c in calls}, {1, 2, 3})

    def test_cost_stop_counts_runs_already_in_the_wave(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            results = [{"run_id": "old", "arm": "control", "sample": 9, "model": "m", "wave": "q5", "cost_usd": 130.0},
                       {"run_id": "other", "arm": "control", "sample": 1, "model": "m", "wave": "q4", "cost_usd": 999.0}]
            calls = []
            state = self._wave(results, calls, 5.5, d=d)
            self.assertEqual(state["stopped"]["before_block"], 1)
            self.assertEqual(calls, [])

    def test_wave_resumes_skipping_complete_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            results = [{"run_id": f"{a}-s1", "arm": a, "sample": 1, "model": "m", "wave": "q5", "cost_usd": 5.0}
                       for a in ARMS]
            calls = []
            state = self._wave(results, calls, 5.0, blocks=2, d=d)
            self.assertEqual({c[0] for c in calls}, {2})
            self.assertEqual(state["blocks"][0]["skipped"], "already complete")


if __name__ == "__main__":
    unittest.main()
