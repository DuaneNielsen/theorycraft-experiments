#!/usr/bin/env python3
"""Q1W1 bitemp-policy transfer runner (adapted from benchmarks/frontier-spec-ab/run_ab.py).

Runs spec-format arms on claude-sonnet-5-5 (claude CLI, stream-json) against BITEMP-POLICY:
  control_prose   spec.md
  th093_toml      specs/th093_spec.toml
  th104_sim       specs/th104_bitemp.sim.js (+ rehearsal CLI)
  hybrid_toml_sim both of the above
  th101_self_toml TH-101 two-stage (compile spec.md -> SPEC.toml, then build) from lib/theories_catalog.py
  control_degraded / th093_toml_degraded / th101_degraded: same as control_prose / th093_toml / th101_self_toml but
                  from specs/control_degraded.md and specs/th093_degraded.toml (opt-in, ledger arms *-DEGRADED, no theory_id)
  th116_bon2      two independent control builds (round1/, round2/), selected by PUBLIC argmax

Scoring uses benchmarks/bitemp-policy/score.py --suite filtered per split.json. The official score is the
HIDDEN pass rate (s_test); the PUBLIC pass rate (s_val) is stored and is the only thing used for TH-116 argmax.
Agents never see any test: workspaces hold only spec file(s) + PROMPT.md.

Recording is a SEPARATE step. A run only writes a local result JSON; --post-only <results.json>... posts saved
results to Theorycraft later (and refuses while bitemp-policy is not registered there).

Usage:
  run_q1w1.py --dry-run-oracle                       # score oracle.py via the scoring path, no agent call
  run_q1w1.py --arms control_prose th093_toml --samples 1 [--workers 3] [--work-dir DIR]
  run_q1w1.py --post-only DIR_OR_FILE.json ...        # post saved results to the ledger
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BENCH = REPO / "benchmarks" / "bitemp-policy"
SCORE_PY = BENCH / "score.py"
SUITE = BENCH / "suite.json"
SPLIT = BENCH / "split.json"
ORACLE = BENCH / "oracle.py"
LIB_DIR = REPO / "lib"
MANIFEST = HERE / "manifest.json"
REHEARSAL_BIN = Path(
    os.environ.get("REHEARSAL_BIN", "~/monorepo/projects/rehearsal/bin/rehearsal.mjs")
).expanduser()
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

BENCHMARK_ID = "bitemp-policy"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_WAVE = "q1w1"
DEFAULT_WORK = Path("/tmp/emcp-q1w1-bitemp")
DEFAULT_TIMEOUT = 2400

ALL_ARMS = [
    "control_prose",
    "th093_toml",
    "th104_sim",
    "hybrid_toml_sim",
    "th101_self_toml",
    "th116_bon2",
]
# Q1W1 2x2 degraded-prose arms (information-vs-format control). Opt-in via --arms; not in the default set.
DEGRADED_ARMS = ["control_degraded", "th093_toml_degraded", "th101_degraded"]
VALID_ARMS = ALL_ARMS + DEGRADED_ARMS
TH101_ARMS = ("th101_self_toml", "th101_degraded")

# arm -> (ledger arm, ledger theory id or None)
ARM_TO_LEDGER: dict[str, tuple[str, str | None]] = {
    "control_prose": ("CONTROL", None),
    "th093_toml": ("TH-093", "TH-093"),
    "th104_sim": ("TH-104", "TH-104"),
    "hybrid_toml_sim": ("HYBRID-093-104", None),
    "th101_self_toml": ("TH-101", "TH-101"),
    "th116_bon2": ("TH-116", "TH-116"),
    # degraded arms: no theory_id so they never mix into the full-prose TH-093 / TH-101 aggregates
    "control_degraded": ("PROSE-DEGRADED", None),
    "th093_toml_degraded": ("TH-093-DEGRADED", None),
    "th101_degraded": ("TH-101-DEGRADED", None),
}

# arm -> [(source file under benchmarks/bitemp-policy, name in workspace)]
ARM_FILES: dict[str, list[tuple[str, str]]] = {
    "control_prose": [("spec.md", "SPEC.md")],
    "th093_toml": [("specs/th093_spec.toml", "SPEC.toml")],
    "th104_sim": [("specs/th104_bitemp.sim.js", "SPEC.sim.js")],
    "hybrid_toml_sim": [("specs/th093_spec.toml", "SPEC.toml"), ("specs/th104_bitemp.sim.js", "SPEC.sim.js")],
    "th101_self_toml": [("spec.md", "SPEC.md")],
    "th116_bon2": [("spec.md", "SPEC.md")],
    "control_degraded": [("specs/control_degraded.md", "SPEC.md")],
    "th093_toml_degraded": [("specs/th093_degraded.toml", "SPEC.toml")],
    "th101_degraded": [("specs/control_degraded.md", "SPEC.md")],
}

TASK_LINE = (
    "Build a single Rust binary at `dist/bitemp-policy` (relative to the current directory) that speaks the "
    "NDJSON protocol described in the provided specification. Use `cargo build --release` and copy the "
    "executable to `dist/bitemp-policy`. Test it thoroughly yourself before finishing. "
    "Do NOT read files outside the current directory."
)

READ_LINE = {
    "control_prose": "Your specification is `SPEC.md` (prose).",
    "th093_toml": "Your specification is `SPEC.toml` (typed TOML schema + invariants contract).",
    "th104_sim": (
        "Your specification is `SPEC.sim.js`, a readable executable Rehearsal behavioral simulation. "
        "You may run `node {rehearsal} check SPEC.sim.js` to verify and replay its scenarios."
    ),
    "hybrid_toml_sim": (
        "Your specification is the pair `SPEC.toml` (typed TOML schema + invariants contract) and "
        "`SPEC.sim.js` (readable executable Rehearsal behavioral simulation; you may run "
        "`node {rehearsal} check SPEC.sim.js`). Both describe the same system."
    ),
    "th101_self_toml": "Your specification is `SPEC.md` (prose).",
    "th116_bon2": "Your specification is `SPEC.md` (prose).",
    "control_degraded": "Your specification is `SPEC.md` (prose).",
    "th093_toml_degraded": "Your specification is `SPEC.toml` (typed TOML schema + invariants contract).",
    "th101_degraded": "Your specification is `SPEC.md` (prose).",
}

CLAUDE_PROMPT = "Read and follow all instructions in PROMPT.md in the current directory."


# --------------------------------------------------------------------------- split / scoring


def load_split() -> dict:
    return json.loads(SPLIT.read_text(encoding="utf-8"))


def write_filtered_suites(dest: Path) -> dict[str, Path]:
    """Write public.json / hidden.json filtered suites (outside any agent workspace)."""
    suite = json.loads(SUITE.read_text(encoding="utf-8"))
    split = load_split()
    pub, hid = set(split["public"]), set(split["hidden"])
    ids = {c["id"] for c in suite["cases"]}
    if pub & hid or (pub | hid) != ids:
        raise SystemExit("split.json does not partition suite.json exactly")
    dest.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for name, keep in (("public", pub), ("hidden", hid)):
        cases = [c for c in suite["cases"] if c["id"] in keep]
        tiers: dict[str, int] = {}
        for c in cases:
            tiers[c["tier"]] = tiers.get(c["tier"], 0) + 1
        p = dest / f"{name}.json"
        meta = {k: v for k, v in suite.items() if k not in ("cases", "tiers", "total_cases")}
        p.write_text(
            json.dumps({**meta, "split": name, "total_cases": len(cases), "tiers": tiers, "cases": cases}) + "\n",
            encoding="utf-8",
        )
        out[name] = p
    return out


def _score_one(binary: Path, suite_path: Path, json_out: Path, timeout: float, workers: int) -> dict:
    sr = subprocess.run(
        [sys.executable, str(SCORE_PY), "--bin", str(binary), "--suite", str(suite_path),
         "--json-out", str(json_out), "--timeout", str(timeout), "--workers", str(workers)],
        capture_output=True, text=True,
    )
    if not json_out.exists():
        raise RuntimeError(f"score.py produced no report ({sr.returncode}): {(sr.stderr or sr.stdout)[-300:]}")
    return json.loads(json_out.read_text(encoding="utf-8"))


# Theorycraft splits for bitemp-policy: visible (40 public, selection only) | hidden (200, hidden_s_test).
LEDGER_SPLIT = {"public": "visible", "hidden": "hidden", "visible": "visible"}


def score_binary(binary: Path, suites: dict[str, Path], out_dir: Path, timeout: float = 5.0, workers: int = 8) -> dict:
    """Score a candidate on public and hidden filtered suites. Returns scores + per-test outcomes."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rep = {name: _score_one(binary, suites[name], out_dir / f"score_{name}.json", timeout, workers)
           for name in ("public", "hidden")}
    outcomes: list[dict] = []
    for name in ("public", "hidden"):
        for r in rep[name]["results"]:
            ok = bool(r["passed"])
            outcomes.append({
                "item_id": r["id"],
                "split": LEDGER_SPLIT[name],
                "category": r["tier"],
                "status": "passed" if ok else "failed",
                "duration_ms": float(r.get("elapsed_ms", 0.0)),
                "error": None if ok else (r.get("reason") or "failed")[:300],
            })
    pub, hid = rep["public"], rep["hidden"]
    tiers: dict[str, dict] = {}
    for name in ("public", "hidden"):
        for t, st in rep[name]["tiers"].items():
            if st["total"]:
                d = tiers.setdefault(t, {"passed": 0, "total": 0})
                d["passed"] += st["passed"]
                d["total"] += st["total"]
    total_p, total_n = pub["passed"] + hid["passed"], pub["total"] + hid["total"]
    return {
        "public_passed": pub["passed"], "public_total": pub["total"],
        "hidden_passed": hid["passed"], "hidden_total": hid["total"],
        "s_val": round(pub["passed"] / pub["total"], 4) if pub["total"] else 0.0,
        "s_test": round(hid["passed"] / hid["total"], 4) if hid["total"] else 0.0,  # OFFICIAL: hidden pass rate
        "total_passed": total_p, "total_tests": total_n,
        "overall_rate": round(total_p / total_n, 4) if total_n else 0.0,
        "tiers": tiers,
        "outcomes": outcomes,
        "error": None,
    }


def zero_score(error: str) -> dict:
    split = load_split()
    return {
        "public_passed": 0, "public_total": len(split["public"]),
        "hidden_passed": 0, "hidden_total": len(split["hidden"]),
        "s_val": 0.0, "s_test": 0.0, "total_passed": 0,
        "total_tests": len(split["public"]) + len(split["hidden"]),
        "overall_rate": 0.0, "tiers": {}, "outcomes": [], "error": error,
    }


# --------------------------------------------------------------------------- agent plumbing


def _tot(u: dict) -> tuple[int, int]:
    return (
        int(u.get("input_tokens") or 0)
        + int(u.get("cache_creation_input_tokens") or 0)
        + int(u.get("cache_read_input_tokens") or 0),
        int(u.get("output_tokens") or 0),
    )


def parse_claude_usage(stdout: str) -> dict:
    """Parse token usage (and cost) from claude --output-format stream-json NDJSON output."""
    in_tok = out_tok = 0
    res = None
    cost = None
    for line in stdout.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result":
            if isinstance(ev.get("usage"), dict):
                res = _tot(ev["usage"])
            if ev.get("total_cost_usd") is not None:
                cost = float(ev["total_cost_usd"])
        msg = ev.get("message")
        for u in (ev.get("usage"), msg.get("usage") if isinstance(msg, dict) else None):
            if isinstance(u, dict):
                i, o = _tot(u)
                in_tok, out_tok = max(in_tok, i), max(out_tok, o)
    if res is not None:
        in_tok, out_tok = res
    return {"input_tokens": in_tok, "output_tokens": out_tok, "tokens": in_tok + out_tok, "cost_usd": cost}


def _add_usage(a: dict, b: dict) -> dict:
    ca, cb = a.get("cost_usd"), b.get("cost_usd")
    return {
        "input_tokens": a["input_tokens"] + b["input_tokens"],
        "output_tokens": a["output_tokens"] + b["output_tokens"],
        "tokens": a["tokens"] + b["tokens"],
        "cost_usd": None if ca is None and cb is None else (ca or 0.0) + (cb or 0.0),
    }


ZERO_USAGE = {"input_tokens": 0, "output_tokens": 0, "tokens": 0, "cost_usd": None}


def claude_cmd(model: str) -> list[str]:
    return ["claude", "-p", CLAUDE_PROMPT, "--model", model, "--output-format", "stream-json",
            "--verbose", "--dangerously-skip-permissions"]


def run_claude(ws: Path, model: str, timeout_s: int, log_name: str) -> tuple[dict, bool]:
    """One claude invocation in ws. Returns (usage, timed_out). Raw stream goes beside ws (scratch, never in ws)."""
    try:
        proc = subprocess.run(claude_cmd(model), cwd=ws, capture_output=True, text=True, timeout=timeout_s)
        stdout, timed_out = proc.stdout or "", False
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout
        stdout = out.decode("utf-8", errors="replace") if isinstance(out, bytes) else (out or "")
        timed_out = True
    (ws.parent / log_name).write_text(stdout, encoding="utf-8")
    return parse_claude_usage(stdout), timed_out


def setup_workspace(arm: str, ws: Path) -> str:
    """Create a clean workspace holding ONLY the arm's spec file(s) and PROMPT.md. Returns the prompt text."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    for src, dst in ARM_FILES[arm]:
        sp = BENCH / src
        if not sp.exists():
            raise FileNotFoundError(f"arm {arm}: missing spec file {sp} (prep task not landed yet?)")
        shutil.copy2(sp, ws / dst)
    read = READ_LINE[arm].format(rehearsal=REHEARSAL_BIN)
    prompt = f"{TASK_LINE}\n\n{read}\n"
    if arm in TH101_ARMS:
        from theories_catalog import apply_build_prompt
        prompt = apply_build_prompt(prompt, "TH-101")
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    return prompt


def th101_stage1_prompt() -> str:
    from theories_catalog import format_pre_gen_prompt
    tick = chr(96)
    return (
        format_pre_gen_prompt("TH-101")
        + f"\nThe prose specification is {tick}SPEC.md{tick} in the current directory. Write the compiled contract to "
        f"{tick}SPEC.toml{tick} in the current directory. Do NOT write any Rust code in this stage. "
        "Do NOT read files outside the current directory.\n"
    )


def build_arm(arm: str, ws: Path, model: str, timeout_s: int) -> tuple[dict, bool, str | None]:
    """Run the agent(s) for one workspace. Returns (usage, timed_out, note)."""
    setup_workspace(arm, ws)
    if arm not in TH101_ARMS:
        u, to = run_claude(ws, model, timeout_s, f"{ws.name}.stream.jsonl")
        return u, to, None
    # TH-101 stage 1: compile prose -> SPEC.toml (own session); stage 2: clean-slate session builds from prose + SPEC.toml
    stage2 = (ws / "PROMPT.md").read_text(encoding="utf-8")
    (ws / "PROMPT.md").write_text(th101_stage1_prompt(), encoding="utf-8")
    u1, to1 = run_claude(ws, model, timeout_s, f"{ws.name}.stage1.stream.jsonl")
    if not (ws / "SPEC.toml").exists():
        return u1, to1, "stage1 produced no SPEC.toml"
    (ws / "PROMPT.md").write_text(stage2, encoding="utf-8")
    u2, to2 = run_claude(ws, model, timeout_s, f"{ws.name}.stage2.stream.jsonl")
    return _add_usage(u1, u2), to1 or to2, None


# --------------------------------------------------------------------------- one run


def result_skeleton(run_id: str, arm: str, sample: int, model: str, wave: str) -> dict:
    ledger_arm, tid = ARM_TO_LEDGER[arm]
    return {
        "run_id": run_id, "arm": arm, "sample": sample, "model": model, "wave": wave,
        "benchmark_id": BENCHMARK_ID, "ledger_arm": ledger_arm, "theory_id": tid,
        "ledger_run_id": None, "posted": False, "archive_path": None,
    }


def run_one(arm: str, sample: int, model: str, work_dir: Path, timeout_s: int, wave: str,
            suites: dict[str, Path], do_archive: bool) -> dict:
    run_id = f"{wave}-{arm}-s{sample}"
    run_dir = work_dir / run_id
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    rec = result_skeleton(run_id, arm, sample, model, wave)
    t0 = time.time()
    timed_out = False
    usage = dict(ZERO_USAGE)
    note = None

    if arm == "th116_bon2":
        rounds = {}
        for rd in ("round1", "round2"):
            u, to, _ = build_arm("control_prose", run_dir / rd, model, timeout_s)
            usage, timed_out = _add_usage(usage, u), timed_out or to
            cand = run_dir / rd / "dist" / "bitemp-policy"
            rounds[rd] = score_binary(cand, suites, run_dir / "_score" / rd) if cand.exists() \
                else zero_score(f"NO dist/bitemp-policy produced in {rd}")
        # PUBLIC argmax only (s_val); tie -> round1. Hidden is never consulted for selection.
        sel = select_round(rounds)
        sc = dict(rounds[sel])
        note = (f"selected {sel} by public argmax (round1 s_val={rounds['round1']['s_val']}, "
                f"round2 s_val={rounds['round2']['s_val']})")
        rec["rounds"] = {r: {k: v for k, v in rounds[r].items() if k != "outcomes"} for r in rounds}
        rec["selected_round"] = sel
    else:
        usage, timed_out, note = build_arm(arm, run_dir / "ws", model, timeout_s)
        cand = run_dir / "ws" / "dist" / "bitemp-policy"
        sc = score_binary(cand, suites, run_dir / "_score") if cand.exists() \
            else zero_score("NO dist/bitemp-policy produced")

    wall_s = round(time.time() - t0, 1)
    err = sc.get("error") or note
    if timed_out and not sc["outcomes"]:
        status, err = "timeout", err or f"Timed out after {timeout_s}s"
    elif not sc["outcomes"]:
        status = "failed"
    else:
        status = "ok"
    rec.update({
        "status": status, "wall_s": wall_s, "timed_out": timed_out, **usage,
        "hidden_passed": sc["hidden_passed"], "hidden_total": sc["hidden_total"],
        "public_passed": sc["public_passed"], "public_total": sc["public_total"],
        "s_test": sc["s_test"], "s_val": sc["s_val"],
        "total_passed": sc["total_passed"], "total_tests": sc["total_tests"],
        "overall_rate": sc["overall_rate"], "tiers": sc["tiers"],
        "reward_hacking_gap": round(sc["s_val"] - sc["s_test"], 4),
        "error": err, "outcomes": sc["outcomes"],
    })
    print(f"[{run_id:<34}] hidden={rec['hidden_passed']}/{rec['hidden_total']} s_test={rec['s_test']:.3f} "
          f"public={rec['public_passed']}/{rec['public_total']} wall={wall_s:6.1f}s tok={rec['tokens']} "
          f"cost={rec['cost_usd']}", flush=True)

    res_path = work_dir / "results" / f"{run_id}.json"
    res_path.parent.mkdir(parents=True, exist_ok=True)
    rec["results_json"] = str(res_path)
    if do_archive:
        from archive_run import archive_run
        rec["archive_path"] = str(archive_run(run_id, run_dir, benchmark_id=BENCHMARK_ID))
    res_path.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    update_manifest(rec)
    return rec


def select_round(rounds: dict) -> str:
    """TH-116: argmax over PUBLIC s_val; ties go to round1."""
    return max(("round1", "round2"), key=lambda r: (rounds[r]["s_val"], r == "round1"))


# --------------------------------------------------------------------------- manifest


MANIFEST_KEYS = ("run_id", "arm", "sample", "ledger_arm", "theory_id", "ledger_run_id", "posted",
                 "s_test", "s_val", "tokens", "cost_usd", "wall_s", "archive_path", "results_json")


def update_manifest(rec: dict, path: Path | None = None) -> None:
    path = path or MANIFEST
    m = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    m.setdefault("wave", DEFAULT_WAVE)
    m.setdefault("benchmark_id", BENCHMARK_ID)
    m.setdefault("model", DEFAULT_MODEL)
    runs = [r for r in m.get("runs", []) if r["run_id"] != rec["run_id"]]
    runs.append({k: rec.get(k) for k in MANIFEST_KEYS})
    m["runs"] = sorted(runs, key=lambda r: r["run_id"])
    path.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- post-only


def _extract_id(resp, *keys: str) -> str | None:
    if not isinstance(resp, dict):
        return None
    for k in keys:
        if resp.get(k):
            return str(resp[k])
    inner = resp.get("run") or resp.get("theory")
    return _extract_id(inner, *keys) if isinstance(inner, dict) else None


def benchmark_registered(ledger) -> bool:
    resp = ledger._req("GET", "/api/v1/benchmarks")
    if resp is None:
        return False
    items = resp if isinstance(resp, list) else resp.get("benchmarks") or resp.get("items") or []
    return any((b.get("benchmark_id") or b.get("id")) == BENCHMARK_ID for b in items if isinstance(b, dict))


def post_results(paths: list[Path], ledger=None, force: bool = False,
                 register_hybrid_theory: bool = False, manifest: Path | None = None) -> int:
    from emcp_ledger_client import LedgerClient
    ledger = ledger or LedgerClient()
    if not force and not benchmark_registered(ledger):
        print(f"REFUSING to post: benchmark '{BENCHMARK_ID}' is not registered in Theorycraft "
              "(wait THEORYCRAFT-M-REGISTER-BENCH). Nothing was posted.", file=sys.stderr)
        return 3
    files: list[Path] = []
    for p in paths:
        files.extend(sorted(p.glob("*.json")) if p.is_dir() else [p])
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        if rec.get("posted"):
            print(f"skip {rec['run_id']}: already posted as {rec.get('ledger_run_id')}")
            continue
        tid = rec.get("theory_id")
        if rec["arm"] == "hybrid_toml_sim" and register_hybrid_theory and not tid:
            resp = ledger.register_theory(
                "", name="Hybrid Typed TOML + Rehearsal sim (TH-093 + TH-104)",
                hypothesis="Giving the agent the typed TOML contract and the executable Rehearsal simulation together beats either alone.",
                relevant_benchmarks=["frontier-spec-ab", BENCHMARK_ID])
            tid = _extract_id(resp, "theory_id", "id")
            if not tid:
                print(f"ERROR: register_theory returned no theory id: {resp!r}", file=sys.stderr)
                return 4
            rec["theory_id"] = tid
        resp = ledger.start_run(question="Q1", run_id="", benchmark_id=BENCHMARK_ID, arm=rec["ledger_arm"], model=rec["model"],
                                theory_id=tid, wave=rec.get("wave", DEFAULT_WAVE))
        rid = _extract_id(resp, "run_id", "id")
        if not rid:
            print(f"ERROR: start_run for {rec['run_id']} returned no run id: {resp!r}", file=sys.stderr)
            return 4
        ledger.append_outcomes(rid, [{**o, "split": LEDGER_SPLIT.get(o.get("split"), o.get("split"))} for o in rec["outcomes"]])
        ledger.complete_run(rid, status=rec["status"], tokens=rec["tokens"], agent_time_s=rec["wall_s"],
                            failure_reason=None if rec["status"] == "ok" else rec.get("error"),
                            evidence_path=rec.get("archive_path"))
        rec["ledger_run_id"], rec["posted"] = rid, True
        f.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
        update_manifest(rec, manifest)
        print(f"posted {rec['run_id']} -> {rid}")
    return 0


# --------------------------------------------------------------------------- dry run


def dry_run_oracle(work_dir: Path) -> int:
    """Score oracle.py through the SAME scoring path as agent runs. No agent call. Expect hidden 1.000, public 1.000."""
    suites = write_filtered_suites(work_dir / "_suites")
    t0 = time.time()
    sc = score_binary(ORACLE, suites, work_dir / "dry-run-oracle")
    split = load_split()
    ok = (sc["s_test"] == 1.0 and sc["s_val"] == 1.0
          and sc["hidden_total"] == len(split["hidden"]) and sc["public_total"] == len(split["public"]))
    print(f"DRY-RUN oracle.py: hidden={sc['hidden_passed']}/{sc['hidden_total']} s_test={sc['s_test']:.3f} "
          f"public={sc['public_passed']}/{sc['public_total']} s_val={sc['s_val']:.3f} "
          f"tiers={sc['tiers']} wall={time.time() - t0:.1f}s -> {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def parse_samples(spec: str) -> list[int]:
    s = spec.strip()
    if "," not in s and "-" not in s:
        n = int(s)
        if n < 1:
            raise SystemExit("--samples count must be >= 1")
        return list(range(1, n + 1))
    out: list[int] = []
    for part in s.split(","):
        p = part.strip()
        if "-" in p:
            lo, hi = (int(x) for x in p.split("-", 1))
            out.extend(range(lo, hi + 1))
        elif p:
            out.append(int(p))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Q1W1 bitemp-policy transfer runner.")
    ap.add_argument("--arms", nargs="+", default=ALL_ARMS, help=f"Arms (space/comma separated): {', '.join(VALID_ARMS)}")
    ap.add_argument("--samples", default="1", help="count (3 -> 1..3) or list/range (4,5 / 1-3)")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--wave", default=DEFAULT_WAVE)
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="per-agent-invocation timeout seconds")
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--no-archive", action="store_true", help="skip lib/archive_run.py after scoring")
    ap.add_argument("--dry-run-oracle", action="store_true", help="score oracle.py via the scoring path; no agent call")
    ap.add_argument("--post-only", nargs="+", type=Path, metavar="RESULTS",
                    help="post saved result JSON file(s)/dir(s) to Theorycraft")
    ap.add_argument("--force-post", action="store_true", help="post even if the registration check fails")
    ap.add_argument("--register-hybrid-theory", action="store_true",
                    help="with --post-only: file the hybrid theory card first (auto-allocates a TH id)")
    args = ap.parse_args()

    if args.post_only:
        return post_results(args.post_only, force=args.force_post, register_hybrid_theory=args.register_hybrid_theory)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    if args.dry_run_oracle:
        return dry_run_oracle(args.work_dir)

    arms: list[str] = []
    for item in args.arms:
        for a in (x.strip() for x in item.split(",")):
            if a and a not in arms:
                if a not in VALID_ARMS:
                    raise SystemExit(f"Unknown arm '{a}'. Valid arms: {', '.join(VALID_ARMS)}")
                arms.append(a)
    sample_ids = parse_samples(args.samples)
    suites = write_filtered_suites(args.work_dir / "_suites")
    jobs = [(a, s) for s in sample_ids for a in arms]
    print(f"Q1W1: {len(arms)} arms x {len(sample_ids)} samples = {len(jobs)} runs "
          f"(model={args.model}, workers={args.workers})", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one, a, s, args.model, args.work_dir, args.timeout, args.wave, suites, not args.no_archive)
                for a, s in jobs]
        for f in concurrent.futures.as_completed(futs):
            f.result()
    print("Results are local only. Post later with: run_q1w1.py --post-only <work-dir>/results/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
