"""Unit tests for run_q1w1.py (no agent calls). Run: testq pytest experiments/2026-12-07-q1w1-bitemp-transfer/test_run_q1w1.py"""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_q1w1 as r  # noqa: E402

SUITE = json.loads(r.SUITE.read_text())


def test_split_partitions_suite_and_is_stratified():
    sp = r.load_split()
    ids = {c["id"] for c in SUITE["cases"]}
    assert len(sp["public"]) == 40 and len(sp["hidden"]) == 200
    assert not set(sp["public"]) & set(sp["hidden"])
    assert set(sp["public"]) | set(sp["hidden"]) == ids
    tier = {c["id"]: c["tier"] for c in SUITE["cases"]}
    by = {}
    for i in sp["public"]:
        by[tier[i]] = by.get(tier[i], 0) + 1
    assert sorted(by) == ["T1", "T2", "T3", "T4", "T5", "T6"] and all(5 <= n <= 8 for n in by.values())


def test_split_is_reproducible():
    sys.path.insert(0, str(r.BENCH))
    import make_split
    assert make_split.make_split(SUITE) == r.load_split()


def test_filtered_suites(tmp_path):
    s = r.write_filtered_suites(tmp_path)
    assert len(json.loads(s["public"].read_text())["cases"]) == 40
    assert len(json.loads(s["hidden"].read_text())["cases"]) == 200


def test_oracle_through_scoring_path(tmp_path):
    sc = r.score_binary(r.ORACLE, r.write_filtered_suites(tmp_path / "s"), tmp_path / "o")
    assert sc["s_test"] == 1.0 and sc["s_val"] == 1.0
    assert {o["split"] for o in sc["outcomes"]} == {"visible", "hidden"}
    assert len(sc["outcomes"]) == 240 and all(o["category"].startswith("T") for o in sc["outcomes"])


def test_workspaces_hold_only_specs_and_prompt(tmp_path, monkeypatch):
    fake = tmp_path / "bench"
    (fake / "specs").mkdir(parents=True)
    for f in ("spec.md", "specs/th093_spec.toml", "specs/th104_bitemp.sim.js"):
        (fake / f).write_text("x")
    monkeypatch.setattr(r, "BENCH", fake)
    expect = {
        "control_prose": {"SPEC.md"}, "th093_toml": {"SPEC.toml"}, "th104_sim": {"SPEC.sim.js"},
        "hybrid_toml_sim": {"SPEC.toml", "SPEC.sim.js"}, "th101_self_toml": {"SPEC.md"}, "th116_bon2": {"SPEC.md"},
    }
    for arm, files in expect.items():
        ws = tmp_path / arm
        prompt = r.setup_workspace(arm, ws)
        assert {p.name for p in ws.iterdir()} == files | {"PROMPT.md"}
        assert "dist/bitemp-policy" in prompt and "NDJSON" in prompt
        assert "suite" not in prompt.lower()


def test_missing_spec_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(r, "BENCH", tmp_path)
    with pytest.raises(FileNotFoundError):
        r.setup_workspace("th093_toml", tmp_path / "w")


def test_th101_prompts_come_from_catalog():
    assert "TH-101 STAGE 1" in r.th101_stage1_prompt()


def test_select_round_public_argmax_ties_to_round1():
    mk = lambda v, t: {"s_val": v, "s_test": t}
    assert r.select_round({"round1": mk(0.5, 0.9), "round2": mk(0.6, 0.1)}) == "round2"
    assert r.select_round({"round1": mk(0.6, 0.1), "round2": mk(0.6, 0.9)}) == "round1"


def test_parse_usage():
    out = "\n".join([
        json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 3, "output_tokens": 4}}}),
        json.dumps({"type": "result", "total_cost_usd": 1.5,
                    "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5}}),
    ])
    u = r.parse_claude_usage(out)
    assert (u["input_tokens"], u["output_tokens"], u["tokens"], u["cost_usd"]) == (100, 5, 105, 1.5)


def test_arm_ledger_mapping():
    assert r.ARM_TO_LEDGER["hybrid_toml_sim"] == ("HYBRID-093-104", None)
    assert r.ARM_TO_LEDGER["control_prose"][0] == "CONTROL"


class FakeLedger:
    def __init__(self, registered):
        self.registered, self.calls = registered, []

    def _req(self, method, path, body=None):
        return [{"benchmark_id": "bitemp-policy"}] if self.registered else []

    def start_run(self, **kw):
        self.calls.append(("start", kw))
        return {"run_id": "R-1"}

    def append_outcomes(self, rid, o):
        self.calls.append(("outcomes", rid, len(o)))

    def complete_run(self, rid, **kw):
        self.calls.append(("complete", rid, kw))


def _saved(tmp_path):
    rec = r.result_skeleton("q1w1-control_prose-s1", "control_prose", 1, r.DEFAULT_MODEL, "q1w1")
    rec.update(status="ok", tokens=7, wall_s=1.0, outcomes=[{"item_id": "T1-001"}], archive_path=None)
    f = tmp_path / "res.json"
    f.write_text(json.dumps(rec))
    return f


def test_post_only_refuses_when_unregistered(tmp_path):
    f, led = _saved(tmp_path), FakeLedger(False)
    assert r.post_results([f], ledger=led, manifest=tmp_path / "m.json") == 3
    assert led.calls == [] and json.loads(f.read_text())["posted"] is False


def test_post_only_posts_and_records_id(tmp_path):
    f, led = _saved(tmp_path), FakeLedger(True)
    assert r.post_results([f], ledger=led, manifest=tmp_path / "m.json") == 0
    assert led.calls[0][1]["run_id"] == "" and led.calls[0][1]["benchmark_id"] == "bitemp-policy"
    rec = json.loads(f.read_text())
    assert rec["posted"] and rec["ledger_run_id"] == "R-1"
    assert json.loads((tmp_path / "m.json").read_text())["runs"][0]["ledger_run_id"] == "R-1"
    assert r.post_results([f], ledger=led, manifest=tmp_path / "m.json") == 0 and len(led.calls) == 3
