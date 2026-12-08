import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emcp_ledger_client as m


def _capture(monkeypatch):
    sent = {}
    def fake(self, method, path, body=None, **kwargs):
        sent["body"] = body
        return {"ok": True}
    monkeypatch.setattr(m.LedgerClient, "_req", fake)
    return sent


def test_question_tag_explicit_and_env(monkeypatch):
    sent = _capture(monkeypatch)
    c = m.LedgerClient("http://x")
    monkeypatch.delenv("EMCP_QUESTION", raising=False)
    c.start_run(benchmark_id="b", arm="CONTROL", model="m", question="Q1")
    assert sent["body"]["tags"] == {"stage": "scored", "question": "Q1"}
    monkeypatch.setenv("EMCP_QUESTION", "Q3")
    c.start_run(benchmark_id="b", arm="CONTROL", model="m")
    assert sent["body"]["tags"]["question"] == "Q3"
    monkeypatch.delenv("EMCP_QUESTION")
    c.start_run(benchmark_id="b", arm="CONTROL", model="m")
    assert "question" not in sent["body"]["tags"]
