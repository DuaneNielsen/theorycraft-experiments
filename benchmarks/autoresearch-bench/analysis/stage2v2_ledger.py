"""Score the T24 cohort with Theorycraft. Only score previews and GETs touch the live service.

Usage: python3 analysis/stage2v2_ledger.py PATH/TO/projects/theorycraft > results/q4_stage2v2_ledger.json
The temporary SQLite database contains just the live T24 records and is removed on exit.
"""
import hashlib
import os
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError

BENCH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BENCH.parents[1] / "lib"))
from emcp_ledger_client import LedgerClient, run_field

BENCH_ID = "autoresearch-bench-s42"
MODEL = "claude-sonnet-5-5"
THEORIES = ("TH-112", "TH-114", "TH-115")
SCORE = f"/api/v1/benchmarks/{BENCH_ID}/score"
BODY = {"model": MODEL, "version": "v1", "scorer_id": "lit_discovery_eval"}


def score_snapshot(project):
    wave = json.loads((BENCH / "results/th11x_stage2v2_run.json").read_text())
    # The live ledger moved to ledger-host; devhost :4190 is retired (MGR, 2026-12-11).
    live = LedgerClient(os.environ.get("EMCP_LEDGER_URL", "https://theorycraft.gigamind.io"))
    # Every page with every field (Theorycraft #11307); the default listing omits paired_control_run_id and benchmark_rev.
    records = live.list_runs(wave="stage2-v2", benchmark_id=BENCH_ID)
    by_id = {r["ledger_run_id"]: key for key, r in wave["ledger"].items()}
    assert len(records) == 12 and {r["run_id"] for r in records} == set(by_id)
    for rec in records:
        rid = rec["run_id"]
        assert run_field(rec, "model") == MODEL and run_field(rec, "status") == "ok" and not run_field(rec, "paired_control_run_id")
        assert run_field(rec, "wave") == "stage2-v2" and run_field(rec, "benchmark_rev") == "v1"
        outcomes = live._req("GET", f"/api/v1/runs/{rid}/outcomes")["outcomes"]
        assert len(outcomes) == 20
        assert {o["item_id"]: o["numeric_value"] for o in outcomes} == wave["scores"][by_id[rid]]["per_task_score"]
        rec["outcomes"] = outcomes

    binary = project / "target/release/emcp-ledger"
    plugin = project / "scorers/lit_discovery_eval.mjs"
    result = {"benchmark": BENCH_ID, "request": BODY,
              "replay_binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
              "replay_scorer_sha256": hashlib.sha256(plugin.read_bytes()).hexdigest(),
              "live_all_waves": {}, "stage2_v2": {}, "live_rule_advice": {}}
    for theory in THEORIES:
        # The service accepts these fields but its ranking uses only benchmark, version, scorer and model.
        ids = [r["run_id"] for r in records if r["theory_id"] == theory]
        controls = [r["run_id"] for r in records if r["arm"] == "CONTROL"]
        request = dict(BODY, wave="stage2-v2", treatment_run_ids=ids, control_run_ids=controls)
        preview = live._req("POST", SCORE, request)
        assert preview["is_official_scorer"]
        result["live_all_waves"][theory] = next(r for r in preview["rankings"] if r["theory_id"] == theory)
        result["live_rule_advice"][theory] = live._req("GET", f"/api/v1/theories/{theory}/rule-advice")
    scores = {p["run_id"]: p["score"] for p in preview["points"] if p["run_id"] in by_id}

    # The ranking API lacks a cohort selector. Replay the twelve verified records in a fresh ledger.
    with tempfile.TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        assert port != 4190
        address = f"127.0.0.1:{port}"
        private = LedgerClient(f"http://{address}")
        args = [binary, "--listen", address, "--db", Path(tmp) / "wave.sqlite",
                "--scorers-dir", project / "scorers", "--ui-dir", project / "ui"]
        proc = subprocess.Popen(args, cwd=tmp, stdout=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("Private Theorycraft server stopped before scoring")
                try:
                    if private.health()["ok"]:
                        break
                except (RuntimeError, URLError):
                    time.sleep(0.05)
            else:
                raise RuntimeError("Private Theorycraft server did not start")
            assert not private._req("GET", "/api/v1/benchmarks")["benchmarks"]
            private.register_benchmark(BENCH_ID, bench_type="literature_discovery", official_scorer=BODY["scorer_id"])
            for theory in THEORIES:
                private.register_theory(theory, name=theory)
            for rec in records:
                private._req("POST", "/api/v1/runs", rec)
            scoped = private._req("POST", SCORE, BODY)
            assert scoped["is_official_scorer"] and scoped["control_n"] == 3
            assert {p["run_id"]: p["score"] for p in scoped["points"]} == scores
            for row in scoped["rankings"]:
                assert (row["n_control"], row["n_treatment"], row["method"]) == (3, 3, "welch_t")
                result["stage2_v2"][row["theory_id"]] = row
            assert set(result["stage2_v2"]) == set(THEORIES)
            result["run_scores"] = scores
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    return result


if __name__ == "__main__":
    print(json.dumps(score_snapshot(Path(sys.argv[1]).resolve()), indent=2, sort_keys=True))
