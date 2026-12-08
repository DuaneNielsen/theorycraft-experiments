#!/usr/bin/env python3
"""Unit tests for the Q4 runners: shared agent_cli helper, arm/theory alignment across both
benchmarks, sandbox isolation and an offline end-to-end run with a fake agent."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
ARB = ROOT.parent / "autoresearch-bench"
RESULTS_DB = ROOT.parents[1] / "lib"
for p in (str(RESULTS_DB), str(ROOT), str(ARB)):
    if p not in sys.path:
        sys.path.insert(0, p)

import agent_cli  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


lit = _load("lit26_run_bench", ROOT / "run_bench.py")
# test_eval may already have imported the Frontier evaluator under this name.
with mock.patch.dict(sys.modules, {"eval_submission": _load("arb_eval", ARB / "eval_submission.py")}):
    arb = _load("arb_run_bench", ARB / "run_bench.py")


class FakeLedger:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def start_run(self, **kw):
        self.calls.append(("start", kw))

    def append_outcomes(self, run_id, outcomes):
        self.calls.append(("outcomes", run_id, outcomes))

    def complete_run(self, run_id, **kw):
        self.calls.append(("complete", run_id, kw))


class AgentCliTests(unittest.TestCase):
    def test_claude_cmd_pins_model_and_allowlists_tools(self) -> None:
        cmd = agent_cli.build_agent_cmd("claude", "claude-sonnet-5-5", "do it", 60)
        self.assertEqual(cmd[:3], ["claude", "-p", "do it"])
        self.assertEqual(cmd[cmd.index("--model") + 1], "claude-sonnet-5-5")
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        tools = cmd[cmd.index("--tools") + 1]
        self.assertEqual(tools, cmd[cmd.index("--allowedTools") + 1])
        self.assertNotIn("Agent", tools.split(","))
        for flag in ("--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
            self.assertIn(flag, cmd)

    def test_agy_cmd_and_unknown_runner(self) -> None:
        cmd = agent_cli.build_agent_cmd("agy", "m", "p", 30)
        self.assertEqual(cmd[0], "agy")
        self.assertIn("30s", cmd)
        with self.assertRaises(ValueError):
            agent_cli.build_agent_cmd("nope", "m", "p", 30)

    def test_defaults_are_claude_sonnet(self) -> None:
        self.assertEqual(agent_cli.DEFAULT_RUNNER, "claude")
        self.assertEqual(agent_cli.DEFAULT_MODEL, "claude-sonnet-5-5")
        self.assertIs(lit.DEFAULT_MODEL, agent_cli.DEFAULT_MODEL)
        self.assertIs(arb.DEFAULT_MODEL, agent_cli.DEFAULT_MODEL)

    def test_parse_usage_prefers_result_event(self) -> None:
        stream = "\n".join([
            json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 5, "output_tokens": 3}}}),
            "not json",
            json.dumps({"type": "result", "num_turns": 7, "total_cost_usd": 0.25,
                        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 100,
                                  "cache_read_input_tokens": 1000, "output_tokens": 50}}),
        ])
        u = agent_cli.parse_cli_usage(stream)
        self.assertEqual(u["input_tokens"], 1110)
        self.assertEqual(u["output_tokens"], 50)
        self.assertEqual(u["tokens"], 1160)
        self.assertEqual(u["cost_usd"], 0.25)
        self.assertEqual(u["num_turns"], 7)

    def test_parse_usage_without_result_uses_max(self) -> None:
        stream = json.dumps({"usage": {"input_tokens": 4, "output_tokens": 2}}) + "\n" + json.dumps(
            {"usage": {"input_tokens": 9, "output_tokens": 1}})
        u = agent_cli.parse_cli_usage(stream)
        self.assertEqual((u["input_tokens"], u["output_tokens"], u["cost_usd"]), (9, 2, 0.0))

    def test_sum_usage(self) -> None:
        tot = agent_cli.sum_usage([{"tokens": 3, "cost_usd": 0.1}, {"tokens": 4, "cost_usd": 0.2, "num_turns": 2}])
        self.assertEqual(tot["tokens"], 7)
        self.assertAlmostEqual(tot["cost_usd"], 0.3)
        self.assertEqual(tot["num_turns"], 2)


class ArmAlignmentTests(unittest.TestCase):
    def test_both_benchmarks_share_arms_and_ledger_mapping(self) -> None:
        self.assertEqual(lit.ALL_ARMS, arb.ALL_ARMS)
        self.assertEqual(lit.ARM_TO_LEDGER, arb.ARM_TO_LEDGER)
        self.assertEqual(set(lit.ARM_ADDENDA), set(lit.ALL_ARMS))

    def test_protocols_state_their_theory_mechanism(self) -> None:
        expect = {
            "th111_snowball": ("TH-111", "--direction both"),
            "th112_cocitation": ("TH-112", "related <id>"),
            "th113_genealogy": ("TH-113", "author-works"),
            "th114_rag_refine": ("TH-114", "negative-result"),
            "th115_rerank_audit": ("TH-115", "verify-id"),
        }
        for arm, (tid, mech) in expect.items():
            self.assertIn(tid, lit.ARM_ADDENDA[arm], arm)
            self.assertIn(mech, lit.ARM_ADDENDA[arm], arm)
            self.assertIn(tid, arb._arm_protocol_block(arm), arm)
        self.assertNotIn("TH-", lit.ARM_ADDENDA["control"])

    def test_ledger_run_ids_carry_wave_and_model(self) -> None:
        self.assertEqual(lit.ledger_run_id_for("control", 2, "claude-sonnet-5-5", "q4"),
                         "lit26-q4-control-s2-claude-sonnet-5-5")


class PreflightTests(unittest.TestCase):
    @staticmethod
    def _resp(remaining: str, prepaid: str = "0"):
        r = _Resp(b"{}")
        r.headers = {"x-ratelimit-remaining-usd": remaining, "x-ratelimit-prepaid-remaining-usd": prepaid}
        return r

    def test_prepaid_credits_count(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: self._resp("0.30", "20")):
            self.assertTrue(agent_cli.openalex_preflight(need_usd=3.0)[0])

    def test_refuses_when_budget_below_need(self) -> None:
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: self._resp("0.30")):
            self.assertFalse(agent_cli.openalex_preflight(need_usd=0.43)[0])
            self.assertTrue(agent_cli.openalex_preflight(need_usd=0.20)[0])


class SandboxTests(unittest.TestCase):
    def test_sandbox_holds_only_public_inputs(self) -> None:
        task = lit.load_tasks(1)[0]
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "ws"
            prompt = lit.setup_workspace("th115_rerank_audit", ws, task)
            self.assertEqual(sorted(p.name for p in ws.iterdir()),
                             [".protocol.json", "PROMPT.md", "lit_search.py", "queries.json"])
            self.assertEqual(json.loads((ws / ".protocol.json").read_text()), {"arm": "th115_rerank_audit"})
            q = json.loads((ws / "queries.json").read_text())
            self.assertEqual(q, [{"task_id": task["task_id"], "domain": task["domain"], "query": task["query"]}])
            blob = (ws / "queries.json").read_text() + prompt
            for gold in task.get("gold_papers") or task.get("papers") or []:
                title = gold.get("title") if isinstance(gold, dict) else None
                if title:
                    self.assertNotIn(title, blob)

    def test_prompts_state_the_time_limit(self) -> None:
        task = lit.load_tasks(1)[0]
        with tempfile.TemporaryDirectory() as td:
            self.assertIn("15 minutes", lit.setup_workspace("control", Path(td) / "a", task, 900))
            t = {"task_id": "t", "type": "deep", "category": "c", "question": "q"}
            self.assertIn("15 minutes", arb.setup_task_workspace("control", t, Path(td) / "b", 900))

    def test_leak_hits(self) -> None:
        self.assertEqual(lit.leak_hits('{"tool":"Read","path":"../../tasks.jsonl"}'), ["tasks.jsonl"])
        self.assertEqual(lit.leak_hits("clean"), [])


FAKE_AGENT = r'''
import json
q = json.load(open("queries.json"))[0]
papers = json.load(open(%r))[q["task_id"]]
json.dump({"submissions": {q["task_id"]: papers}}, open("submission.json", "w"))
print(json.dumps({"type": "result", "num_turns": 1, "total_cost_usd": 0.01,
                  "usage": {"input_tokens": 100, "output_tokens": 10}}))
'''


class EndToEndTests(unittest.TestCase):
    def test_offline_run_merges_topics_and_streams_outcomes(self) -> None:
        tasks = lit.load_tasks(2)
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            # Topic 0 submits its gold set; topic 1 submits nothing.
            answers = {tasks[0]["task_id"]: [{"arxiv_id": g["arxiv_id"], "role": g.get("role")}
                                             for g in tasks[0]["papers"]],
                       tasks[1]["task_id"]: []}
            ans_path = tdp / "answers.json"
            ans_path.write_text(json.dumps(answers))
            eval_tasks = tdp / "eval.jsonl"
            eval_tasks.write_text("".join(json.dumps(t) + "\n" for t in tasks))
            ledger = FakeLedger()
            results: list = []
            fake = lambda runner, model, prompt, timeout_s: [sys.executable, "-c", FAKE_AGENT % str(ans_path)]
            with mock.patch.object(lit, "build_agent_cmd", side_effect=fake):
                rec = lit.run_one("control", 1, "claude", "claude-sonnet-5-5", tasks, eval_tasks, tdp / "work",
                                  60, 2, True, results, tdp / "out.json", ledger, "q4test")
            self.assertEqual(rec["total_tasks"], 2)
            self.assertEqual(rec["tokens"], 220)
            self.assertAlmostEqual(rec["cost_usd"], 0.02)
            self.assertEqual(rec["leak_suspects"], {})
            scores = rec["per_task_composite"]
            self.assertGreater(scores[tasks[0]["task_id"]], 0.9)
            self.assertEqual(scores[tasks[1]["task_id"]], 0.0)
            streamed = ledger.calls[1][2]
            self.assertTrue(all(isinstance(o["numeric_value"], float) and o["weight"] == 1.0 for o in streamed))
            self.assertEqual({o["item_id"]: o["numeric_value"] for o in streamed}, scores)
            kinds = [c[0] for c in ledger.calls]
            self.assertEqual(kinds, ["start", "outcomes", "complete"])
            self.assertEqual(ledger.calls[0][1]["question"], "Q4")
            self.assertEqual(ledger.calls[0][1]["stage"], "scored")
            self.assertEqual(ledger.calls[2][2]["status"], "ok")
            self.assertEqual(json.loads((tdp / "out.json").read_text())[0]["run_id"], "control-s1")

    def test_both_clis_stop_on_refusal_and_preserve_evidence(self) -> None:
        agent = """open('submission.json', 'w').write('{}')
print('{"type":"result","total_cost_usd":0.25,"usage":{"output_tokens":7}}')"""
        for runner in (arb, lit):
            for refused in ("runs", "outcomes", "complete"):
                with self.subTest(runner=runner.__name__, refused=refused), tempfile.TemporaryDirectory() as td:
                    work = Path(td) / "work"
                    out = Path(td) / "out.json"
                    run_dir = work / "control-s1"
                    run_dir.mkdir(parents=True)
                    previous = run_dir / "previous-stream"
                    previous.write_text("previous session")
                    calls = []

                    def respond(req, timeout):
                        operation = req.full_url.rsplit("/", 1)[-1]
                        calls.append(operation)
                        if operation == "runs":
                            self.assertEqual(json.loads(req.data)["tags"], {"question": "Q4", "stage": "scored"})
                        if operation == refused:
                            return _Resp(b'{"ok":false,"applied":false,"code":"closed","reason":"run closed"}')
                        return _Resp(b'{"ok":true}')

                    args = ["runner", "--work-dir", str(work), "--out", str(out), "--skip-preflight",
                            "--limit", "1", "--wave", "smoke"]
                    args += ["--offline-eval"] if runner is lit else ["--split", "deep"]
                    with mock.patch.object(sys, "argv", args), mock.patch("urllib.request.urlopen", respond), \
                         mock.patch.object(runner, "agent_env", return_value={}), \
                         mock.patch.object(runner, "build_agent_cmd", return_value=[sys.executable, "-c", agent]) as cmd:
                        with self.assertRaisesRegex(runner.LedgerRefusal, "closed.*run closed"):
                            runner.main()
                    steps = ["runs", "outcomes", "complete"]
                    self.assertEqual(calls, steps[:steps.index(refused) + 1])
                    if refused == "runs":
                        cmd.assert_not_called()
                        self.assertEqual(previous.read_text(), "previous session")
                    else:
                        record, = json.loads(out.read_text())
                        self.assertEqual(record["status"], "failed")
                        self.assertIn("run closed", record["ledger_error"])
                        self.assertEqual((record["cost_usd"], record["tokens"]), (0.25, 7))
                        self.assertTrue((run_dir / "eval_report.json").is_file())
                        stream, = run_dir.glob("*/agent_stream.jsonl")
                        self.assertIn("0.25", stream.read_text())
                        if runner is arb:
                            with mock.patch.object(sys, "argv", args + ["--wave-mode", "--blocks", "1"]), \
                                 mock.patch.object(arb, "run_sample") as rerun:
                                with self.assertRaisesRegex(RuntimeError, "run closed"):
                                    arb.main()
                                rerun.assert_not_called()


class OutageTests(unittest.TestCase):
    def test_outage_markers(self) -> None:
        self.assertEqual(agent_cli.outage_hits('{"error": "api_unavailable", "marker": "LIT_SEARCH_OUTAGE"}'),
                         ["LIT_SEARCH_OUTAGE"])
        self.assertTrue(agent_cli.outage_hits('{"error":"Rate limit","reason":"daily_budget","retryAfter":1}'))
        self.assertEqual(agent_cli.outage_hits("all good"), [])

    def test_prompts_and_tool_source_are_not_outages(self) -> None:
        # Agents read PROMPT.md and may read lit_search.py; neither is evidence of an outage.
        texts = [lit.BASE_INSTRUCTIONS + a for a in lit.ARM_ADDENDA.values()]
        texts.append((ARB / "lit_search.py").read_text())
        texts.append(arb.setup_task_workspace.__doc__ or "")
        with tempfile.TemporaryDirectory() as td:
            task = {"task_id": "t", "type": "wide", "category": "c", "question": "q"}
            texts.append(arb.setup_task_workspace("th115_rerank_audit", task, Path(td) / "w"))
        for text in texts:
            self.assertEqual(agent_cli.outage_hits(text), [], text[:80])
            self.assertEqual(agent_cli.outage_hits(json.dumps({"content": text})), [], text[:80])

    def test_prompt_routes_api_calls_through_lit_search(self) -> None:
        self.assertIn("api_unavailable", lit.BASE_INSTRUCTIONS)
        self.assertNotIn("directly.", lit.BASE_INSTRUCTIONS.replace("do not call the APIs directly", ""))

    def test_outage_run_is_failed_not_scored(self) -> None:
        tasks = lit.load_tasks(1)
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            eval_tasks = tdp / "eval.jsonl"
            eval_tasks.write_text(json.dumps(tasks[0]) + "\n")
            agent = 'print(\'{"error": "api_unavailable", "marker": "LIT_SEARCH_OUTAGE", "detail": "x"}\')'
            ledger = FakeLedger()
            with mock.patch.object(lit, "build_agent_cmd", side_effect=lambda *a: [sys.executable, "-c", agent]):
                rec = lit.run_one("control", 1, "claude", "m", tasks, eval_tasks, tdp / "w", 60, 1, True, [],
                                  tdp / "o.json", ledger, "t")
            self.assertEqual(rec["status"], "failed")
            self.assertEqual(ledger.calls[-1][2]["status"], "failed")
            self.assertIn("api_unavailable", ledger.calls[-1][2]["failure_reason"])


class ProtocolGateTests(unittest.TestCase):
    """A treatment run whose agents skipped the arm's protocol is failed, not scored as evidence."""

    def test_gate_text_and_marker_only_for_treatments(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            task = lit.load_tasks(1)[0]
            for arm in ("control", "th112_cocitation"):
                ws = Path(td) / arm
                lit.setup_workspace(arm, ws, task)
                prompt = (ws / "PROMPT.md").read_text()
                self.assertEqual("protocol-check" in prompt, arm != "control")
                self.assertEqual((ws / ".protocol.json").exists(), arm != "control")
                ws2 = Path(td) / ("arb-" + arm)
                arb_prompt = arb.setup_task_workspace(arm, {"task_id": "t", "type": "wide", "category": "c", "question": "q"}, ws2)
                self.assertEqual("protocol-check" in arb_prompt, arm != "control")
                self.assertEqual((ws2 / ".protocol.json").exists(), arm != "control")

    def _run(self, arm: str, log_lines: list) -> dict:
        tasks = lit.load_tasks(1)
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            eval_tasks = tdp / "eval.jsonl"
            eval_tasks.write_text(json.dumps(tasks[0]) + "\n")
            log = "".join(json.dumps(c) + "\n" for c in log_lines)
            agent = (f"open('.lit_search_log.jsonl','w').write({log!r}); "
                     f"open('submission.json','w').write('{{\"submissions\": {{}}}}')")
            ledger = FakeLedger()
            with mock.patch.object(lit, "build_agent_cmd", side_effect=lambda *a: [sys.executable, "-c", agent]):
                return lit.run_one(arm, 1, "claude", "m", tasks, eval_tasks, tdp / "w", 60, 1, True, [],
                                   tdp / "o.json", ledger, "t")

    def test_skipped_protocol_fails_the_run(self) -> None:
        rec = self._run("th112_cocitation", [{"cmd": "search-arxiv", "query": "x"}])
        self.assertEqual(rec["status"], "failed")
        self.assertEqual(rec["protocol_compliance"], 0.0)
        self.assertIn("protocol_not_executed", rec["failure_reason"])

    def test_executed_protocol_passes_the_gate(self) -> None:
        calls = [{"cmd": "related", "identifier": "a"}, {"cmd": "related", "identifier": "b"},
                 {"cmd": "citations", "identifier": "a", "direction": "backward"},
                 {"cmd": "citations", "identifier": "b", "direction": "both"}]
        rec = self._run("th112_cocitation", calls)
        self.assertEqual(rec["protocol_compliance"], 1.0)
        self.assertNotIn("protocol_not_executed", rec.get("failure_reason") or "")

    def test_control_is_never_gated(self) -> None:
        self.assertEqual(self._run("control", [])["protocol_compliance"], 1.0)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class VerifierOutageTests(unittest.TestCase):
    """An API refusal must raise; only a 404 / empty feed means 'not found'."""

    def setUp(self) -> None:
        # Load THIS benchmark's evaluator by path (autoresearch-bench has a module of the same name).
        self.ev = _load("lit26_eval_submission", ROOT / "eval_submission.py")
        self.v = self.ev.PaperVerifier(None)
        self.v.retry_base_s = 0.0

    def test_refusal_raises(self) -> None:
        err = urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b"daily_budget"))
        with mock.patch.object(self.ev.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(self.ev.VerificationUnavailable):
                self.v.verify(self.ev.parse_submitted_item({"arxiv_id": "2501.00001"}))

    def test_not_found_is_unverified(self) -> None:
        def fake(req, timeout=15):
            if "openalex" in req.full_url:
                raise urllib.error.HTTPError("u", 404, "x", {}, io.BytesIO(b""))
            return _Resp(b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>')

        with mock.patch.object(self.ev.urllib.request, "urlopen", side_effect=fake), \
             mock.patch.object(self.ev.time, "sleep", lambda s: None):
            ok, _ = self.v.verify(self.ev.parse_submitted_item({"arxiv_id": "2501.00002"}))
        self.assertFalse(ok)


class TelemetryEnvTests(unittest.TestCase):
    """Agent sessions must export telemetry: --setting-sources project skips the user settings env."""

    def _settings(self, d: str, env: dict) -> str:
        p = Path(d) / "settings.json"
        p.write_text(json.dumps({"env": env}))
        return str(p)

    def test_copies_otel_from_settings_and_tags_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            sp = self._settings(d, {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp",
                                    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4328", "UNRELATED": "x"})
            env = agent_cli.agent_env(base={}, tags={"bench": "b", "arm": "a,b"}, settings_path=sp)
        self.assertEqual(env["OTEL_METRICS_EXPORTER"], "otlp")
        self.assertEqual(env["OTEL_EXPORTER_OTLP_ENDPOINT"], "http://localhost:4328")
        self.assertNotIn("UNRELATED", env)
        self.assertIn("workspace.name=emcp-bench", env["OTEL_RESOURCE_ATTRIBUTES"])
        self.assertIn("arm=a_b", env["OTEL_RESOURCE_ATTRIBUTES"])

    def test_refuses_to_launch_without_an_exporter(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            sp = self._settings(d, {"CLAUDE_CODE_ENABLE_TELEMETRY": "1"})
            with self.assertRaises(RuntimeError):
                agent_cli.agent_env(base={}, settings_path=sp)


if __name__ == "__main__":
    unittest.main()
