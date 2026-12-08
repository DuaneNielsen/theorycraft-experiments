#!/usr/bin/env python3
"""Tests for the TH-117 lean harness: the paired subset, the lean command/env/prompt, lit_search lean output and
`submit`, and the --dry-run estimate. No agent is launched."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402
import th117  # noqa: E402
from eval_submission import load_jsonl_or_json  # noqa: E402

TASKS = load_jsonl_or_json(th117.DEFAULT_TASKS)
BY_ID = {t["task_id"]: t for t in TASKS}


class SubsetTests(unittest.TestCase):
    def test_saved_subset_is_the_rule_output(self) -> None:
        saved = json.loads(th117.SUBSET_PATH.read_text(encoding="utf-8"))
        self.assertEqual(saved, th117.subset_record(TASKS))
        self.assertEqual(saved["id"], "th117-subset-v2")

    PREREG_IDS = ("arb-deep-004 arb-deep-007 arb-deep-012 arb-deep-019 arb-deep-014 arb-deep-015 arb-deep-018 "
                  "arb-deep-001 arb-deep-006 arb-deep-002 arb-wide-007 arb-wide-005 arb-wide-017 arb-wide-001 "
                  "arb-wide-008 arb-wide-018 arb-wide-016 arb-wide-011 arb-wide-020 arb-wide-012").split()

    def test_ten_deep_ten_wide_no_none(self) -> None:
        ids = th117.load_subset()
        self.assertEqual(len(ids), 20)
        self.assertEqual(len(set(ids)), 20)
        for typ in ("deep", "wide"):
            self.assertEqual(sum(BY_ID[i]["type"] == typ for i in ids), 10)
        self.assertFalse(any(BY_ID[i].get("is_none") for i in ids))

    def test_v2_is_exactly_the_preregistered_list(self) -> None:
        self.assertEqual(th117.load_subset(), self.PREREG_IDS)

    def test_v2_keeps_the_original_ten_in_order(self) -> None:
        v1 = th117.select_subset(TASKS)
        ids = th117.load_subset()
        self.assertEqual(ids[:5], v1[:5])
        self.assertEqual(ids[10:15], v1[5:])
        self.assertEqual(len(set(v1) - set(ids)), 0)

    def test_rule_ignores_task_order(self) -> None:
        self.assertEqual(th117.select_subset(list(reversed(TASKS))), th117.select_subset(TASKS))
        self.assertEqual(th117.select_subset_v2(list(reversed(TASKS))), th117.select_subset_v2(TASKS))

    def test_smoke_is_first_deep_plus_first_wide(self) -> None:
        self.assertEqual(th117.smoke_task_ids(th117.load_subset(), TASKS), ["arb-deep-004", "arb-wide-007"])


class LeanRunnerTests(unittest.TestCase):
    def tools_of(self, arm: str) -> str:
        cmd = th117.build_lean_cmd(arm)
        return cmd[cmd.index("--tools") + 1]

    def test_tools_and_models_per_arm(self) -> None:
        self.assertEqual(self.tools_of("SONNET"), "Bash,Read,Write")
        self.assertEqual(self.tools_of("OPUS"), "Bash,Read,Write")
        self.assertEqual(self.tools_of("SONNET-DR"), "Bash,Read,Write,Agent")
        for arm, model in (("SONNET", "claude-sonnet-5-5"), ("SONNET-DR", "claude-sonnet-5-5"),
                           ("OPUS", "claude-opus-5-5")):
            cmd = th117.build_lean_cmd(arm)
            self.assertEqual(cmd[cmd.index("--model") + 1], model)
            self.assertEqual(cmd[cmd.index("--allowedTools") + 1], self.tools_of(arm))
        for tool in ("WebFetch", "WebSearch"):
            self.assertNotIn(tool, self.tools_of("SONNET-DR"))

    def test_env_telemetry_tags_thinking_cap_and_lean(self) -> None:
        base = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp", "PATH": "/bin"}
        env = th117.lean_env("OPUS", "arb-wide-001", 2, base)
        attrs = dict(kv.split("=", 1) for kv in env["OTEL_RESOURCE_ATTRIBUTES"].split(","))
        self.assertEqual((attrs["bench"], attrs["arm"], attrs["task"]), ("th117", "OPUS", "arb-wide-001"))
        self.assertEqual(env["MAX_THINKING_TOKENS"], str(th117.THINKING_BUDGET))
        self.assertEqual(env["LIT_SEARCH_LEAN"], "1")

    def test_env_carries_the_bash_timeouts_so_a_slow_tool_is_never_backgrounded(self) -> None:
        base = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp", "PATH": "/bin"}
        for arm in ("SONNET", "SONNET+TH-111", "SONNET+TH-114", "SONNET+TH-115", "OPUS"):
            env = th117.lean_env(arm, "arb-deep-004", 1, dict(base))
            self.assertEqual(env["BASH_DEFAULT_TIMEOUT_MS"], "600000", arm)
            self.assertEqual(env["BASH_MAX_TIMEOUT_MS"], "600000", arm)
        self.assertGreater(th117.BASH_TIMEOUT_MS, 120_000)

    def test_refuses_without_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": td}, clear=True):
            with self.assertRaises(RuntimeError):
                th117.lean_env("SONNET", "arb-deep-004", 1, {"PATH": "/bin"})

    def test_prompt_dr_block_only_for_dr_and_no_gold(self) -> None:
        task = BY_ID["arb-deep-004"]
        plain = th117.build_prompt("SONNET", task, 1200)
        self.assertNotIn("Deep Research", plain)
        self.assertEqual(plain, th117.build_prompt("OPUS", task, 1200))  # one prompt for the single-agent arms
        dr = th117.build_prompt("SONNET-DR", task, 1200)
        self.assertIn(f"exactly {th117.FAN_OUT} research subagents", dr)
        self.assertIn("submit", plain)
        for marker in th117.LEAK_MARKERS:
            self.assertNotIn(marker, dr)

    def test_workspace_hides_the_answer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "w"
            th117.setup_workspace("SONNET", BY_ID["arb-deep-004"], ws, 600)
            public = json.loads((ws / "TASK.json").read_text(encoding="utf-8"))
            self.assertEqual(set(public), {"task_id", "type", "category", "question"})
            self.assertTrue((ws / "lit_search.py").exists())
            self.assertFalse((ws / "tasks.jsonl").exists())


class LeanOutputTests(unittest.TestCase):
    WORK = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/x", "display_name": "T", "publication_year": 2024,
            "authorships": [{"author": {"display_name": f"A{i}"}} for i in range(6)], "cited_by_count": 3,
            "referenced_works": ["a", "b"], "abstract_inverted_index": {"word": list(range(500))}}

    def test_lean_summary_is_shorter(self) -> None:
        full = ls._summarize_openalex_work(self.WORK)
        with mock.patch.dict(os.environ, {ls.LEAN_ENV: "1"}):
            lean = ls._summarize_openalex_work(self.WORK)
        self.assertLessEqual(len(lean["abstract"]), ls.LEAN_ABSTRACT_CHARS)
        self.assertGreater(len(full["abstract"]), ls.LEAN_ABSTRACT_CHARS)
        self.assertEqual(len(lean["authors"]), ls.LEAN_AUTHORS)
        self.assertNotIn("referenced_works_count", lean)

    def test_lean_caps_rows_and_compacts_json(self) -> None:
        seen = {}

        def fake_search(q, max_results=10, from_year=None, to_year=None):
            seen["max"] = max_results
            return [{"title": "t"}]

        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            cwd = os.getcwd()
            os.chdir(td)
            try:
                with mock.patch.dict(os.environ, {ls.LEAN_ENV: "1"}), \
                        mock.patch.object(ls, "search_openalex", fake_search), \
                        mock.patch.object(sys, "argv", ["lit_search.py", "search-openalex", "q", "--max", "50"]), \
                        redirect_stdout(buf):
                    self.assertEqual(ls.main(), 0)
            finally:
                os.chdir(cwd)
        self.assertEqual(seen["max"], ls.LEAN_MAX_ROWS)
        self.assertEqual(buf.getvalue().strip(), '[{"title":"t"}]')


class SubmitTests(unittest.TestCase):
    DEEP = {"task_id": "d1", "type": "deep"}
    WIDE = {"task_id": "w1", "type": "wide"}

    def test_ids_become_papers(self) -> None:
        sub = ls.build_submission(self.WIDE, ["2308.04657v2", "https://doi.org/10.1145/3292500.3330701",
                                              "arXiv:2308.04657", "10.48550/arXiv.2401.00001"])
        self.assertEqual(sub["state"], "found")
        self.assertEqual([(p["arxiv_id"], p["doi"]) for p in sub["papers"]],
                         [("2308.04657", ""), ("", "10.1145/3292500.3330701"), ("2401.00001", "")])

    def test_w_id_resolved_through_openalex(self) -> None:
        work = dict(LeanOutputTests.WORK, locations=[{"landing_page_url": "https://arxiv.org/abs/2301.01234"}])
        sub = ls.build_submission(self.WIDE, ["W1"], resolver=lambda i: work)
        self.assertEqual(sub["papers"][0]["arxiv_id"], "2301.01234")
        with self.assertRaises(ValueError):
            ls.build_submission(self.WIDE, ["W1"], resolver=lambda i: None)

    def test_deep_rules(self) -> None:
        with self.assertRaises(ValueError):
            ls.build_submission(self.DEEP, ["2308.04657", "2308.04658"])
        self.assertEqual(ls.build_submission(self.DEEP, [], none=True),
                         {"task_id": "d1", "state": "none", "papers": []})
        with self.assertRaises(ValueError):
            ls.build_submission(self.WIDE, [], none=True)
        with self.assertRaises(ValueError):
            ls.build_submission(self.DEEP, [])
        with self.assertRaises(ValueError):
            ls.build_submission(self.DEEP, ["not an id"])

    def test_cmd_submit_writes_file_the_scorer_reads(self) -> None:
        from eval_submission import evaluate_submissions
        task = BY_ID["arb-deep-004"]
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "TASK.json").write_text(json.dumps({k: task[k] for k in ("task_id", "type", "category", "question")}))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ls.cmd_submit([task["arxiv_id"][0]], workdir=td), 0)
                self.assertEqual(ls.cmd_submit([], workdir=td), 2)  # bad call leaves the file as it was
            sub = json.loads((Path(td) / "submission.json").read_text())
        rep = evaluate_submissions([task], [sub])
        self.assertEqual(rep["metrics"]["passed_tasks"], 1)

    def test_cmd_submit_without_task_json(self) -> None:
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            self.assertEqual(ls.cmd_submit(["2308.04657"], workdir=td), 1)


class PreflightTests(unittest.TestCase):
    def test_refuses_without_key_and_never_calls_the_api(self) -> None:
        def boom(**kw):
            raise AssertionError("called")
        with self.assertRaises(SystemExit) as cm:
            th117.launch_preflight(check=boom, env={})
        self.assertIn("OPENALEX_API_KEY", str(cm.exception))

    def test_refuses_when_budget_check_fails(self) -> None:
        with self.assertRaises(SystemExit) as cm:
            th117.launch_preflight(check=lambda need_usd=0.0: (False, "HTTP 429"), env={"OPENALEX_API_KEY": "k"})
        self.assertIn("HTTP 429", str(cm.exception))

    def test_passes_with_key_and_budget(self) -> None:
        self.assertEqual(th117.launch_preflight(check=lambda need_usd=0.0: (True, "ok"), env={"OPENALEX_API_KEY": "k"}), "ok")

    def test_prompt_demands_submit_even_after_tool_failures(self) -> None:
        p = th117.build_prompt("SONNET", BY_ID["arb-deep-004"], 1200)
        self.assertIn("MUST finish by running", p)
        self.assertIn("never end your final turn without it", p)


class SessionUsageTests(unittest.TestCase):
    @staticmethod
    def res(inp, cc, cr, out, turns, cost):
        return json.dumps({"type": "result", "num_turns": turns, "total_cost_usd": cost,
                           "usage": {"input_tokens": inp, "cache_creation_input_tokens": cc,
                                     "cache_read_input_tokens": cr, "output_tokens": out}})

    def test_single_result_matches_parse_cli_usage(self) -> None:
        s = self.res(2, 10, 100, 5, 7, 0.1)
        self.assertEqual(th117.session_usage(s), th117.parse_cli_usage(s))

    def test_multi_result_sums_tokens_and_turns_not_cost(self) -> None:
        s = "\n".join([self.res(8, 8037, 35729, 1976, 7, 0.55), self.res(6, 1491, 36407, 142, 2, 0.55)])
        u = th117.session_usage(s)
        self.assertEqual(u["input_tokens"], 8 + 8037 + 35729 + 6 + 1491 + 36407)
        self.assertEqual(u["output_tokens"], 1976 + 142)
        self.assertEqual(u["num_turns"], 9)
        self.assertEqual(u["cost_usd"], 0.55)


class EstimateTests(unittest.TestCase):
    USAGE = {"runs": 2, "tasks": 80, "tokens": 200000.0, "cost_usd": 0.10, "turns": 10.0}

    def test_prior_usage_comes_from_ok_q4_runs(self) -> None:
        u = th117.prior_per_task_usage()
        self.assertGreater(u["runs"], 0)
        self.assertGreater(u["cost_usd"], 0)

    def test_session_count_and_multipliers(self) -> None:
        est = th117.estimate(10, 3, self.USAGE)
        self.assertEqual(est["total_sessions"], 90)
        rows = {r["arm"]: r for r in est["rows"]}
        self.assertEqual(rows["SONNET"]["est_cost_usd"], 3.0)
        self.assertEqual(rows["OPUS"]["est_cost_usd"], 15.0)
        self.assertEqual(rows["SONNET-DR"]["est_cost_usd"], 9.0)
        self.assertEqual(rows["SONNET-DR"]["agent_sessions"], 30 * (1 + th117.FAN_OUT))

    def test_dry_run_prints_and_launches_nothing(self) -> None:
        buf = io.StringIO()
        with mock.patch.object(th117.subprocess, "run", side_effect=AssertionError("launched")), redirect_stdout(buf):
            self.assertEqual(th117.main(["--dry-run"]), 0)
        text = buf.getvalue()
        self.assertIn("= 180 sessions", text)
        for arm in th117.ALL_ARMS:
            self.assertIn(f"| {arm} |", text)
        self.assertIn("Smoke gate", text)


class MechanismArmTests(unittest.TestCase):
    TASK = BY_ID["arb-deep-004"]

    def test_five_mechanism_arms_are_sonnet_plus_one_subcommand(self) -> None:
        import mechanisms
        self.assertEqual(len(th117.MECH_ARMS), 5)
        for arm in th117.MECH_ARMS:
            spec = th117.ARMS[arm]
            self.assertEqual((spec["model"], spec["subagents"]), ("claude-sonnet-5-5", False))
            self.assertIn(spec["mechanism"], mechanisms.names())
            cmd = th117.build_lean_cmd(arm)
            self.assertEqual(cmd[cmd.index("--tools") + 1], "Bash,Read,Write")  # same lean tools as SONNET
        self.assertEqual(th117.ALL_ARMS, ["SONNET", "SONNET-DR", "OPUS"])  # mechanism arms are opt-in

    def test_prompt_is_sonnet_prompt_plus_exactly_the_mechanism_prompt(self) -> None:
        import mechanisms
        base = th117.build_prompt("SONNET", self.TASK, 1200)
        for arm in th117.MECH_ARMS:
            mod = mechanisms.get(th117.ARMS[arm]["mechanism"])
            p = th117.build_prompt(arm, self.TASK, 1200)
            self.assertIn(mod.PROMPT, p)
            self.assertEqual(p.replace(th117.mechanism_block(th117.ARMS[arm]["mechanism"]) + "\n", ""), base)
        self.assertNotIn("## Mechanism", base)

    def test_workspace_gets_mechanisms_and_marker_only_for_mechanism_arms(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plain, mech = Path(td) / "p", Path(td) / "m"
            th117.setup_workspace("SONNET", self.TASK, plain, 600)
            th117.setup_workspace("SONNET+TH-111", self.TASK, mech, 600)
            self.assertFalse((plain / "mechanisms").exists())
            self.assertFalse((plain / ".protocol.json").exists())
            self.assertTrue((mech / "mechanisms" / "snowball.py").exists())
            marker = json.loads((mech / ".protocol.json").read_text())
            self.assertEqual(marker["mechanism"], "snowball")
            self.assertFalse((mech / "tasks.jsonl").exists())

    def test_env_sets_mech_python_and_llm_base_only_for_mechanism_arms(self) -> None:
        base = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp", "PATH": "/bin"}
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LIT_SEARCH_LLM_BASE", None)
            self.assertNotIn("LIT_SEARCH_LLM_BASE", th117.lean_env("SONNET", "t", 1, dict(base)))
            env = th117.lean_env("SONNET+TH-114", "t", 1, dict(base))
        self.assertIn("LIT_SEARCH_LLM_BASE", env)

    def test_env_carries_agent_cli_dir_and_model_switch_for_nested_claude(self) -> None:
        base = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp", "PATH": "/bin"}
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("Q4_MECH_MODELS", None)
            env = th117.lean_env("SONNET+TH-115", "t", 1, dict(base))
        self.assertEqual(env["LIT_SEARCH_AGENT_CLI_DIR"], str(th117.RESULTS_DB_DIR))
        self.assertEqual(env["Q4_MECH_MODELS"], "v2")

    def test_mechanism_trace_costs_are_added_to_the_session_cost(self) -> None:
        from mechanisms import trace as mtrace
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            self.assertEqual(th117.mechanism_cost_usd(ws), 0.0)
            mtrace.write_trace("rerank", {"result": {"cost_usd": 0.021}}, ws)
            mtrace.write_trace("rerank", {"result": {"cost_usd": 0.019}}, ws)
            mtrace.write_trace("snowball", {"result": {"ranked": []}}, ws)
            self.assertAlmostEqual(th117.mechanism_cost_usd(ws), 0.04, places=6)

    def test_run_session_cost_includes_nested_haiku_spend(self) -> None:
        from mechanisms import trace as mtrace

        def fake_run(cmd, cwd, env, capture_output, text, timeout):  # noqa: ANN001
            mtrace.write_trace("rerank", {"result": {"cost_usd": 0.05}}, Path(cwd))
            ev = {"type": "result", "usage": {"input_tokens": 10, "output_tokens": 5}, "total_cost_usd": 0.10, "num_turns": 2}
            return mock.Mock(stdout=json.dumps(ev) + "\n")

        base = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp", "PATH": "/bin"}
        task = dict(self.TASK)
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, base), \
                mock.patch.object(th117.subprocess, "run", fake_run):
            rec = th117.run_session("SONNET+TH-115", task, 1, Path(td), 60)
        self.assertAlmostEqual(rec["cost_usd"], 0.15, places=6)
        self.assertAlmostEqual(rec["mechanism_cost_usd"], 0.05, places=6)

    def test_fidelity_none_for_control_and_structural_for_mechanism(self) -> None:
        self.assertIsNone(th117.mechanism_fidelity("SONNET", Path("/nonexistent")))
        with tempfile.TemporaryDirectory() as td:
            fid = th117.mechanism_fidelity("SONNET+TH-115", Path(td))
        self.assertEqual((fid["mechanism"], fid["traces"], fid["used"], fid["structural_ok"]),
                         ("rerank", 0, False, False))
        self.assertTrue(fid["structural_missing"])

    def test_stub_mechanism_is_not_ready_and_dry_run_skips_it_with_reason(self) -> None:
        def stub_ready(name):
            return (False, f"mechanism '{name}': run() is still a NotImplementedError stub") if name == "lineage" \
                else (True, "ready")
        buf = io.StringIO()
        with mock.patch.object(th117, "mechanism_ready", stub_ready), redirect_stdout(buf):
            self.assertEqual(th117.main(["--dry-run", "--arms", "SONNET,SONNET+TH-113,SONNET+TH-111"]), 0)
        text = buf.getvalue()
        self.assertIn("SKIPPED SONNET+TH-113: mechanism 'lineage': run() is still a NotImplementedError stub", text)
        self.assertIn("| SONNET+TH-111 |", text)
        self.assertNotIn("| SONNET+TH-113 |", text)

    def test_launch_refuses_stub_arm_before_any_session(self) -> None:
        with mock.patch.object(th117, "mechanism_ready", lambda n: (False, "stub")), \
                mock.patch.object(th117.subprocess, "run", side_effect=AssertionError("launched")):
            with self.assertRaises(SystemExit) as cm:
                th117.main(["--arms", "SONNET+TH-111", "--max-usd", "5"])
        self.assertIn("refusing to launch", str(cm.exception))

    def test_real_stub_detection_sees_not_implemented(self) -> None:
        import importlib.util
        with tempfile.TemporaryDirectory() as td:
            def load(name: str, body: str):
                p = Path(td) / f"{name}.py"
                p.write_text(body)
                spec = importlib.util.spec_from_file_location(name, p)
                m = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(m)
                return m
            stub = load("stubm", "def run(a, c):\n    raise NotImplementedError('x')\ndef structural_check(t, w):\n    return []\n")
            real = load("realm", "def run(a, c):\n    return {}\ndef structural_check(t, w):\n    return []\n")
            with mock.patch.object(th117, "_mechanism_module", lambda n: stub if n == "s" else real):
                ok, why = th117.mechanism_ready("s")
                self.assertFalse(ok)
                self.assertIn("NotImplementedError stub", why)
                self.assertEqual(th117.mechanism_ready("r"), (True, "ready"))

    def test_dry_run_uses_smoke_measurements(self) -> None:
        # the TH-117 smoke alone (no tool arm measured): a tool arm falls back to SONNET x MECH_COST_FACTOR
        per = th117.smoke_per_arm(th117.SMOKE_RESULTS)
        self.assertAlmostEqual(per["SONNET"]["cost_usd"], 0.184876, places=5)
        self.assertAlmostEqual(per["SONNET-DR"]["cost_usd"], 0.550751, places=5)
        self.assertAlmostEqual(per["OPUS"]["cost_usd"], 0.360262, places=5)
        est = th117.estimate(10, 1, None, ["SONNET", "SONNET+TH-111"], per_arm=per)
        rows = {r["arm"]: r for r in est["rows"]}
        self.assertAlmostEqual(rows["SONNET"]["est_cost_per_session"], 0.1849, places=4)
        self.assertAlmostEqual(rows["SONNET+TH-111"]["est_cost_per_session"], 0.1849 * th117.MECH_COST_FACTOR, places=3)
        self.assertEqual(rows["SONNET+TH-111"]["cost_mult_vs_sonnet"], th117.MECH_COST_FACTOR)


class LedgerRecordingTests(unittest.TestCase):
    class Fake:
        def __init__(self, boom: bool = False) -> None:
            self.calls: list[tuple] = []
            self.boom = boom

        def start_run(self, **kw):
            if self.boom:
                raise RuntimeError("ledger down")
            self.calls.append(("start", kw))

        def append_outcomes(self, run_id, outcomes):
            self.calls.append(("outcomes", run_id, outcomes))

        def complete_run(self, run_id, **kw):
            self.calls.append(("complete", run_id, kw))

    GROUP = [{"task_id": "t1", "tokens": 100, "wall_s": 2.0, "outage": []},
             {"task_id": "t2", "tokens": 50, "wall_s": 1.5, "outage": []}]
    OUT = [{"item_id": "t1", "numeric_value": 1.0}, {"item_id": "t2", "numeric_value": 0.0}]

    def test_arm_theory_and_model_mapping(self) -> None:
        want = {"SONNET": ("CONTROL", None, "claude-sonnet-5-5"), "SONNET-DR": ("TH-118", "TH-118", "claude-sonnet-5-5"),
                "OPUS": ("TH-117", "TH-117", "claude-opus-5-5"),
                "SONNET+TH-111": ("TH-111", "TH-111", "claude-sonnet-5-5"),
                "SONNET+TH-115": ("TH-115", "TH-115", "claude-sonnet-5-5")}
        for arm, (la, tid, model) in want.items():
            fake = self.Fake()
            rec = th117.record_group(fake, arm, 2, self.GROUP, self.OUT, expected=2)
            start = fake.calls[0][1]
            self.assertEqual((start["question"], start["stage"]), ("Q4", "scored"))
            self.assertEqual((start["arm"], start["theory_id"], start["model"], start["benchmark_id"]),
                             (la, tid, model, "autoresearch-bench-s42"))
            self.assertEqual(rec["status"], "ok")
            self.assertEqual(fake.calls[-1][2]["tokens"], 150)
            self.assertNotIn("+", rec["ledger_run_id"])

    def test_incomplete_or_outage_group_is_recorded_failed(self) -> None:
        fake = self.Fake()
        rec = th117.record_group(fake, "OPUS", 1, self.GROUP[:1], self.OUT[:1], expected=2)
        self.assertEqual(rec["status"], "failed")
        self.assertIn("spend stop", rec["failure_reason"])
        out = th117.record_group(self.Fake(), "OPUS", 1, [dict(self.GROUP[0], outage=["x"])], self.OUT[:1], expected=1)
        self.assertIn("api_unavailable", out["failure_reason"])

    def test_smoke_records_under_its_own_wave(self) -> None:
        self.assertEqual(th117.ledger_wave(True, "stage2"), "smoke")
        self.assertEqual(th117.ledger_wave(False, "stage2"), "stage2")

    def test_run_all_records_run_ids_under_the_given_wave(self) -> None:
        def fake_session(arm, task, sample, work_dir, timeout_s):
            return {"arm": arm, "sample": sample, "task_id": task["task_id"], "tokens": 10, "cost_usd": 0.1,
                    "num_turns": 1, "wall_s": 0.1, "error": None, "outage": [], "mechanism": None,
                    "submission": {"task_id": task["task_id"], "state": "empty", "papers": []}}

        fake = self.Fake()
        ids = th117.load_subset()[:1]
        with tempfile.TemporaryDirectory() as td:
            th117.run_all(["SONNET"], ids, [1], 1, Path(td), 60, Path(td) / "o.json", ledger=fake,
                          session_fn=fake_session, wave="stage2")
        self.assertEqual(fake.calls[0][1]["run_id"], "th117-stage2-SONNET-s1-claude-sonnet-5-5")

    def test_ledger_failure_is_reported_not_raised(self) -> None:
        rec = th117.record_group(self.Fake(boom=True), "SONNET", 1, self.GROUP, self.OUT, expected=2)
        self.assertIn("ledger down", rec["error"])

    def test_cli_stages_and_refusal_keep_paid_sessions(self) -> None:
        ids = th117.smoke_task_ids(th117.load_subset(), TASKS)

        def session(arm, task, sample, work_dir, timeout_s):
            return {"arm": arm, "sample": sample, "task_id": task["task_id"], "tokens": 10,
                    "cost_usd": 0.1, "num_turns": 1, "wall_s": 1, "error": None,
                    "submission": {"task_id": task["task_id"], "state": "empty", "papers": []}}

        for smoke in (False, True):
            with self.subTest(smoke=smoke), tempfile.TemporaryDirectory() as td:
                out = Path(td) / "sessions.json"
                fake = self.Fake()
                refusal = th117.LedgerRefusal("POST", "/outcomes", {"code": "closed", "reason": "run closed"})
                with mock.patch.object(th117, "LedgerClient", return_value=fake), \
                     mock.patch.object(fake, "append_outcomes", side_effect=refusal), \
                     mock.patch.object(th117, "run_session", side_effect=session), \
                     mock.patch.object(th117, "launch_preflight"), \
                     mock.patch.object(th117, "load_subset", return_value=ids):
                    args = ["--wave", "smoke", "--arms", "SONNET", "--samples", "1", "--max-usd", "10",
                            "--prior-usd", "0", "--work-dir", td, "--out", str(out)]
                    with self.assertRaisesRegex(RuntimeError, "closed.*run closed"):
                        th117.main(args + (["--smoke"] if smoke else []))
                start, = fake.calls
                self.assertEqual((start[1]["question"], start[1]["stage"]), ("Q4", "smoke" if smoke else "scored"))
                saved = json.loads(out.read_text())
                self.assertEqual(saved["spent_usd"], 0.2)
                self.assertEqual({s["task_id"] for s in saved["sessions"]}, set(ids))
                self.assertEqual(saved["ledger"]["SONNET-s1"]["status"], "refused")
                self.assertEqual(saved["ledger"]["SONNET-s1"]["error"], str(refusal))


class SpendGuardTests(unittest.TestCase):
    EST = {"SONNET": 1.0, "OPUS": 2.0}

    def test_reserve_refuses_when_projected_spend_passes_cap_and_stays_tripped(self) -> None:
        g = th117.SpendGuard(5.0, self.EST, safety=1.0)
        a = g.reserve("OPUS")
        b = g.reserve("OPUS")                      # 2 + 2 in flight
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertIsNotNone(g.reserve("SONNET"))  # 4 + 1 = 5.0 fits the cap exactly
        self.assertIsNone(g.reserve("SONNET"))     # 5 + 1 would pass it
        self.assertIsNotNone(g.tripped)
        g.settle(a, 0.1)
        self.assertIsNone(g.reserve("SONNET"))     # sticky once tripped

    def test_measured_spend_counts_not_the_reservation(self) -> None:
        g = th117.SpendGuard(3.0, self.EST, safety=1.0)
        t = g.reserve("SONNET")
        g.settle(t, 0.2)
        self.assertAlmostEqual(g.spent, 0.2)
        self.assertIsNotNone(g.reserve("OPUS"))    # 0.2 + 2.0 <= 3.0

    def test_run_all_stops_starting_sessions_and_never_launches_past_cap(self) -> None:
        calls: list[tuple] = []

        def fake_session(arm, task, sample, work_dir, timeout_s):
            calls.append((arm, task["task_id"]))
            return {"arm": arm, "sample": sample, "task_id": task["task_id"], "tokens": 10, "cost_usd": 1.0,
                    "num_turns": 1, "wall_s": 0.1, "error": None, "outage": [], "mechanism": None,
                    "submission": {"task_id": task["task_id"], "state": "empty", "papers": []}}

        ids = th117.load_subset()[:4]
        guard = th117.SpendGuard(2.0, {"SONNET": 1.0}, safety=1.0)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "o.json"
            sessions = th117.run_all(["SONNET"], ids, [1], 1, Path(td), 60, out, guard=guard, session_fn=fake_session)
            saved = json.loads(out.read_text())
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(sessions), 2)
        self.assertEqual(len(saved["skipped"]), 2)
        self.assertIsNotNone(saved["spend_stop"])
        self.assertLessEqual(guard.spent, 2.0)

    def test_run_all_resume_skips_finished_jobs_and_keeps_them(self) -> None:
        calls: list[tuple] = []

        def fake_session(arm, task, sample, work_dir, timeout_s):
            calls.append((arm, task["task_id"], sample))
            return {"arm": arm, "sample": sample, "task_id": task["task_id"], "tokens": 10, "cost_usd": 0.1,
                    "num_turns": 1, "wall_s": 0.1, "error": None, "outage": [], "mechanism": None,
                    "submission": {"task_id": task["task_id"], "state": "empty", "papers": []}}

        ids = th117.load_subset()[:2]
        prior = [fake_session("SONNET", {"task_id": ids[0]}, 1, None, 0)]
        calls.clear()
        with tempfile.TemporaryDirectory() as td:
            sessions = th117.run_all(["SONNET"], ids, [1], 1, Path(td), 60, Path(td) / "o.json",
                                     session_fn=fake_session, prior=prior)
        self.assertEqual(calls, [("SONNET", ids[1], 1)])
        self.assertEqual(len(sessions), 2)

    def test_real_run_requires_max_usd(self) -> None:
        with mock.patch.object(th117.subprocess, "run", side_effect=AssertionError("launched")):
            with self.assertRaises(SystemExit) as cm:
                th117.main(["--arms", "SONNET"])
        self.assertIn("--max-usd", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
