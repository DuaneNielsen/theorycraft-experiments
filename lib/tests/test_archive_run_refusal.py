"""archive_run --record must not report a framework-v2 ledger refusal (HTTP 200 {ok:false}) as recorded."""
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import archive_run  # noqa: E402


def _fake_client(result):
    mod = types.ModuleType("emcp_ledger_client")

    class LedgerClient:
        def __init__(self, *a, **k):
            pass

        def set_evidence_path(self, run_id, path):
            return result

    mod.LedgerClient = LedgerClient
    return mod


def _run(monkeypatch, tmp_path, result, copy=True):
    src = tmp_path / "work"
    src.mkdir(parents=True)
    (src / "x.txt").write_text("x")
    monkeypatch.setitem(sys.modules, "emcp_ledger_client", _fake_client(result))
    args = ["bench", "run-1", str(src), "--archive-root", str(tmp_path / "arch"), "--record"]
    return archive_run.main(args + (["--copy"] if copy else []))


@pytest.mark.parametrize("copy", [False, True])
def test_refusal_preserves_archive_and_exits_nonzero(monkeypatch, tmp_path, capsys, copy):
    refusal = {"ok": False, "applied": False, "code": "unknown_run", "reason": "no such run"}
    rc = _run(monkeypatch, tmp_path, refusal, copy)
    assert rc == 3
    output = capsys.readouterr()
    assert "ledger refused evidence_path for run-1: unknown_run: no such run" in output.err
    assert (Path(output.out.strip()) / "x.txt").read_text() == "x"


def test_ok_and_unreachable_exit_zero(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, {"ok": True, "run_id": "run-1"}) == 0
    assert _run(monkeypatch, tmp_path / "b", None) == 0
    assert "warning: could not record" in capsys.readouterr().err
