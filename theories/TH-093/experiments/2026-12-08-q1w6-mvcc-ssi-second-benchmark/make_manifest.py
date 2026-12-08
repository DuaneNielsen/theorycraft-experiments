#!/usr/bin/env python3
"""Write manifest.json: the frozen Q1W6 protocol (hashes, floor/ceiling, informativeness checks, screener outcome).

Run once after prep, and again after the screener to record its result (--screener RESULTS.json [--screener ...]).
Everything derivable is recomputed from the files (nothing is typed by hand), so tests can check the manifest against them.
Usage: python3 make_manifest.py [--screener results.json ...] [--control-round N] [--note TEXT]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mvcc_oracle_server as oserver  # noqa: E402
import run_mvcc as rm  # noqa: E402
import score_split  # noqa: E402

BENCH = score_split.BENCH


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--screener", action="append", type=Path, default=[], help="results JSON of a screener round (repeatable, in round order)")
    ap.add_argument("--control-round", type=int, default=None, help="CONTROL prose round chosen for the scored arms (set after the screener)")
    ap.add_argument("--note", action="append", default=[])
    a = ap.parse_args()
    old = json.loads((HERE / "manifest.json").read_text()) if (HERE / "manifest.json").is_file() else {}
    split = json.loads((HERE / "split.json").read_text())
    oracle = score_split.score(BENCH / "oracle.py")
    naive = score_split.score(BENCH / "naive_si_stub.py")
    specs = rm.verify_frozen_specs(HERE / "_none_")  # freshness only
    m = {
        "wave": "q1w6",
        "benchmark": "mvcc-ssi",
        "prereg": "experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/PREREG.md",
        "models": {"claude-sonnet-5-5": "claude runner (lib/sandbox.py, own netns, egress allowlist)",
                   "gemini-4-neon-medium": "agy runner (lib/sandbox.py, own netns, egress allowlist)"},
        "oracle": "agy gemini-4-hydrogen-medium via mvcc_oracle_server.py on benchmarks/mvcc-ssi/oracle.py (completeness_pass_v2 only)",
        "arms": {"control_prose": "CONTROL", "th093_complete": "TH-093", "completeness_pass_v2": "COMPLETENESS-PASS-V2 (TH-122 v2)"},
        "n_per_arm_per_cell": 4,
        "delta_min": 0.05,
        "metric": "s_test (hidden pass fraction)",
        "timeout_s": rm.DEFAULT_TIMEOUT,
        "timeout_note": "900 s for every arm and both runners, fixed before the first scored run (PREREG: 900 s unless prep shows the 420-900 s window is needed). The screener used the same value.",
        "frozen": {
            "specs_sha256": specs,
            "atoms_sha256": sha(HERE / "atoms.json"),
            "split_sha256": sha(HERE / "split.json"),
            "suite_sha256": split["suite_sha256"],
            "prompts_sha256": {arm: hashlib.sha256(rm.prompt_for(arm).encode()).hexdigest() for arm in rm.ARMS},
            "oracle_prompt_sha256": hashlib.sha256(oserver.PROMPT.encode()).hexdigest(),
            "reference_oracle_py_sha256": sha(BENCH / "oracle.py"),
            "control_round": a.control_round if a.control_round is not None else (old.get("frozen") or {}).get("control_round"),
        },
        "split": {"public": len(split["public"]), "hidden": len(split["hidden"]), "counts": split["counts"], "seed": split["seed"]},
        "floor_ceiling": {"floor": naive["s_test"], "ceiling": oracle["s_test"], "basis": "hidden s_test of naive_si_stub.py and oracle.py (auto bounds)"},
        "informativeness_checks": {
            "oracle_public": oracle["s_val"], "oracle_hidden": oracle["s_test"],
            "naive_si_public": naive["s_val"], "naive_si_hidden": naive["s_test"],
            "naive_si_public_ssi_passed": {c: naive["categories"][c]["public"] for c in ("hermitage_ssi", "randomized_ssi_dsg")},
            "naive_si_fails_public_ssi": naive["categories"]["hermitage_ssi"]["public"][0] == 0 and naive["categories"]["randomized_ssi_dsg"]["public"][0] == 0,
            "screener_public_not_saturated_while_hidden_below_one": (old.get("informativeness_checks") or {}).get("screener_public_not_saturated_while_hidden_below_one"),
        },
        "screener": old.get("screener", {"status": "not run"}),
        "infrastructure_reruns": old.get("infrastructure_reruns", []),
        "notes": a.note or old.get("notes", []),
        "runs": old.get("runs", []),
    }
    if a.screener:
        rounds = []
        for i, p in enumerate(a.screener, 1):
            rows = json.loads(p.read_text())
            rounds.append({"round": i, "runs": [{k: r.get(k) for k in ("ledger_run_id", "model", "s_test", "s_val", "hidden_passed", "hidden_total", "tokens", "wall_s",
                                                                       "timed_out", "leak", "error")} for r in rows]})
        last = rounds[-1]["runs"]
        # a score at or below the floor (naive-SI 0.4308) is not a GO: the cell cannot discriminate (PREREG smoke rules)
        floor = m["floor_ceiling"]["floor"]
        at_floor = any(r["s_test"] is not None and r["s_test"] <= floor for r in last)
        go = len(last) == 2 and all(r["s_test"] is not None and r["s_test"] <= 0.80 for r in last) and not at_floor
        m["screener"] = {"gate": "GO only if both Sonnet CONTROL screener runs score <= 0.80 hidden", "rounds": rounds,
                         "decision": "GO" if go else ("RESCREEN" if len(rounds) == 1 else ("NO-GO: floor" if at_floor else "NO-GO")),
                         "scores_hidden_last_round": [r["s_test"] for r in last]}
        m["frozen"]["control_round"] = len(rounds) if go else None
        if last and all(r["s_val"] is not None for r in last):
            m["informativeness_checks"]["screener_public_not_saturated_while_hidden_below_one"] = not all(r["s_val"] == 1.0 and r["s_test"] < 1.0 for r in last)
    (HERE / "manifest.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: m[k] for k in ("floor_ceiling", "screener")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
