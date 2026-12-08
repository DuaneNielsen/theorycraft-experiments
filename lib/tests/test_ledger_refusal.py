import io, json, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emcp_ledger_client as m


class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def _serve(monkeypatch, body):
    monkeypatch.setattr(m.urllib.request, "urlopen", lambda req, timeout=None: _Resp(json.dumps(body).encode()))


def test_refusal_raises(monkeypatch):
    _serve(monkeypatch, {"ok": False, "applied": False, "code": "unknown_question", "reason": "no such question", "details": {"q": "Q9"}})
    with pytest.raises(m.LedgerRefusal) as e:
        m.LedgerClient("http://x").start_run(benchmark_id="b", arm="A", model="m", question="Q9")
    assert e.value.code == "unknown_question" and e.value.details == {"q": "Q9"}


def test_refusal_fail_open_returns_body_and_warns(monkeypatch, capsys):
    _serve(monkeypatch, {"ok": False, "code": "owner_required", "reason": "x"})
    out = m.LedgerClient("http://x", fail_open=True).set_evidence_path("r", "/p")
    assert out["ok"] is False
    assert "owner_required" in capsys.readouterr().err


def test_success_passes_through(monkeypatch):
    _serve(monkeypatch, {"ok": True, "run_id": "r"})
    assert m.LedgerClient("http://x").set_evidence_path("r", "/p")["run_id"] == "r"
