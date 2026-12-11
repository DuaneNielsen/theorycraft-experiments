import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emcp_ledger_client as m


def _pages(monkeypatch, pages):
    calls = []
    def fake(self, method, path, body=None, **kwargs):
        q = {k: v[0] for k, v in parse_qs(urlparse(path).query).items()}
        calls.append(q)
        return pages[int(q.get("offset", 0))]
    monkeypatch.setattr(m.LedgerClient, "_req", fake)
    return calls


def test_iter_runs_follows_next_with_all_fields(monkeypatch):
    calls = _pages(monkeypatch, {0: {"runs": [{"run_id": "a"}, {"run_id": "b"}], "next": 2},
                                 2: {"runs": [{"run_id": "c"}], "next": None}})
    runs = m.LedgerClient("http://x").list_runs(benchmark_id="bm", wave=None)
    assert [r["run_id"] for r in runs] == ["a", "b", "c"]
    assert [c["offset"] for c in calls] == ["0", "2"]
    assert all(c["fields"] == "all" and c["benchmark_id"] == "bm" and "wave" not in c for c in calls)


def test_iter_runs_reads_a_pre_paging_server_as_one_page(monkeypatch):
    _pages(monkeypatch, {0: {"runs": [{"run_id": "a"}]}})
    assert [r["run_id"] for r in m.LedgerClient("http://x").iter_runs()] == ["a"]


def test_run_field_fails_loudly_on_a_compact_row():
    compact = {"run_id": "r1", "status": "ok"}
    assert m.run_field({**compact, "tokens": None}, "tokens") is None
    with pytest.raises(KeyError, match="fields=all"):
        m.run_field(compact, "tokens")


ROOT = Path(__file__).resolve().parents[2]
COMPACT = {"run_id": "r1", "benchmark_id": "b", "theory_id": None, "model": "gemini-4-hydrogen-medium", "arm": "CONTROL",
           "status": "ok", "score": None, "wave": "wave8", "created_at": "t", "completed_at": "t", "submitted_by_name": "n"}


def _load(rel):
    import importlib.util
    spec = importlib.util.spec_from_file_location(Path(rel).stem, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("rel,call", [
    ("experiments/2026-12-07-wave19-xfamily-auditor/analysis_w19.py", lambda mod: mod.get_runs("b", "CONTROL")),
    ("experiments/2026-12-07-wave20-smt-uflra/analysis_w20.py", lambda mod: mod.load_runs()),
    ("experiments/2026-12-07-wave21-promql-v2/analysis_w21.py", lambda mod: mod.main()),
])
def test_analysis_scripts_refuse_compact_rows(monkeypatch, rel, call):
    # Theorycraft #11307: a compact listing has no tokens, evidence_path or benchmark_rev. The scripts must stop, not default.
    import io, json as _json
    mod = _load(rel)
    monkeypatch.setattr(m.LedgerClient, "list_runs", lambda self, **kw: [dict(COMPACT)])
    if hasattr(mod, "fetch_json"):
        monkeypatch.setattr(mod, "fetch_json", lambda path: {"outcomes": [{"status": "passed"}]})
    monkeypatch.setattr(mod.urllib.request, "urlopen",
                        lambda url: io.BytesIO(_json.dumps({"outcomes": [{"status": "passed"}]}).encode()))
    with pytest.raises(KeyError, match="fields=all"):
        call(mod)


def test_w19_is_pinned_to_its_original_cohort(monkeypatch):
    import io, json as _json
    mod = _load("experiments/2026-12-07-wave19-xfamily-auditor/analysis_w19.py")
    full = dict(COMPACT, tokens=1, evidence_path="/e", benchmark_rev="v1")
    rows = [dict(full, run_id="old", wave="wave8"), dict(full, run_id="later", wave="wave23-th123-interleaved")]
    monkeypatch.setattr(m.LedgerClient, "list_runs", lambda self, **kw: rows)
    monkeypatch.setattr(mod.urllib.request, "urlopen",
                        lambda url: io.BytesIO(_json.dumps({"outcomes": [{"status": "passed"}]}).encode()))
    assert [r["run_id"] for r in mod.get_runs("b", "CONTROL")] == ["old"]
    assert [round(mod.t_crit(df), 3) for df in (10, 13.5, 22)] == [1.812, 1.766, 1.717]
