#!/usr/bin/env python3
"""Tests for the Q4 fair re-test mechanism framework: registry, trace writer, sentinel, CLI dispatch,
venv re-exec and the per-mechanism protocol check. No network, no model: mechanisms are faked."""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402
import mechanisms  # noqa: E402
from mechanisms import trace as mt  # noqa: E402

EXPECTED = {
    "snowball": ("th111_snowball", "TH-111", False),
    "cocite-ppr": ("th112_cocitation", "TH-112", False),
    "lineage": ("th113_genealogy", "TH-113", False),
    "fulltext-rag": ("th114_rag_refine", "TH-114", True),
    "rerank": ("th115_rerank_audit", "TH-115", True),
}


class FakeResp(io.BytesIO):
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_mechanism(name="snowball", ranked=None, missing=None, raise_run=None, keep_legacy=False):
    def add_arguments(p):
        p.add_argument("--seeds", required=True)

    def run(args, ctx):
        if raise_run:
            raise raise_run
        ctx.api._http_get(ctx.api.OPENALEX_API + "/works?x")
        return {"inputs": {"seeds": args.seeds.split(","), "question": ctx.question},
                "params": {"k": 25}, "counts": {"pool": 3}, "ranked": ranked or [{"id": "W1"}], "gpu_s": 0.5}

    def structural_check(traces, workdir):
        return list(missing or [])

    return types.SimpleNamespace(NAME=name, ARM="th111_snowball", THEORY="TH-111", RULE="r", PROMPT="p",
                                 KEEP_LEGACY_RULE=keep_legacy, add_arguments=add_arguments, run=run,
                                 structural_check=structural_check)


class InWorkdir(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.wd = Path(self.td.name)
        self.cwd = os.getcwd()
        os.chdir(self.wd)
        self.p = mock.patch.object(ls, "CACHE_DIR", self.wd / "cache")
        self.p.start()

    def tearDown(self) -> None:
        self.p.stop()
        os.chdir(self.cwd)
        self.td.cleanup()


class RegistryTests(unittest.TestCase):
    def test_every_mechanism_is_registered_with_its_arm(self) -> None:
        mods = mechanisms.load_all()
        self.assertEqual(list(mods), list(EXPECTED))
        for name, (arm, theory, legacy) in EXPECTED.items():
            m = mods[name]
            self.assertEqual((m.ARM, m.THEORY, m.KEEP_LEGACY_RULE), (arm, theory, legacy))
            self.assertTrue(m.RULE and m.PROMPT)
            self.assertIn(f"lit_search.py {name}", m.PROMPT)
        self.assertEqual(set(mechanisms.by_arm()), {v[0] for v in EXPECTED.values()})
        with self.assertRaises(KeyError):
            mechanisms.get("nope")

    def test_every_mechanism_is_implemented(self) -> None:
        # All five TH-111..115 mechanisms are built (Q4-T8-BUILD-*): an empty trace list is a structural
        # failure the mechanism reports itself, never NotImplementedError.
        for name, m in mechanisms.load_all().items():
            missing = m.structural_check([], Path("."))
            self.assertIsInstance(missing, list, name)
            self.assertTrue(missing, f"{name}: no traces must not pass the structural check")
            self.assertFalse(any("not implemented" in str(x).lower() for x in missing), (name, missing))

    def test_agent_facing_code_names_no_gold_or_verifier_files(self) -> None:
        # lit_search.py and mechanisms/ are copied into agent workspaces; the runner also scans
        # transcripts for these names as leak markers.
        banned = ("tasks.jsonl", "verified_cache", "eval_submission", "eval_report", "submissions.jsonl")
        files = [ROOT / "lit_search.py", *sorted((ROOT / "mechanisms").glob("*.py"))]
        for f in files:
            text = f.read_text(encoding="utf-8")
            for b in banned:
                self.assertNotIn(b, text, f"{f.name} mentions {b}")


class TraceTests(InWorkdir):
    def test_trace_numbering_sha_and_sentinels(self) -> None:
        p1, s1 = mt.write_trace("snowball", {"result": {"ranked": [1]}}, self.wd)
        p2, s2 = mt.write_trace("snowball", {"result": {"ranked": [2]}}, self.wd)
        p3, _ = mt.write_trace("rerank", {"result": {"ranked": [1]}}, self.wd)
        self.assertEqual([p1.name, p2.name, p3.name], ["snowball-1.json", "snowball-2.json", "rerank-1.json"])
        self.assertEqual(s1, mt.result_sha8({"ranked": [1]}))
        self.assertNotEqual(s1, s2)
        self.assertEqual(len(s1), 8)
        traces = mt.load_traces(self.wd, "snowball")
        self.assertEqual([t["n"] for t in traces], [1, 2])
        self.assertEqual(traces[0]["sha8"], s1)
        self.assertEqual(len(mt.load_traces(self.wd)), 3)
        out = mt.render_output("snowball", s1, p1, {"ranked": [{"id": "W1"}]}).splitlines()
        self.assertEqual(out[0], f"MECHANISM_OUTPUT {s1}")
        self.assertEqual(out[-1], f"MECHANISM_OUTPUT {s1}")
        self.assertEqual(mt.SENTINEL_RE.findall("\n".join(out)), [s1, s1])
        disp = mt.render_output("x", s1, p1, {"display": "hello\n"})
        self.assertEqual(disp.splitlines()[1], "hello")

    def test_unreadable_trace_is_skipped(self) -> None:
        (self.wd / mt.TRACE_DIR).mkdir()
        (self.wd / mt.TRACE_DIR / "snowball-1.json").write_text("{not json")
        self.assertEqual(mt.load_traces(self.wd, "snowball"), [])


class CliDispatchTests(InWorkdir):
    def _main(self, argv, mods):
        fake_pkg = types.SimpleNamespace(load_all=lambda: mods, names=lambda: list(mods),
                                         MECH_PYTHON_ENV="LIT_SEARCH_MECH_PYTHON")
        with mock.patch.object(ls, "_mechanisms", return_value=fake_pkg), \
             mock.patch.object(sys, "argv", ["lit_search.py", *argv]), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = ls.main()
        return code, out.getvalue()

    def test_mechanism_call_writes_trace_prints_sentinel_and_logs(self) -> None:
        Path("TASK.json").write_text(json.dumps({"task_id": "t1", "question": "what?"}))
        with mock.patch.object(ls.urllib.request, "urlopen", return_value=FakeResp(b"{}")):
            code, out = self._main(["snowball", "--seeds", "2401.00001,2401.00002"], {"snowball": fake_mechanism()})
        self.assertEqual(code, 0)
        lines = out.splitlines()
        sha = mt.SENTINEL_RE.match(lines[0]).group(1)
        self.assertEqual(lines[-1], f"MECHANISM_OUTPUT {sha}")
        [tr] = mt.load_traces(self.wd, "snowball")
        self.assertEqual(tr["sha8"], sha)
        self.assertEqual(tr["task_id"], "t1")
        self.assertEqual(tr["result"]["inputs"]["question"], "what?")
        self.assertEqual(tr["cost"]["openalex_calls"], 1)
        self.assertEqual(tr["cost"]["gpu_s"], 0.5)
        self.assertEqual(tr["args"]["seeds"], "2401.00001,2401.00002")
        [logged] = [json.loads(x) for x in Path(ls.LOG_NAME).read_text().splitlines()]
        self.assertEqual((logged["cmd"], logged["mechanism"]), ("snowball", "snowball"))
        self.assertEqual(logged["args"]["seeds"], "2401.00001,2401.00002")

    def test_stub_reports_not_implemented_without_trace(self) -> None:
        code, out = self._main(["snowball", "--seeds", "a,b"],
                               {"snowball": fake_mechanism(raise_run=NotImplementedError("stub"))})
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out)["error"], "not_implemented")
        self.assertEqual(mt.load_traces(self.wd), [])

    def test_mechanism_outage_carries_marker(self) -> None:
        code, out = self._main(["snowball", "--seeds", "a,b"],
                               {"snowball": fake_mechanism(raise_run=ls.ApiUnavailable("daily_budget"))})
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["marker"], "LIT_SEARCH_OUTAGE")

    def test_mechanism_subcommands_are_registered(self) -> None:
        # Each mechanism subcommand parses (--help exits 0); running them needs the network, which the
        # per-mechanism test files cover with fixtures.
        for sub in ("snowball", "cocite-ppr", "lineage", "fulltext-rag", "rerank"):
            with mock.patch.object(sys, "argv", ["lit_search.py", sub, "--help"]), \
                 mock.patch.dict(os.environ, {"LIT_SEARCH_MECH_PYTHON": ""}), \
                 mock.patch("sys.stdout", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as cm:
                    ls.main()
            self.assertEqual(cm.exception.code, 0, sub)


class ReexecTests(unittest.TestCase):
    def test_reexec_only_for_mechanisms_with_a_different_python(self) -> None:
        with tempfile.NamedTemporaryFile() as py, mock.patch.object(ls.os, "execv") as ex, \
             mock.patch.dict(os.environ, {"LIT_SEARCH_MECH_PYTHON": py.name}, clear=False):
            os.environ.pop("LIT_SEARCH_REEXEC", None)
            ls._reexec_under_mech_python(["lit_search.py", "search-arxiv", "q"])
            ex.assert_not_called()
            ls._reexec_under_mech_python(["lit_search.py", "snowball", "--seeds", "a,b"])
            ex.assert_called_once()
            self.assertEqual(ex.call_args[0][0], py.name)
            self.assertEqual(ex.call_args[0][1][2:], ["snowball", "--seeds", "a,b"])
            ex.reset_mock()
            ls._reexec_under_mech_python(["lit_search.py", "snowball"])  # REEXEC=1 now set: no loop
            ex.assert_not_called()
            os.environ.pop("LIT_SEARCH_REEXEC", None)


class MechanismProtocolTests(InWorkdir):
    def _marker(self, arm, mech):
        Path(ls.PROTOCOL_NAME).write_text(json.dumps({"arm": arm, "protocol": "q5", "mechanism": mech}))

    def test_no_trace_is_missing(self) -> None:
        self._marker("th111_snowball", "snowball")
        r = ls.check_protocol("th111_snowball", self.wd)
        self.assertFalse(r["ok"])
        self.assertEqual(r["mechanism"], "snowball")
        self.assertIn("no trace", r["missing"][0])

    def test_real_structural_check_rejects_an_empty_snowball(self) -> None:
        self._marker("th111_snowball", "snowball")
        mt.write_trace("snowball", {"result": {"ranked": []}}, self.wd)
        r = ls.check_protocol("th111_snowball", self.wd)
        self.assertFalse(r["ok"])
        self.assertTrue(r["missing"])
        self.assertFalse(any("not implemented" in m for m in r["missing"]), r)
        # The Q4 citations rule is NOT applied to a mechanism arm that does not keep it.
        self.assertFalse(any("search queries" in m for m in r["missing"]), r)

    def test_structural_check_result_and_legacy_rule(self) -> None:
        pkg = types.SimpleNamespace(get=lambda n: fake_mechanism(missing=[] if n == "snowball" else ["x"]))
        mt.write_trace("snowball", {"result": {"ranked": []}}, self.wd)
        with mock.patch.object(ls, "_mechanisms", return_value=pkg):
            r = ls.check_protocol("th111_snowball", self.wd, mechanism="snowball")
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["traces"], 1)
        legacy = types.SimpleNamespace(get=lambda n: fake_mechanism(keep_legacy=True))
        with mock.patch.object(ls, "_mechanisms", return_value=legacy):
            r = ls.check_protocol("th114_rag_refine", self.wd, mechanism="snowball")
            self.assertFalse(r["ok"])
            self.assertTrue(any("search queries" in m for m in r["missing"]), r)

    def test_protocol_check_cli_uses_marker_mechanism(self) -> None:
        self._marker("th115_rerank_audit", "rerank")
        with mock.patch.object(sys, "argv", ["lit_search.py", "protocol-check"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ls.main(), 1)
        res = json.loads(out.getvalue())
        self.assertEqual(res["mechanism"], "rerank")
        # rerank keeps the Q4 verify-id rule: submission.json is still demanded.
        self.assertTrue(any("submission.json" in m for m in res["missing"]), res)


if __name__ == "__main__":
    unittest.main()
