"""Retry policy of LedgerClient (#11218): only repeat-safe requests are retried, briefly and boundedly.

The first group uses a stubbed urlopen. The second group runs the real emcp-ledger-v2 server and proves the
server-side claims the retry relies on: a repeated start_run with the same run_id creates ONE run, a repeated
outcome append does not add rows, and a repeated complete is harmless. Each simulates "the server applied the
write but the response was lost" by performing the real request and then raising a connection error.
"""
import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emcp_ledger_client as elc
from emcp_ledger_client import LedgerClient


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Record the client's backoff instead of waiting (only the client's clock, not the global time module)."""
    slept = []

    class FakeTime:
        monotonic = staticmethod(time.monotonic)

        @staticmethod
        def sleep(seconds):
            slept.append(seconds)

    monkeypatch.setattr(elc, "time", FakeTime)
    return slept


def _stub(monkeypatch, script):
    """script: list of results per call; an Exception instance is raised, bytes is returned as the body."""
    calls = []

    def respond(req, timeout):
        calls.append((req.method, req.full_url))
        item = script[min(len(calls) - 1, len(script) - 1)]
        if isinstance(item, Exception):
            raise item
        return io.BytesIO(item)

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    return calls


def _refused():
    return urllib.error.URLError(ConnectionRefusedError(111, "refused"))


def _http(code):
    return urllib.error.HTTPError("http://fake", code, "err", {}, io.BytesIO(b"{}"))


def test_get_retries_connection_errors_then_succeeds(monkeypatch):
    calls = _stub(monkeypatch, [_refused(), _refused(), b'{"ok":true}'])
    assert LedgerClient("http://fake").health() == {"ok": True}
    assert len(calls) == 3


class _BrokenBody:
    def __init__(self, exc):
        self.exc = exc

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        raise self.exc


@pytest.mark.parametrize("exc", [ConnectionResetError(104, "reset"), http.client.RemoteDisconnected("closed"),
                                 http.client.IncompleteRead(b"x")])
def test_error_while_reading_the_body_is_classified_and_retried(monkeypatch, exc):
    calls = []

    def respond(req, timeout):
        calls.append(1)
        return _BrokenBody(exc) if len(calls) == 1 else io.BytesIO(b'{"ok":true,"run_id":"r1"}')

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    out = LedgerClient("http://fake").start_run(run_id="r1", benchmark_id="b", arm="a", model="m")
    assert out["run_id"] == "r1" and len(calls) == 2


def test_body_read_error_on_an_unkeyed_create_is_not_retried(monkeypatch):
    calls = []

    def respond(req, timeout):
        calls.append(1)
        return _BrokenBody(ConnectionResetError(104, "reset"))

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    with pytest.raises(RuntimeError):
        LedgerClient("http://fake").start_run(benchmark_id="b", arm="a", model="m")
    assert len(calls) == 1


def test_body_read_timeout_is_not_retried(monkeypatch):
    calls = []

    def respond(req, timeout):
        calls.append(1)
        return _BrokenBody(socket.timeout("timed out"))

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    with pytest.raises(RuntimeError):
        LedgerClient("http://fake").health()
    assert len(calls) == 1


def test_get_retries_5xx(monkeypatch):
    calls = _stub(monkeypatch, [_http(503), b'{"ok":true}'])
    assert LedgerClient("http://fake").health() == {"ok": True}
    assert len(calls) == 2


def test_backoff_is_short_and_bounded(monkeypatch, no_sleep):
    calls = _stub(monkeypatch, [_refused()])
    with pytest.raises(RuntimeError, match="failed"):
        LedgerClient("http://fake").health()
    assert len(calls) == 1 + len(elc.RETRY_DELAYS)
    assert sum(no_sleep) <= elc.RETRY_DEADLINE_S
    assert sum(no_sleep) <= 2.0


def test_fail_open_returns_none_after_retries(monkeypatch):
    calls = _stub(monkeypatch, [_refused()])
    assert LedgerClient("http://fake", fail_open=True).health() is None
    assert len(calls) == 1 + len(elc.RETRY_DELAYS)


def test_client_error_4xx_is_not_retried(monkeypatch):
    calls = _stub(monkeypatch, [_http(409)])
    with pytest.raises(RuntimeError, match="HTTP 409"):
        LedgerClient("http://fake").start_run(run_id="r1", benchmark_id="b", arm="a", model="m")
    assert len(calls) == 1


def test_timeout_is_not_retried(monkeypatch):
    calls = _stub(monkeypatch, [urllib.error.URLError(socket.timeout("timed out"))])
    with pytest.raises(RuntimeError):
        LedgerClient("http://fake").health()
    assert len(calls) == 1


def test_refusal_is_not_retried(monkeypatch):
    calls = _stub(monkeypatch, [b'{"ok":false,"applied":false,"code":"question_required","reason":"x"}'])
    with pytest.raises(elc.LedgerRefusal):
        LedgerClient("http://fake").start_run(run_id="r1", benchmark_id="b", arm="a", model="m")
    assert len(calls) == 1


def test_unkeyed_create_is_not_retried(monkeypatch):
    calls = _stub(monkeypatch, [_refused()])
    with pytest.raises(RuntimeError):
        LedgerClient("http://fake").start_run(benchmark_id="b", arm="a", model="m")
    assert len(calls) == 1


def test_keyed_create_is_retried(monkeypatch):
    calls = _stub(monkeypatch, [_refused(), b'{"ok":true,"run_id":"r1"}'])
    out = LedgerClient("http://fake").start_run(run_id="r1", benchmark_id="b", arm="a", model="m")
    assert out["run_id"] == "r1" and len(calls) == 2


@pytest.mark.parametrize("call", [
    lambda c: c.register_theory("", name="n"),
    lambda c: c.attach_log("TH-1", body="b"),
    lambda c: c.post_gate("g", "w", "b", "smoke", True, ["r"], "ev", "why"),
    lambda c: c.invalidate_runs("why", run_ids=["r"]),
    lambda c: c.register_benchmark("b", bench_type="t", official_scorer="s"),
])
def test_other_writes_are_never_retried(monkeypatch, call):
    calls = _stub(monkeypatch, [_refused()])
    with pytest.raises(Exception):
        call(LedgerClient("http://fake"))
    assert len(calls) == 1


# ---- real server: the retried requests really are safe to repeat -----------------------------------------------

REAL_URLOPEN = urllib.request.urlopen
BIN = os.environ.get("EMCP_LEDGER_V2_BIN") or str(Path.home() / ".local/share/theorycraft/bin/emcp-ledger-v2")
SCORERS = os.environ.get("EMCP_LEDGER_SCORERS") or str(Path.home() / ".local/share/theorycraft/scorers")
UI = os.environ.get("EMCP_LEDGER_UI") or str(Path.home() / ".local/share/theorycraft/ui")
needs_server = pytest.mark.skipif(
    not Path(BIN).exists(),
    reason="needs the emcp-ledger-v2 binary (EMCP_LEDGER_V2_BIN); not present on this host; "
           "parked until the binary is staged here (tracked in #11218)",
)


@pytest.fixture()
def live(tmp_path):
    port = socket.socket()
    port.bind(("127.0.0.1", 0))
    p = port.getsockname()[1]
    port.close()
    env = dict(os.environ,
               EMCP_LEDGER__SERVER__REST__BIND=f"127.0.0.1:{p}",
               EMCP_LEDGER__SERVER__MCP__SESSION_MODE="stateless",
               EMCP_LEDGER__APP__DB_FILE=str(tmp_path / "l.sqlite"),
               EMCP_LEDGER__APP__SCORERS_DIR=SCORERS, EMCP_LEDGER__APP__UI_DIR=UI,
               EMCP_LEDGER__APP__REQUIRE_RUN_QUESTION="false")
    proc = subprocess.Popen([BIN], env=env, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{p}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/v1/health", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    client = LedgerClient(base)
    client.register_benchmark("retry-bench", bench_type="spec_fidelity", official_scorer="overall_pass_rate")
    yield base, client
    proc.terminate()
    proc.wait(timeout=10)


def _lose_first_response(monkeypatch, path_part):
    """Perform the real request, then fail as if the response never arrived (once, for matching requests)."""
    state = {"lost": 0, "calls": 0}

    def flaky(req, timeout):
        state["calls"] += 1
        resp = REAL_URLOPEN(req, timeout=timeout)
        if path_part in req.full_url and state["lost"] == 0:
            state["lost"] = 1
            resp.read()
            raise urllib.error.URLError(ConnectionResetError(104, "reset"))
        return resp

    monkeypatch.setattr(urllib.request, "urlopen", flaky)
    return state


def _runs(base, arm):
    body = json.load(REAL_URLOPEN(base + "/api/v1/runs?limit=500"))
    return [r for r in body["runs"] if r["arm"] == arm]


@needs_server
def test_retried_keyed_start_run_creates_one_run(live, monkeypatch):
    base, client = live
    state = _lose_first_response(monkeypatch, "/api/v1/runs")
    out = client.start_run(run_id="retry-r1", benchmark_id="retry-bench", arm="CONTROL", model="m", wave="w")
    assert state["lost"] == 1 and out["run_id"] == "retry-r1"
    assert [r["run_id"] for r in _runs(base, "CONTROL")] == ["retry-r1"]


@needs_server
def test_retried_start_run_with_other_identity_is_a_conflict_not_success(live, monkeypatch):
    base, client = live
    client.start_run(run_id="retry-r2", benchmark_id="retry-bench", arm="CONTROL", model="m", wave="w")
    with pytest.raises(RuntimeError, match="409"):
        client.start_run(run_id="retry-r2", benchmark_id="retry-bench", arm="CONTROL", model="other", wave="w")


@needs_server
def test_retried_append_outcomes_does_not_duplicate(live, monkeypatch):
    base, client = live
    client.start_run(run_id="retry-r3", benchmark_id="retry-bench", arm="CONTROL", model="m", wave="w")
    outcomes = [{"item_id": "c1", "status": "passed", "numeric_value": 1.0},
                {"item_id": "c2", "status": "failed", "numeric_value": 0.0}]
    state = _lose_first_response(monkeypatch, "/outcomes")
    client.append_outcomes("retry-r3", outcomes)
    assert state["lost"] == 1
    # applied by the lost attempt, again by the retry; a third explicit append must still report two rows
    req = urllib.request.Request(base + "/api/v1/runs/retry-r3/outcomes", method="POST",
                                 data=json.dumps({"outcomes": outcomes}).encode(),
                                 headers={"Content-Type": "application/json"})
    assert json.load(REAL_URLOPEN(req, timeout=15))["total_outcomes"] == 2


@needs_server
def test_retried_complete_run_is_harmless(live, monkeypatch):
    base, client = live
    client.start_run(run_id="retry-r4", benchmark_id="retry-bench", arm="CONTROL", model="m", wave="w")
    client.append_outcomes("retry-r4", [{"item_id": "c1", "status": "passed", "numeric_value": 1.0}])
    state = _lose_first_response(monkeypatch, "/complete")
    client.complete_run("retry-r4", status="ok", tokens=10, agent_time_s=1.0)
    assert state["lost"] == 1
    run = json.load(REAL_URLOPEN(base + "/api/v1/runs/retry-r4"))
    assert run["status"] == "ok" and run["tokens"] == 10
