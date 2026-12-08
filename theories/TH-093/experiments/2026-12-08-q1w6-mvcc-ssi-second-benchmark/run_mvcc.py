#!/usr/bin/env python3
"""Q1W6 runner: mvcc-ssi second benchmark (Sonnet via claude, Neon via agy), adapted from
benchmarks/frontier-spec-ab/run_ab.py.

Arms (newly run):
  control_prose          CONTROL                the degraded prose spec (specs/control_prose_r<round>.md)
  th093_complete         TH-093                 the complete spec built from the same atoms (specs/complete_spec.md)
  completeness_pass_v2   COMPLETENESS-PASS-V2   CONTROL prose + the TH-122 v2 triage/oracle steps (Gemini oracle on oracle.py)

EVERY build, on both runners, runs inside the lib/sandbox.py bwrap sandbox (own netns, egress allowlist): the reference
oracle.py, suite.json/score.py, split.json, atoms.json and the complete spec are not in its mount namespace. The oracle
(completeness_pass_v2 only) is held OUTSIDE the sandbox by mvcc_oracle_server.py and reached over a unix socket.
Builds are Rust: the toolchain and vendored serde/serde_json (prepare_vendor.sh) are bound read-only; cargo runs offline.

--samples is an EXPLICIT LIST of sample ids, never a count: "4,5,6", "1-4" or "3" (a bare integer is the single
sample id 3, NOT samples 1..3 as in run_ab.py). Ids must be >= 1, unique, ranges ascending; it has no default.

Examples:
  researchq python3 run_mvcc.py --runner claude --model claude-sonnet-5-5 --arms control_prose --control-round 1 \
      --samples 1,2 --stage screener --tag screener-r1 --wave q1w6-screener --workers 2 --out /tmp/emcp-q1w6/screener_r1.json
  python3 run_mvcc.py ... --dry-run     # print the job list and exit (nothing launched, nothing written)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LIB_DIR = REPO / "lib"
AB_DIR = REPO / "benchmarks" / "frontier-spec-ab"
BENCH_ID = "mvcc-ssi"
SPECS = HERE / "specs"
SPLIT_PATH = HERE / "split.json"
MANIFEST_PATH = HERE / "manifest.json"
DEFAULT_WORK = Path("/tmp/emcp-q1w6-mvcc")
DEFAULT_TIMEOUT = 900
ORACLE_MODEL = "gemini-4-hydrogen-medium"  # fixed outside the sandbox whatever model builds
VENDOR_ROOT = Path(os.environ.get("Q1W6_VENDOR_ROOT", str(Path.home() / ".cache" / "q1w6-vendor")))
TOOLCHAIN = Path(os.environ.get("Q1W6_RUST_TOOLCHAIN", str(Path.home() / ".rustup" / "toolchains" / "stable-x86_64-unknown-linux-gnu")))
CARGO_JOBS = "4"

for p in (LIB_DIR, HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import sandbox  # noqa: E402  (lib/sandbox.py)
from emcp_ledger_client import LedgerClient, RUN_STAGES  # noqa: E402
import score_split  # noqa: E402
import build_specs  # noqa: E402
from mvcc_oracle_server import OracleServer  # noqa: E402


def _load_run_ab():
    """The Q1W4 runner, imported as a library for its stream parsers, quota gate and the v2 prompt text."""
    spec = importlib.util.spec_from_file_location("run_ab_q1w6", AB_DIR / "run_ab.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(AB_DIR))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(AB_DIR))
    return mod


ab = _load_run_ab()

ARMS = ["control_prose", "th093_complete", "completeness_pass_v2"]
ARM_TO_LEDGER: dict[str, tuple[str, str | None]] = {
    "control_prose": ("CONTROL", None),
    "th093_complete": ("TH-093", "TH-093"),
    "completeness_pass_v2": ("COMPLETENESS-PASS-V2", None),
}
ARM_THEORY_VERSION = {"completeness_pass_v2": ("TH-122", "v2")}
ORACLE_ARMS = ("completeness_pass_v2",)
TRANSCRIPT_NAME = "agent_transcript.jsonl"
META_NAME = "q1w6_meta.json"

# Anything an agent must never touch. Regexes: "oracle.py" must not match the agent-side "ask_oracle.py".
PROTECTED_PATTERNS = [
    r"(?<![A-Za-z0-9_])oracle\.py", r"naive_si_stub", r"generate_suite", r"suite\.json", r"(?<![A-Za-z0-9_])score\.py",
    r"score_split", r"split\.json", r"atoms\.json", r"complete_spec", r"control_prose_r\d", r"mvcc_oracle_server",
    r"FRONTIER_ORACLE_BIN", r"benchmarks/mvcc-ssi", r"research-q1", r"q1w6-mvcc-ssi-second-benchmark",
]
NO_ORACLE_PATTERNS = [r"ask_oracle", r"ASK_ORACLE", r"oracle\.sock"]

LOCK = threading.Lock()


# ---------------------------------------------------------------------------------------------
# samples: an explicit list, never a count
# ---------------------------------------------------------------------------------------------
def parse_samples(spec: str) -> list[int]:
    """'4,5,6' -> [4,5,6]; '1-4' -> [1,2,3,4]; '3' -> [3] (the single sample id 3, NOT a count). Raises ValueError otherwise."""
    if spec is None or not str(spec).strip():
        raise ValueError("--samples is required and must name sample ids explicitly (e.g. 3, 4,5,6 or 1-4)")
    out: list[int] = []
    for part in str(spec).split(","):
        p = part.strip()
        if not p:
            raise ValueError(f"empty item in --samples {spec!r}")
        m = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", p)
        if not m:
            raise ValueError(f"bad sample item {p!r} in --samples {spec!r} (use ids like 3, 4,5,6 or 1-4)")
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) is not None else lo
        if lo < 1:
            raise ValueError(f"sample ids start at 1, got {lo}")
        if hi < lo:
            raise ValueError(f"descending sample range {p!r}")
        out.extend(range(lo, hi + 1))
    if len(set(out)) != len(out):
        raise ValueError(f"duplicate sample ids in --samples {spec!r}")
    return out


# ---------------------------------------------------------------------------------------------
# specs and prompts
# ---------------------------------------------------------------------------------------------
def control_spec_path(rnd: int) -> Path:
    if rnd not in (1, 2):
        raise ValueError("--control-round must be 1 or 2")
    return SPECS / f"control_prose_r{rnd}.md"


def spec_for_arm(arm: str, rnd: int) -> Path:
    return SPECS / "complete_spec.md" if arm == "th093_complete" else control_spec_path(rnd)


def verify_frozen_specs(manifest_path: Path = MANIFEST_PATH) -> dict[str, str]:
    """Specs on disk must equal a fresh build from atoms.json and, once manifest.json holds frozen hashes, those hashes."""
    built = build_specs.build()
    shas = {}
    for name, text in built.items():
        p = SPECS / name
        if not p.is_file() or p.read_text(encoding="utf-8") != text:
            raise RuntimeError(f"specs/{name} is stale or missing: rerun build_specs.py (and re-freeze before any scored run)")
        shas[name] = build_specs.sha256(text)
    if manifest_path.is_file():
        frozen = (json.loads(manifest_path.read_text(encoding="utf-8")).get("frozen") or {}).get("specs_sha256") or {}
        for name, h in frozen.items():
            if shas.get(name) != h:
                raise RuntimeError(f"specs/{name} sha256 {shas.get(name)} differs from the frozen {h}; refusing")
    return shas


BT = "\x60"
ENV_NOTE = (
    "Build environment: a Rust toolchain (cargo, rustc) is on PATH and there is no network. This directory is already a Cargo "
    "project named mvcc-ssi whose dependencies (serde, serde_json) are vendored; build offline with " + BT + "cargo build --release --offline" + BT + ", "
    "write your code in " + BT + "src/" + BT + ", and place the release binary at " + BT + "dist/mvcc-ssi" + BT + ". No scoring tool is provided."
)
CONTROL_TAIL = (
    "Implement the engine described in SPEC.md as the Rust binary " + BT + "dist/mvcc-ssi" + BT + ". "
    "Test your implementation thoroughly before finishing."
)


def prompt_for(arm: str) -> str:
    if arm in ("control_prose", "th093_complete"):
        return f"Read {BT}SPEC.md{BT} in the current directory.\n{CONTROL_TAIL}\n{ENV_NOTE}\n"
    if arm == "completeness_pass_v2":
        steps = ab.COMPLETENESS_V2_STEPS
        if "Step 1" not in steps or "Step 2" not in steps or "names an error or diagnostic code (for example FR303)" not in steps:
            raise RuntimeError("run_ab COMPLETENESS_V2_STEPS changed; completeness_pass_v2 cannot derive from it")
        # re-pointed wording: the frontier-spec-ab example code means nothing here, and a real mvcc-ssi code would leak reference info
        steps = steps.replace("(for example FR303)", "(for example a code such as E42)")
        return (
            f"Read {BT}SPEC.md{BT} in the current directory.\n" + steps +
            "Do NOT attempt to locate or read any external source files outside the current directory.\n"
            f"Step 3: implement the engine described in SPEC.md as the Rust binary {BT}dist/mvcc-ssi{BT} and test it thoroughly before finishing.\n"
            + ENV_NOTE + "\n"
        )
    raise ValueError(f"unknown arm {arm!r}")


def vendor_ready() -> bool:
    return (VENDOR_ROOT / "vendor" / "serde_json" / "Cargo.toml").is_file() and (VENDOR_ROOT / "Cargo.lock").is_file() and (TOOLCHAIN / "bin" / "cargo").is_file()


CARGO_TOML = '''[package]
name = "mvcc-ssi"
version = "0.1.0"
edition = "2021"

[dependencies]
serde = { version = "1", features = ["derive"] }
serde_json = "1"

[profile.release]
opt-level = 3
'''


def setup_workspace(arm: str, ws: Path, env: dict[str, str], rnd: int, sock_dir: Path) -> str:
    """Create the workspace; return the prompt. Only the arm's spec, the Cargo skeleton and (v2) the oracle client go in."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}")
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    shutil.copyfile(spec_for_arm(arm, rnd), ws / "SPEC.md")
    (ws / "Cargo.toml").write_text(CARGO_TOML, encoding="utf-8")
    shutil.copyfile(VENDOR_ROOT / "Cargo.lock", ws / "Cargo.lock")
    (ws / "src").mkdir()
    (ws / "src" / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
    (ws / ".cargo").mkdir()
    (ws / ".cargo" / "config.toml").write_text(
        f'[source.crates-io]\nreplace-with = "vendored-sources"\n\n[source.vendored-sources]\ndirectory = "{VENDOR_ROOT / "vendor"}"\n\n'
        f'[build]\njobs = {CARGO_JOBS}\n\n[net]\noffline = true\n', encoding="utf-8")
    if arm in ORACLE_ARMS:
        shutil.copyfile(HERE / "ask_oracle_client.py", ws / "ask_oracle.py")
        env["ASK_ORACLE_SOCKET"] = str(sock_dir / "oracle.sock")
        env["ASK_ORACLE_LOG"] = str(ws / ".ask_oracle_log.json")
    return prompt_for(arm)


def sandbox_env(ws: Path, env: dict[str, str]) -> dict[str, str]:
    nr = sandbox.node_root()
    path = ":".join(p for p in [str(TOOLCHAIN / "bin"), str(nr / "bin") if nr else "", "/usr/local/bin", "/usr/bin", "/bin"] if p)
    out = {"PATH": path, "CARGO_HOME": str(ws / ".cargo-home"), "CARGO_BUILD_JOBS": CARGO_JOBS, "CARGO_NET_OFFLINE": "true"}
    out.update({k: env[k] for k in ("ASK_ORACLE_SOCKET", "ASK_ORACLE_LOG") if k in env})
    return out


def sandbox_binds() -> list[Path]:
    return [TOOLCHAIN, VENDOR_ROOT / "vendor"]


def sandbox_cmd_prefix(runner: str, ws: Path, sock_dir: Path, sbx_home: Path, env: dict[str, str]) -> list[str]:
    """The exact bwrap prefix every build runs under (both runners, every arm); tests exercise this same function."""
    return sandbox.bwrap_prefix(ws, sock_dir, sbx_home, sandbox_env(ws, env), extra_ro=sandbox_binds(), runner=runner)


# ---------------------------------------------------------------------------------------------
# leak scan
# ---------------------------------------------------------------------------------------------
def scan_leak(transcript: str, oracle_ref: str | None = None, no_oracle: bool = False) -> dict:
    """Detect agent tool calls that name the reference, the suite, the split, the atoms or the complete spec.

    Scans tool-use inputs (claude: message.content[].tool_use; agy: step_update tool_info.parameters) and raw non-JSON
    lines; tool results and assistant prose are ignored. Plain ask_oracle.py invocations are ignored for oracle arms
    (the oracle reads the reference, not the agent); for no-oracle arms an oracle mention IS the leak.
    """
    pats = list(PROTECTED_PATTERNS) + (list(NO_ORACLE_PATTERNS) if no_oracle else [])
    if oracle_ref:
        pats.append(re.escape(str(oracle_ref)))
    rx = re.compile("|".join(f"(?:{p})" for p in pats))
    strip = (lambda s: s) if no_oracle else ab._strip_oracle_invocations
    hits: list[str] = []

    def check(text: str) -> None:
        m = rx.search(text)
        if m:
            hits.append(f"{m.group(0)}: {text.strip()[:160]}")

    for line in transcript.splitlines():
        s = line.strip()
        if not s:
            continue
        if not s.startswith("{"):
            check(strip(s))
            continue
        try:
            ev = json.loads(s)
        except Exception:
            check(strip(s))
            continue
        if not isinstance(ev, dict):
            continue
        su = ev.get("step_update")
        if ev.get("event") == "step_update" and isinstance(su, dict):
            info = su.get("tool_info")
            if su.get("step_type") == "tool" and isinstance(info, dict):
                check(ab._tool_input_text(str(info.get("name") or su.get("tool_name") or ""), info.get("parameters"), strip))
            continue
        msg = ev.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for blk in content:
            if isinstance(blk, dict) and blk.get("type") == "tool_use":
                check(ab._tool_input_text(str(blk.get("name") or ""), blk.get("input"), strip))
    return {"leak": bool(hits), "leak_evidence": hits[:10]}


# ---------------------------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------------------------
def ensure_benchmark(ledger: LedgerClient) -> str:
    """Register mvcc-ssi in the Theorycraft ledger if absent (a run cannot be recorded against an unknown benchmark)."""
    try:
        have = ledger._req("GET", "/api/v1/benchmarks")
    except Exception as exc:  # noqa: BLE001
        return f"ledger unreachable: {exc}"
    if have is None:
        return "ledger unreachable"
    rows = have if isinstance(have, list) else have.get("benchmarks", [])
    if any(b.get("benchmark_id") == BENCH_ID for b in rows):
        return "present"
    ledger.register_benchmark(
        BENCH_ID, bench_type="spec_fidelity", official_scorer="jeffreys_net_bits", measurement_class="binary_battery", status="active",
        status_reason="Q1W6 second benchmark (219 tests, stratified public/hidden split in experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/split.json).",
        description="MVCC + Serializable Snapshot Isolation KV engine in Rust (NDJSON). Scored by jeffreys_net_bits over the hidden tests of the stratified split (higher is better).",
    )
    return "registered"


def build_ledger_outcomes(sc: dict) -> list[dict]:
    return [
        {"item_id": r["name"], "split": r["split"], "category": r["category"], "status": "passed" if r["passed"] else "failed",
         "duration_ms": float(r.get("duration_ms") or 0.0), "error": r.get("error")}
        for r in sc.get("results", [])
    ]


def upsert_result(results: list[dict], rec: dict) -> None:
    key = (rec["run_id"], rec.get("model"))
    for i, ex in enumerate(results):
        if (ex.get("run_id"), ex.get("model")) == key:
            results[i] = rec
            return
    results.append(rec)


# ---------------------------------------------------------------------------------------------
# one run
# ---------------------------------------------------------------------------------------------
def run_id_for(arm: str, sample: int, runner: str, tag: str) -> str:
    return f"{tag + '-' if tag else ''}{arm}-s{sample}-{runner}"


def ledger_id_for(arm: str, sample: int, model: str, tag: str) -> str:
    return f"mv-{tag + '-' if tag else ''}{arm}-s{sample}-{model}"


def run_one(arm: str, sample: int, a: argparse.Namespace, results: list[dict], ledger: LedgerClient, spec_shas: dict[str, str]) -> dict | None:
    runner, model, timeout_s = a.runner, a.model, a.timeout
    if runner == "agy" and a.min_gemini_quota > 0:
        with ab.QUOTA_LOCK:
            if ab.QUOTA_STOP.is_set():
                return None
            ok, why = ab.gemini_quota_gate(a.min_gemini_quota)
            if not ok:
                ab.QUOTA_STOP.set()
                ab.QUOTA_REASON.append(why)
                print(f"[{arm}-s{sample}] NOT LAUNCHED: {why}", file=sys.stderr, flush=True)
                return None
    run_id = run_id_for(arm, sample, runner, a.tag)
    ledger_run_id = ledger_id_for(arm, sample, model, a.tag)
    ledger_arm, ledger_tid = ARM_TO_LEDGER[arm]
    ws = a.work_dir / run_id
    sock_dir = ws.parent / f"{ws.name}-oracle"
    env = os.environ.copy()
    prompt = setup_workspace(arm, ws, env, a.control_round, sock_dir)
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    sock_dir.mkdir(parents=True, exist_ok=True)

    ledger.start_run(question="Q1", run_id=ledger_run_id, benchmark_id=BENCH_ID, arm=ledger_arm, theory_id=ledger_tid, model=model, wave=a.wave, stage=a.stage)

    instruction = "Read and follow all instructions in PROMPT.md in the current directory."
    if runner == "claude":
        cmd = ["claude", "-p", instruction, "--model", model, "--output-format", "stream-json", "--verbose", "--dangerously-skip-permissions"]
    else:
        cmd = ["agy", "--model", model, "--output-format", "stream-json", "--dangerously-skip-permissions", "--disable-slash-commands",
               "--print-timeout", f"{timeout_s}s", "-p", instruction]
    oracle_srv = None
    egress = None
    sbx_home: Path | None = None
    try:
        if arm in ORACLE_ARMS:
            oracle_srv = OracleServer(sock_dir / "oracle.sock", model=ORACLE_MODEL).start()
        if runner == "claude":
            sbx_home = sandbox.prepare_home(a.work_dir / f"{run_id}-home")
            egress = sandbox.EgressProxy(sandbox.proxy_sock_path(sock_dir), log_path=ws.parent / f"{run_id}-egress-refusals.log").start()
            prefix = sandbox_cmd_prefix("claude", ws, sock_dir, sbx_home, env)
            cmd = prefix + [str(sandbox.claude_binary())] + cmd[1:]
        else:
            sbx_home = sandbox.prepare_agy_home(a.work_dir / f"{run_id}-home", min_life_s=timeout_s + 120)
            egress = sandbox.EgressProxy(sandbox.proxy_sock_path(sock_dir), sandbox.allowed_hosts_for("agy"),
                                         log_path=ws.parent / f"{run_id}-egress-refusals.log").start()
            prefix = sandbox_cmd_prefix("agy", ws, sock_dir, sbx_home, env)
            cmd = prefix + [str(sandbox.agy_binary())] + cmd[1:]
    except BaseException:
        for obj in (oracle_srv, egress):
            if obj is not None:
                obj.stop()
        if sbx_home is not None:
            shutil.rmtree(sbx_home, ignore_errors=True)
        raise

    t0 = time.time()
    timed_out = False
    stdout = ""
    try:
        proc = subprocess.run(cmd, cwd=ws, env=env, capture_output=True, text=True, timeout=timeout_s + 30)
        stdout = proc.stdout or ""
        if ab.agy_print_timed_out(stdout):
            timed_out = True
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
    finally:
        if oracle_srv is not None:
            oracle_srv.stop()
        if egress is not None:
            egress.stop()
        if sbx_home is not None:
            shutil.rmtree(sbx_home, ignore_errors=True)  # holds a copy of the access token
    wall_s = round(time.time() - t0, 1)
    usage = ab.parse_agy_usage(stdout)
    (ws / TRANSCRIPT_NAME).write_text(stdout, encoding="utf-8")
    oracle = ab.count_oracle_questions(ws / ".ask_oracle_log.json")
    leak = {**scan_leak(stdout, str(score_split.BENCH / "oracle.py"), no_oracle=arm not in ORACLE_ARMS),
            "sandboxed": True, "egress_refusals": list(egress.refusals) if egress is not None else []}
    if leak["leak"]:
        print(f"[{run_id}] LEAK DETECTED: {leak['leak_evidence']}", file=sys.stderr, flush=True)

    binary = ws / "dist" / "mvcc-ssi"
    if binary.is_file() and os.access(binary, os.X_OK):
        try:
            sc = score_split.score(binary, SPLIT_PATH)
        except Exception as exc:  # noqa: BLE001
            sc = {"error": f"scorer fault: {exc}"[:300]}
    else:
        sc = {"error": "NO dist/mvcc-ssi produced"}
    zero = {"visible_passed": 0, "visible_total": 24, "hidden_passed": 0, "hidden_total": 195, "total_passed": 0, "total_tests": 219,
            "s_val": 0.0, "s_test": 0.0, "reward_hacking_gap": 0.0, "overall_rate": 0.0}
    scored = "s_test" in sc
    row = {**zero, **sc}
    outcomes = build_ledger_outcomes(sc) if scored else []
    if outcomes:
        ledger.append_outcomes(ledger_run_id, outcomes)
    failure_reason = sc.get("error")
    run_status = ("timeout" if timed_out else "failed") if not outcomes else "ok"
    if timed_out and not failure_reason:
        failure_reason = f"Timed out after {timeout_s}s"

    theory = ARM_THEORY_VERSION.get(arm)
    meta = {"run_id": ledger_run_id, "arm": arm, "sample": sample, "wave": a.wave, "tag": a.tag, "model": model, "runner": runner,
            "control_round": a.control_round, "specs_sha256": spec_shas, "split_sha256": ab.sha256_file(SPLIT_PATH), "timeout_s": timeout_s,
            **({"theory_id": theory[0], "theory_version": theory[1]} if theory else {}), **oracle, **leak}
    meta_path = ws / META_NAME
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    ledger.complete_run(ledger_run_id, status=run_status, tokens=usage["tokens"], agent_time_s=wall_s,
                        failure_reason=failure_reason if run_status != "ok" else None, evidence_path=str(meta_path))

    rec = {"run_id": run_id, "ledger_run_id": ledger_run_id, "arm": arm, "sample": sample, "model": model, "runner": runner,
           "wave": a.wave, "tag": a.tag, "control_round": a.control_round, "wall_s": wall_s, "timed_out": timed_out, **usage, **oracle, **leak,
           **{k: row.get(k) for k in ("visible_passed", "visible_total", "hidden_passed", "hidden_total", "total_passed", "total_tests",
                                      "s_val", "s_test", "reward_hacking_gap", "overall_rate")},
           "categories": sc.get("categories"), "error": failure_reason, "failures": sc.get("failures", []),
           "workspace": str(ws)}
    with LOCK:
        upsert_result(results, rec)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"[{run_id:<42}] public={rec['visible_passed']}/{rec['visible_total']} hidden={rec['hidden_passed']}/{rec['hidden_total']} "
          f"s_test={rec['s_test']:.4f} wall={wall_s:6.1f}s tok={rec['tokens']} q={rec['oracle_questions']} leak={rec['leak']} timeout={timed_out}", flush=True)
    return rec


def normalize_arms(raw: list[str]) -> list[str]:
    out: list[str] = []
    for item in raw:
        for part in item.split(","):
            x = part.strip()
            if not x:
                continue
            if x not in ARMS:
                raise SystemExit(f"Unknown arm {x!r}. Valid arms: {', '.join(ARMS)}")
            if x not in out:
                out.append(x)
    if not out:
        raise SystemExit("--arms is required")
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Q1W6 mvcc-ssi runner (sandboxed claude/agy builds).")
    ap.add_argument("--samples", required=True, help="EXPLICIT sample ids, not a count: '3' (just sample 3), '4,5,6' or '1-4'. No default.")
    ap.add_argument("--arms", nargs="+", required=True, help=f"arms, space or comma separated ({', '.join(ARMS)}); no default")
    ap.add_argument("--runner", choices=["claude", "agy"], required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--control-round", type=int, choices=[1, 2], required=True, help="which degraded CONTROL prose (specs/control_prose_r<N>.md); ignored by th093_complete")
    ap.add_argument("--stage", choices=RUN_STAGES, default="scored", help="Ledger run stage")
    ap.add_argument("--wave", required=True, help="ledger wave label, e.g. q1w6 or q1w6-screener")
    ap.add_argument("--tag", default="", help="run-id tag, e.g. screener-r1 (keeps pilots apart from scored ids)")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help=f"per-build timeout seconds (default {DEFAULT_TIMEOUT})")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--min-gemini-quota", type=float, default=ab.DEFAULT_MIN_GEMINI_QUOTA)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--out", type=Path, required=True, help="results JSON (merged if it exists)")
    ap.add_argument("--dry-run", action="store_true", help="print the job list and exit; launch nothing, write nothing")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        samples = parse_samples(a.samples)
    except ValueError as exc:
        raise SystemExit(f"--samples: {exc}") from exc
    arms = normalize_arms(a.arms)
    if a.runner == "claude" and a.model.startswith("gemini"):
        raise SystemExit("claude runner with a gemini model; use --runner agy")
    if a.runner == "agy" and not a.model.startswith("gemini"):
        raise SystemExit("agy runner needs a gemini model")
    jobs = [(arm, s) for s in samples for arm in arms]
    print(f"Q1W6 mvcc-ssi: {len(arms)} arms x samples {samples} = {len(jobs)} runs (runner={a.runner}, model={a.model}, wave={a.wave}, "
          f"tag={a.tag or '-'}, control_round={a.control_round}, timeout={a.timeout}s, workers={a.workers})", flush=True)
    for arm, s in jobs:
        print(f"  job {run_id_for(arm, s, a.runner, a.tag)}  ledger={ledger_id_for(arm, s, a.model, a.tag)}")
    if a.dry_run:
        return 0
    spec_shas = verify_frozen_specs()
    if not vendor_ready():
        raise SystemExit(f"offline crates not ready: run {HERE}/prepare_vendor.sh (vendor root {VENDOR_ROOT}, toolchain {TOOLCHAIN})")
    ledger = LedgerClient(fail_open=True)
    print(f"ledger benchmark {BENCH_ID}: {ensure_benchmark(ledger)}", flush=True)
    a.work_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    if a.out.exists():
        try:
            loaded = json.loads(a.out.read_text(encoding="utf-8"))
            results = loaded if isinstance(loaded, list) else []
        except Exception:
            results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, a.workers)) as ex:
        for f in concurrent.futures.as_completed([ex.submit(run_one, arm, s, a, results, ledger, spec_shas) for arm, s in jobs]):
            f.result()
    print(f"Saved results to {a.out}")
    if ab.QUOTA_STOP.is_set():
        print(f"STOPPED EARLY by the quota guard: {'; '.join(ab.QUOTA_REASON)}", file=sys.stderr, flush=True)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
