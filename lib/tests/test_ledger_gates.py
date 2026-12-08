import io
import json
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emcp_ledger_client import LedgerClient


@pytest.fixture
def ledger(monkeypatch):
    requests = []

    def respond(req, timeout):
        requests.append((req.method, req.full_url, json.loads(req.data)))
        return io.BytesIO(b'{"ok":false,"reason":"refused"}')

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    return LedgerClient("http://fake"), requests


@pytest.mark.parametrize("options", [{}, {"stage": "screener"}, {"stage": "pilot"}, {"stage": "smoke"}])
def test_start_run_stage(ledger, options):
    client, requests = ledger
    client.start_run(benchmark_id="b", arm="t", model="m", **options)
    assert requests[0][2]["tags"] == {"stage": options.get("stage", "scored")}


@pytest.mark.parametrize("scope", [{}, {"theory_id": "TH-1", "instrument": "i1"}])
def test_gate_payload_and_refusal(ledger, scope):
    client, requests = ledger
    gate = dict(gate_id="g", wave="w", benchmark_id="b", kind="canary", passed=False,
                run_ids=["r"], evidence_path="archive/r", reason="canary failed", **scope)
    assert client.post_gate(**gate) == {"ok": False, "reason": "refused"}
    assert requests == [("POST", "http://fake/api/v1/gates", gate)]
