import io
import json
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emcp_ledger_client import LedgerClient, LedgerRefusal


def _mock_urlopen(monkeypatch, payload: bytes):
    requests = []

    def respond(req, timeout):
        requests.append((req.method, req.full_url, json.loads(req.data)))
        return io.BytesIO(payload)

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    return requests


@pytest.mark.parametrize("options", [{}, {"stage": "screener"}, {"stage": "pilot"}, {"stage": "smoke"}])
def test_start_run_stage(monkeypatch, options):
    requests = _mock_urlopen(monkeypatch, b'{"ok":true,"run_id":"r1"}')
    client = LedgerClient("http://fake")
    client.start_run(benchmark_id="b", arm="t", model="m", **options)
    assert requests[0][2]["tags"] == {"stage": options.get("stage", "scored")}


def test_start_run_question_tag(monkeypatch):
    requests = _mock_urlopen(monkeypatch, b'{"ok":true,"run_id":"r1"}')
    client = LedgerClient("http://fake")
    client.start_run(benchmark_id="b", arm="t", model="m", question="Q3")
    assert requests[0][2]["tags"] == {"stage": "scored", "question": "Q3"}


@pytest.mark.parametrize("scope", [{}, {"theory_id": "TH-1", "instrument": "i1"}])
def test_gate_payload_and_refusal(monkeypatch, scope):
    requests = _mock_urlopen(monkeypatch, b'{"ok":false,"code":"gate_refused","reason":"refused"}')
    gate = dict(gate_id="g", wave="w", benchmark_id="b", kind="canary", passed=False,
                run_ids=["r"], evidence_path="archive/r", reason="canary failed", **scope)
    with pytest.raises(LedgerRefusal) as exc_info:
        LedgerClient("http://fake").post_gate(**gate)
    assert exc_info.value.code == "gate_refused"
    assert exc_info.value.reason == "refused"
    assert requests == [("POST", "http://fake/api/v1/gates", gate)]

    # fail_open=True returns the refusal body instead of raising
    res = LedgerClient("http://fake", fail_open=True).post_gate(**gate)
    assert res == {"ok": False, "code": "gate_refused", "reason": "refused"}
