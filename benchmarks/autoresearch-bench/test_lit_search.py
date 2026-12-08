#!/usr/bin/env python3
"""Unit tests for lit_search.py's HTTP layer: cache, retry, outage vs not-found, API key header."""
from __future__ import annotations

import io
import os
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402


class FakeResp(io.BytesIO):
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code: int, body: str = "", headers: dict | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("u", code, "x", headers or {}, io.BytesIO(body.encode()))


class LitSearchHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.p = [mock.patch.object(ls, "CACHE_DIR", Path(self.td.name)),
                  mock.patch.object(ls.time, "sleep", lambda s: None)]
        for p in self.p:
            p.start()
        # main() logs each call to the working directory; keep that out of the source tree.
        self.cwd = os.getcwd()
        os.chdir(self.td.name)

    def tearDown(self) -> None:
        os.chdir(self.cwd)
        for p in self.p:
            p.stop()
        self.td.cleanup()

    def test_success_is_cached_and_reused(self) -> None:
        url = ls.OPENALEX_API + "/works?search=x"
        with mock.patch.object(ls.urllib.request, "urlopen", return_value=FakeResp(b'{"results": []}')) as uo:
            self.assertEqual(ls._http_get(url), '{"results": []}')
            self.assertEqual(ls._http_get(url), '{"results": []}')
        self.assertEqual(uo.call_count, 1)

    def test_budget_exhaustion_raises_unavailable_without_retry(self) -> None:
        err = http_error(429, '{"reason":"daily_budget"}', {"Retry-After": "79883"})
        with mock.patch.object(ls.urllib.request, "urlopen", side_effect=err) as uo:
            with self.assertRaises(ls.ApiUnavailable):
                ls._http_get(ls.OPENALEX_API + "/works?x")
        self.assertEqual(uo.call_count, 1)

    def test_transient_429_is_retried(self) -> None:
        seq = [http_error(429, "slow down"), FakeResp(b"ok")]
        with mock.patch.object(ls.urllib.request, "urlopen", side_effect=seq) as uo:
            self.assertEqual(ls._http_get(ls.OPENALEX_API + "/works?y"), "ok")
        self.assertEqual(uo.call_count, 2)

    def test_404_resolves_to_not_found_but_outage_propagates(self) -> None:
        with mock.patch.object(ls.urllib.request, "urlopen", side_effect=http_error(404)):
            self.assertIsNone(ls.resolve_work("W123"))
        with mock.patch.object(ls.urllib.request, "urlopen", side_effect=http_error(429, "daily_budget")):
            with self.assertRaises(ls.ApiUnavailable):
                ls.cmd_verify_id("2401.00001")

    def test_api_key_sent_as_header_only_to_openalex(self) -> None:
        with mock.patch.dict(ls.os.environ, {"OPENALEX_API_KEY": "k1"}):
            self.assertEqual(ls._headers(ls.OPENALEX_API + "/works")["Authorization"], "Bearer k1")
            self.assertNotIn("Authorization", ls._headers(ls.ARXIV_API + "?q"))
        with mock.patch.dict(ls.os.environ, {}, clear=True):
            self.assertNotIn("Authorization", ls._headers(ls.OPENALEX_API + "/works"))

    def test_arxiv_queue_is_bounded_and_falls_back(self) -> None:
        clock = [1000.0]
        with mock.patch.object(ls.time, "time", lambda: clock[0]):
            ls._arxiv_pace()          # slot now
            ls._arxiv_pace()          # +3.1 s
            ls._arxiv_pace()          # +6.2 s (within 8 s)
            with self.assertRaises(ls.ArxivBusy):
                ls._arxiv_pace()      # +9.3 s > 8 s
            ls._arxiv_pace(max_queue_s=60)  # verify path may wait longer
        with mock.patch.object(ls, "_http_get", side_effect=ls.ArxivBusy("busy")), \
             mock.patch.object(ls, "search_openalex", return_value=[{"title": "oa"}]) as oa:
            self.assertEqual(ls.search_arxiv("q"), [{"title": "oa"}])
        oa.assert_called_once()

    def test_client_error_is_bad_request_not_outage(self) -> None:
        err = http_error(400, '{"error":"Pagination error."}')
        with mock.patch.object(ls.urllib.request, "urlopen", side_effect=err), \
             mock.patch.object(sys, "argv", ["lit_search.py", "search-openalex", "q", "--max", "500"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ls.main(), 2)
        self.assertNotIn("LIT_SEARCH_OUTAGE", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["error"], "bad_request")

    def _log(self, d, calls):
        (Path(d) / ls.LOG_NAME).write_text("".join(json.dumps(c) + "\n" for c in calls))

    def test_protocol_snowball_needs_two_seed_and_hop_two(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self._log(d, [{"cmd": "search-arxiv", "query": "x"}, {"cmd": "citations", "identifier": "2401.00001", "direction": "both"}])
            r = ls.check_protocol("th111_snowball", d)
            self.assertFalse(r["ok"])
            self._log(d, [{"cmd": "citations", "identifier": i, "direction": dr} for i, dr in
                          [("2401.00001", "both"), ("arXiv:2401.00002", "both"), ("2401.00003", "forward"), ("2401.00004", "backward")]])
            self.assertTrue(ls.check_protocol("th111_snowball", d)["ok"])

    def test_protocol_cocitation_and_genealogy(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self._log(d, [{"cmd": "related", "identifier": "a"}, {"cmd": "related", "identifier": "b"},
                          {"cmd": "citations", "identifier": "a", "direction": "backward"}])
            r = ls.check_protocol("th112_cocitation", d)
            self.assertFalse(r["ok"])
            self.assertIn("backward", r["missing"][0])
            self._log(d, [{"cmd": "author-works", "author": "A Smith"}, {"cmd": "author-works", "author": "B Jones"},
                          {"cmd": "citations", "identifier": "a", "direction": "forward"}])
            self.assertTrue(ls.check_protocol("th113_genealogy", d)["ok"])

    def test_protocol_rag_refine_needs_contrast_query(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self._log(d, [{"cmd": "search-openalex", "query": f"q{i}"} for i in range(6)])
            self.assertFalse(ls.check_protocol("th114_rag_refine", d)["ok"])
            self._log(d, [{"cmd": "search-openalex", "query": f"q{i}"} for i in range(5)] +
                      [{"cmd": "search-arxiv", "query": "limitations of GRPO"}])
            self.assertTrue(ls.check_protocol("th114_rag_refine", d)["ok"])

    def test_protocol_audit_needs_every_submitted_paper_verified(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self._log(d, [{"cmd": "verify-id", "identifier": "arXiv:2401.00001"}])
            (Path(d) / "submission.json").write_text(json.dumps({"papers": [{"arxiv_id": "2401.00001"}, {"arxiv_id": "2401.00002"}]}))
            r = ls.check_protocol("th115_rerank_audit", d)
            self.assertFalse(r["ok"])
            self.assertIn("2401.00002", r["missing"][0])
            (Path(d) / "submission.json").write_text(json.dumps({"submissions": {"t": [{"arxiv_id": "2401.00001"}]}}))
            self.assertTrue(ls.check_protocol("th115_rerank_audit", d)["ok"])

    def test_cli_logs_calls_and_protocol_check_exit(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                Path(ls.PROTOCOL_NAME).write_text(json.dumps({"arm": "th112_cocitation"}))
                with mock.patch.object(ls, "related_works", return_value=[], create=True), \
                     mock.patch.object(ls, "_http_get", return_value={"results": [], "related_works": []}), \
                     mock.patch.object(sys, "argv", ["lit_search.py", "related", "W1"]), \
                     mock.patch("sys.stdout", new_callable=io.StringIO):
                    ls.main()
                logged = [json.loads(l) for l in Path(ls.LOG_NAME).read_text().splitlines()]
                self.assertEqual(logged[0]["cmd"], "related")
                self.assertEqual(logged[0]["identifier"], "W1")
                with mock.patch.object(sys, "argv", ["lit_search.py", "protocol-check"]), \
                     mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                    self.assertEqual(ls.main(), 1)
                self.assertFalse(json.loads(out.getvalue())["ok"])
            finally:
                os.chdir(cwd)

    def test_busy_is_not_an_outage(self) -> None:
        with mock.patch.object(ls, "cmd_verify_id", side_effect=ls.ArxivBusy("busy")), \
             mock.patch.object(sys, "argv", ["lit_search.py", "verify-id", "2401.00001"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ls.main(), 2)
        self.assertNotIn("LIT_SEARCH_OUTAGE", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["error"], "arxiv_busy")

    def test_cli_reports_api_unavailable(self) -> None:
        with mock.patch.object(ls, "search_openalex", side_effect=ls.ApiUnavailable("daily_budget")), \
             mock.patch.object(sys, "argv", ["lit_search.py", "search-openalex", "q"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ls.main(), 2)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["error"], "api_unavailable")
        self.assertEqual(payload["marker"], "LIT_SEARCH_OUTAGE")
        self.assertNotIn("LIT_SEARCH_OUTAGE", (ROOT / "lit_search.py").read_text())


if __name__ == "__main__":
    unittest.main()
