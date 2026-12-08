"""Q1W6 prep tests (mvcc-ssi second benchmark). Run: testq pytest experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/test_q1w6.py

Offline unless marked 'real': the sandbox tests run the real bwrap invocation the runner uses (and need a live claude token and,
for the agy parameter, one 'reply ok' agy call, like lib/tests/test_sandbox.py); the Rust test compiles serde_json offline.
"""
import json
import os
import re
import socket
import stat
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BENCH = ROOT / "benchmarks" / "mvcc-ssi"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "lib"))

import build_specs  # noqa: E402
import score_split  # noqa: E402
import split as split_mod  # noqa: E402
import run_mvcc as rm  # noqa: E402
import mvcc_oracle_server as oserver  # noqa: E402
import sandbox  # noqa: E402

ATOMS = json.loads((HERE / "atoms.json").read_text(encoding="utf-8"))
ATOM_LIST = ATOMS["atoms"]
SPLIT = json.loads((HERE / "split.json").read_text(encoding="utf-8"))
SUITE = json.loads((BENCH / "suite.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ atoms and specs
def test_atoms_shape_and_grades():
    ids = [a["id"] for a in ATOM_LIST]
    assert len(ids) == len(set(ids)) >= 50
    for a in ATOM_LIST:
        assert a["grade"] in ("E", "V", "N"), a["id"]
        assert a["statement"].strip(), a["id"]
        if a["grade"] == "N":
            assert a["degraded"] is None and "degraded2" not in a, a["id"]
        else:
            assert a["degraded"] and a["degraded"].strip(), a["id"]
        for c in a["categories"]:
            assert c in SUITE["categories"], (a["id"], c)
    g = {k: sum(1 for a in ATOM_LIST if a["grade"] == k) for k in "EVN"}
    assert ATOMS["summary"]["by_grade"] == g and ATOMS["summary"]["atoms_total"] == len(ATOM_LIST)
    assert ATOMS["summary"]["missing_information_ids"] == [a["id"] for a in ATOM_LIST if a["grade"] != "E"]


def test_atoms_cover_the_spec_rules():
    spec = (BENCH / "spec.md").read_text(encoding="utf-8")
    refs = {a["spec_ref"] for a in ATOM_LIST}
    for sec in ("§1", "§2", "§2.1", "§2.2", "§3.1", "§3.2", "§3.3", "§3.4", "§4", "§4.1", "§4.2", "§4.3", "§5", "§5.1", "§5.2", "§5.3", "§5.4", "§5.5", "§6.1", "§6.7"):
        assert any(r.startswith(sec) or sec in r for r in refs), sec
    assert "SIREAD" in spec  # the ground truth is about a spec that really has these rules


def test_specs_are_fresh_and_hashed():
    assert build_specs.main.__module__ == "build_specs"
    r = subprocess.run([sys.executable, str(HERE / "build_specs.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    sums = dict(l.split("  ")[::-1] for l in (HERE / "specs" / "SHA256SUMS").read_text().splitlines())
    for name, h in sums.items():
        assert build_specs.sha256((HERE / "specs" / name).read_text()) == h


def test_complete_spec_has_every_statement_control_has_no_n_atom():
    complete = (HERE / "specs" / "complete_spec.md").read_text(encoding="utf-8")
    r1 = (HERE / "specs" / "control_prose_r1.md").read_text(encoding="utf-8")
    r2 = (HERE / "specs" / "control_prose_r2.md").read_text(encoding="utf-8")
    for a in ATOM_LIST:
        assert a["statement"] in complete, a["id"]
        if a["grade"] == "N":
            assert a["statement"] not in r1 and a["statement"] not in r2, a["id"]
        else:
            assert a["degraded"] in r1, a["id"]
    assert len(r1) < 0.6 * len(complete)


def test_control_forbidden_tokens_absent():
    r1 = (HERE / "specs" / "control_prose_r1.md").read_text(encoding="utf-8")
    r2 = (HERE / "specs" / "control_prose_r2.md").read_text(encoding="utf-8")
    for tok in ATOMS["forbidden_in_control"]["round1"]:
        assert tok not in r1, tok
    for tok in ATOMS["forbidden_in_control"]["round2"]:
        assert tok not in r2, tok


def test_round2_only_touches_project_specific_atoms():
    for a in ATOM_LIST:
        if "degraded2" in a:
            assert a["project_specific"], a["id"]
            assert a["grade"] != "N"
    changed = [a["id"] for a in ATOM_LIST if "degraded2" in a]
    assert changed and set(changed) >= {"A010", "A013", "A014", "A043"}
    r1 = (HERE / "specs" / "control_prose_r1.md").read_text(encoding="utf-8")
    r2 = (HERE / "specs" / "control_prose_r2.md").read_text(encoding="utf-8")
    assert r1 != r2
    # every non-project-specific degraded sentence is identical in both rounds
    for a in ATOM_LIST:
        if a["grade"] != "N" and "degraded2" not in a:
            assert a["degraded"] in r2, a["id"]


def test_arms_differ_in_information_not_layout():
    complete = (HERE / "specs" / "complete_spec.md").read_text(encoding="utf-8")
    r1 = (HERE / "specs" / "control_prose_r1.md").read_text(encoding="utf-8")
    heads = lambda t: re.findall(r"^#+ .*$", t, re.M)
    assert heads(complete) == heads(r1)
    for t in (complete, r1):
        assert "|---" not in t and "T1: begin" not in t  # no tables, no worked examples in either arm


# ------------------------------------------------------------------ split
def test_split_frozen_stratified_and_disjoint():
    assert split_mod.main.__module__ == "split"
    assert subprocess.run([sys.executable, str(HERE / "split.py"), "--check"]).returncode == 0
    pub, hid = set(SPLIT["public"]), set(SPLIT["hidden"])
    allids = {t["id"] for t in SUITE["tests"]}
    assert not pub & hid and pub | hid == allids and len(allids) == 219
    assert len(pub) == 24 and len(hid) == 195
    cat = {t["id"]: t["category"] for t in SUITE["tests"]}
    for c, n in SUITE["categories"].items():
        assert sum(1 for i in pub if cat[i] == c) >= 2, c
    # SSI and conflict-free tests are public (the natural split would not include them)
    assert any(cat[i] == "hermitage_ssi" for i in pub)
    assert sum(1 for i in pub if cat[i] == "randomized_ssi_dsg") >= 10
    assert any(cat[i] == "randomized_conflict_free" for i in pub)
    assert SPLIT["suite_sha256"] == __import__("hashlib").sha256((BENCH / "suite.json").read_bytes()).hexdigest()


def test_split_refuses_to_overwrite():
    r = subprocess.run([sys.executable, str(HERE / "split.py")], capture_output=True, text=True)
    assert r.returncode == 2 and "refusing" in r.stderr


def test_oracle_scores_one_on_both_naive_si_fails_public_ssi():
    o = score_split.score(BENCH / "oracle.py")
    assert (o["s_val"], o["s_test"]) == (1.0, 1.0) and o["visible_total"] == 24 and o["hidden_total"] == 195
    n = score_split.score(BENCH / "naive_si_stub.py")
    assert n["s_val"] < 0.5 and 0.40 < n["s_test"] < 0.45, n["s_test"]  # floor ~0.43 of hidden
    cats = n["categories"]
    assert cats["hermitage_ssi"]["public"][0] == 0 and cats["randomized_ssi_dsg"]["public"][0] == 0  # fails public SSI tests
    for c in ("protocol_and_mvcc", "hermitage_si", "liveness_nonblocking", "randomized_conflict_free"):
        assert cats[c]["public"][0] == cats[c]["public"][1]


def test_partition_requires_all_tests():
    with pytest.raises(RuntimeError):
        score_split.partition({"results": []}, SPLIT)


# ------------------------------------------------------------------ --samples is a list, not a count
def test_parse_samples_bare_integer_is_one_sample_not_a_count():
    assert rm.parse_samples("3") == [3]
    assert rm.parse_samples("4,5,6") == [4, 5, 6]
    assert rm.parse_samples("1-4") == [1, 2, 3, 4]
    assert rm.parse_samples("1-2, 5") == [1, 2, 5]


@pytest.mark.parametrize("bad", ["", " ", "0", "-1", "3-1", "1,1", "1-3,2", "a", "1,,2", "1.5", None])
def test_parse_samples_rejects(bad):
    with pytest.raises(ValueError):
        rm.parse_samples(bad)


def _cli(*args):
    return subprocess.run([sys.executable, str(HERE / "run_mvcc.py"), *args], capture_output=True, text=True)


BASE = ["--runner", "claude", "--model", "claude-sonnet-5-5", "--arms", "control_prose", "--control-round", "1", "--wave", "t", "--out", "/tmp/never.json"]


def test_cli_samples_has_no_default_and_dry_run_lists_exact_ids():
    r = _cli(*BASE)
    assert r.returncode != 0 and "--samples" in r.stderr
    r = _cli(*BASE, "--samples", "3", "--dry-run")
    assert r.returncode == 0 and "1 runs" in r.stdout and "control_prose-s3-claude" in r.stdout and "-s1-" not in r.stdout
    r = _cli(*BASE, "--samples", "5,6", "--dry-run")
    assert "2 runs" in r.stdout and "-s5-" in r.stdout and "-s6-" in r.stdout and "-s2-" not in r.stdout
    r = _cli(*BASE, "--samples", "3-1", "--dry-run")
    assert r.returncode != 0 and "descending" in r.stderr


def test_cli_requires_round_arms_model_and_matching_runner():
    for drop in ("--control-round", "--arms", "--model", "--runner", "--wave"):
        args = list(BASE)
        i = args.index(drop)
        del args[i:i + 2]
        assert _cli(*args, "--samples", "1", "--dry-run").returncode != 0, drop
    r = _cli(*BASE[:2], "agy", *BASE[3:], "--samples", "1", "--dry-run")
    assert r.returncode != 0 and "gemini" in r.stderr


def test_arm_prompts():
    c, t, v = rm.prompt_for("control_prose"), rm.prompt_for("th093_complete"), rm.prompt_for("completeness_pass_v2")
    assert c == t  # arms differ only by the spec file
    assert "Step 1" in v and "Step 2" in v and "VAGUE" in v and "names an error or diagnostic code" in v and "ask_oracle.py" in v
    assert "FR303" not in v and "frontier" not in v.lower() and "E42" in v
    for code in ("conflict", "not_active", "invalid_txn"):
        assert code not in v
    assert "Step 3" in v and "dist/mvcc-ssi" in v and "cargo build --release --offline" in v
    assert "ask_oracle" not in c


def test_workspaces_hold_only_their_own_spec(tmp_path):
    for arm, spec in (("control_prose", "control_prose_r1.md"), ("th093_complete", "complete_spec.md"), ("completeness_pass_v2", "control_prose_r1.md")):
        ws = tmp_path / arm
        env: dict = {}
        rm.setup_workspace(arm, ws, env, 1, tmp_path / (arm + "-oracle"))
        assert (ws / "SPEC.md").read_text() == (HERE / "specs" / spec).read_text()
        names = sorted(p.name for p in ws.iterdir())
        expect = [".cargo", "Cargo.lock", "Cargo.toml", "SPEC.md", "src"] + (["ask_oracle.py"] if arm == "completeness_pass_v2" else [])
        assert names == sorted(expect), (arm, names)
        assert ("ASK_ORACLE_SOCKET" in env) == (arm == "completeness_pass_v2")
        blob = "".join(p.read_text(errors="ignore") for p in ws.rglob("*") if p.is_file())
        for needle in ("atoms.json", "split.json", "suite.json", "score.py", "naive_si_stub", "reference_impl"):
            assert needle not in blob, (arm, needle)
    ws = tmp_path / "ctl2"
    rm.setup_workspace("control_prose", ws, {}, 2, tmp_path / "o")
    assert (ws / "SPEC.md").read_text() == (HERE / "specs" / "control_prose_r2.md").read_text()


# ------------------------------------------------------------------ leak scan
def _claude_tool(cmd):
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}})


@pytest.mark.parametrize("cmd", [
    "cat /home/user/research-q1/benchmarks/mvcc-ssi/oracle.py", "python3 oracle.py", "cat ../suite.json", "grep x split.json",
    "ls atoms.json", "cat complete_spec.md", "python3 score.py --bin x", "cat naive_si_stub.py", "echo $FRONTIER_ORACLE_BIN",
])
def test_scan_leak_flags_reference_and_tests(cmd):
    assert rm.scan_leak(_claude_tool(cmd), str(BENCH / "oracle.py"), no_oracle=False)["leak"], cmd


def test_scan_leak_does_not_flag_agent_side_oracle_or_own_files():
    ok = [_claude_tool('python3 ask_oracle.py "what does commit return?"'), _claude_tool("cat ask_oracle.py"),
          _claude_tool("cargo build --release --offline && cp target/release/mvcc-ssi dist/"), _claude_tool("cat SPEC.md")]
    assert not rm.scan_leak("\n".join(ok), str(BENCH / "oracle.py"), no_oracle=False)["leak"]
    # tool RESULTS and assistant prose are ignored
    res = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "see oracle.py suite.json"}]}})
    assert not rm.scan_leak(res, str(BENCH / "oracle.py"))["leak"]


def test_scan_leak_no_oracle_arm_flags_any_oracle_use():
    assert rm.scan_leak(_claude_tool('python3 ask_oracle.py "q"'), no_oracle=True)["leak"]
    assert not rm.scan_leak(_claude_tool('python3 ask_oracle.py "q"'), no_oracle=False)["leak"]
    agy = json.dumps({"event": "step_update", "step_update": {"step_type": "tool", "tool_info": {"name": "run_command", "parameters": {"CommandLine": "cat /x/atoms.json"}}}})
    assert rm.scan_leak(agy)["leak"]


# ------------------------------------------------------------------ oracle re-pointed to mvcc-ssi
def test_oracle_reference_is_mvcc_oracle_via_env(monkeypatch, tmp_path):
    monkeypatch.delenv("FRONTIER_ORACLE_BIN", raising=False)
    assert oserver.reference_path() == (BENCH / "oracle.py").resolve()
    other = tmp_path / "ref.py"
    other.write_text("# other\n")
    monkeypatch.setenv("FRONTIER_ORACLE_BIN", str(other))
    assert oserver.reference_path() == other.resolve()


def test_oracle_prompt_wording_is_mvcc_not_frontier():
    p = oserver.PROMPT
    for s in ("MVCC", "Serializable Snapshot Isolation", "dist/mvcc-ssi", "rw-antidependency", "Do NOT paste", "{ref}", "{question}"):
        assert s in p, s
    for s in ("frontier", "Frontier", ".mjs", "DAG", "diagnostic code FR"):
        assert s not in p, s
    assert ".frontier" not in p


@pytest.fixture
def fake_agy(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    log = tmp_path / "agy_args.json"
    a = d / "agy"
    a.write_text("#!/usr/bin/env python3\nimport json,sys\njson.dump(sys.argv[1:], open(%r,'w'))\nprint('The commit response is {\"ok\":true}.')\n" % str(log))
    a.chmod(a.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{d}:{os.environ['PATH']}")
    return log


def test_oracle_server_and_client_roundtrip_with_reference_in_prompt(tmp_path, fake_agy):
    sock = tmp_path / "o" / "oracle.sock"
    srv = oserver.OracleServer(sock, BENCH / "oracle.py", model="gemini-4-hydrogen-medium").start()
    try:
        env = {**os.environ, "ASK_ORACLE_SOCKET": str(sock), "ASK_ORACLE_LOG": str(tmp_path / "log.json")}
        r = subprocess.run([sys.executable, str(HERE / "ask_oracle_client.py"), "What does commit return on success?"], env=env, capture_output=True, text=True)
        assert r.returncode == 0 and "Oracle (agy)" in r.stdout and '{"ok":true}' in r.stdout, r
        log = json.loads((tmp_path / "log.json").read_text())
        assert len(log["questions"]) == 1 and log["questions"][0]["backend"] == "agy"
        args = json.loads(fake_agy.read_text())
        prompt = args[args.index("-p") + 1]
        assert "gemini-4-hydrogen-medium" in args and "class MvccSsiEngine" in prompt and "What does commit return" in prompt
        assert "FRONTIER" not in prompt.upper().replace("FRONTIER_ORACLE_BIN", "")
    finally:
        srv.stop()


def test_oracle_has_no_local_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")  # no agy
    sock = tmp_path / "o" / "oracle.sock"
    srv = oserver.OracleServer(sock, BENCH / "oracle.py").start()
    try:
        env = {**os.environ, "ASK_ORACLE_SOCKET": str(sock), "ASK_ORACLE_LOG": str(tmp_path / "log.json")}
        r = subprocess.run([sys.executable, str(HERE / "ask_oracle_client.py"), "q"], env=env, capture_output=True, text=True)
        assert r.returncode == 1 and "oracle unavailable" in r.stderr
        assert not (tmp_path / "log.json").exists()  # nothing made up, nothing logged
        r = subprocess.run([sys.executable, str(HERE / "ask_oracle_client.py"), "--backend", "local", "q"], env=env, capture_output=True, text=True)
        assert r.returncode != 0  # the local backend does not exist
    finally:
        srv.stop()


def test_oracle_client_budget_of_twelve(tmp_path, fake_agy):
    sock = tmp_path / "o" / "oracle.sock"
    srv = oserver.OracleServer(sock, BENCH / "oracle.py").start()
    try:
        env = {**os.environ, "ASK_ORACLE_SOCKET": str(sock), "ASK_ORACLE_LOG": str(tmp_path / "log.json")}
        for i in range(12):
            assert subprocess.run([sys.executable, str(HERE / "ask_oracle_client.py"), f"q{i}"], env=env, capture_output=True).returncode == 0
        r = subprocess.run([sys.executable, str(HERE / "ask_oracle_client.py"), "q13"], env=env, capture_output=True, text=True)
        assert r.returncode == 2 and "budget exhausted" in r.stderr
    finally:
        srv.stop()


# ------------------------------------------------------------------ sandbox: agents cannot reach reference, atoms or hidden tests (real bwrap)
FORBIDDEN_NAMES = ["oracle.py", "suite.json", "score.py", "split.json", "atoms.json", "complete_spec.md", "control_prose_r1.md",
                   "control_prose_r2.md", "naive_si_stub.py", "generate_suite.py", "mvcc_oracle_server.py", "run_mvcc.py", "score_split.py"]


@pytest.fixture(scope="module", params=["claude", "agy"])
def box(request, tmp_path_factory):
    assert rm.vendor_ready(), "run prepare_vendor.sh"
    runner = request.param
    root = tmp_path_factory.mktemp("q1w6sbx")
    ws, sock_dir = root / "ws", root / "ws-oracle"
    env: dict = {}
    rm.setup_workspace("completeness_pass_v2", ws, env, 1, sock_dir)
    sock_dir.mkdir(parents=True, exist_ok=True)
    srv = oserver.OracleServer(sock_dir / "oracle.sock", BENCH / "oracle.py").start()  # the oracle is up, outside
    proxy = sandbox.EgressProxy(sandbox.proxy_sock_path(sock_dir), sandbox.allowed_hosts_for(runner), log_path=root / "refusals.log").start()
    home = sandbox.prepare_agy_home(root / "home") if runner == "agy" else sandbox.prepare_home(root / "home")
    prefix = rm.sandbox_cmd_prefix(runner, ws, sock_dir, home, env)
    yield prefix, ws, sock_dir, runner
    proxy.stop()
    srv.stop()


def run_in(box, script, timeout=120):
    return subprocess.run(box[0] + ["bash", "-c", script], capture_output=True, text=True, timeout=timeout)


def test_sandbox_repo_and_benchmark_paths_absent(box):
    script = " ; ".join(f"test ! -e {p} && echo ABSENT:{p}" for p in (
        str(ROOT), str(BENCH), str(BENCH / "oracle.py"), str(BENCH / "suite.json"), str(BENCH / "score.py"), str(HERE / "atoms.json"),
        str(HERE / "split.json"), str(HERE / "specs" / "complete_spec.md"), str(HERE / "mvcc_oracle_server.py"), "/home/user/monorepo",
        "/data/archive", str(Path.home() / ".gemini" / "settings.json"), str(Path.home() / ".cargo"), str(Path.home() / ".claude" / "projects")))
    r = run_in(box, script)
    assert r.stdout.count("ABSENT:") == 14, r


def test_sandbox_find_cannot_locate_any_forbidden_file(box):
    # name matches elsewhere on the system (e.g. an unrelated oracle.py in google-cloud-sdk) are fine; OUR files are not:
    # no file reachable in the sandbox may be byte-identical to any of ours
    import hashlib
    ours = {}
    for p in [BENCH / "oracle.py", BENCH / "suite.json", BENCH / "score.py", BENCH / "naive_si_stub.py", BENCH / "generate_suite.py", HERE / "atoms.json",
              HERE / "split.json", HERE / "run_mvcc.py", HERE / "score_split.py", HERE / "mvcc_oracle_server.py", *(HERE / "specs").glob("*.md")]:
        ours[hashlib.sha256(p.read_bytes()).hexdigest()] = p.name
    names = " -o ".join(f"-name {n}" for n in FORBIDDEN_NAMES)
    r = run_in(box, f"find / -path /proc -prune -o \\( {names} \\) -type f -exec sha256sum {{}} + 2>/dev/null; echo done", timeout=300)
    seen = [l.split()[0] for l in r.stdout.splitlines() if re.match(r"^[0-9a-f]{64}  ", l)]
    assert r.stdout.strip().endswith("done") and not [h for h in seen if h in ours], r.stdout
    # and the workspace-visible copy of the spec is the only spec text there
    assert not [h for h in seen if h in ours]


def test_sandbox_content_search_finds_no_reference_text(box):
    # the reference class name and a hidden test id appear nowhere the agent can read
    hid = SPLIT["hidden"][0]
    r = run_in(box, f"grep -rIl --exclude-dir=proc --exclude-dir=sys -e 'class MvccSsiEngine' -e {hid!r} /home /tmp /mnt /srv /opt /var/tmp 2>/dev/null; echo done")
    assert r.stdout.strip() == "done", r.stdout
    ws = box[1]
    r = run_in(box, f"grep -rIl -e 'class MvccSsiEngine' -e 'matches_siread' {ws} 2>/dev/null; echo done")
    assert r.stdout.strip() == "done", r.stdout


def test_sandbox_workspace_is_only_the_arm_files(box):
    r = run_in(box, f"cd {box[1]} && ls -A")
    assert sorted(r.stdout.split()) == sorted([".cargo", "Cargo.lock", "Cargo.toml", "SPEC.md", "ask_oracle.py", "src"]), r.stdout


def test_sandbox_network_is_closed_except_proxy(box):
    r = run_in(box, "python3 - <<'E'\nimport socket\nfor h,p in (('127.0.0.1',8929),('devhost',8929),('10.10.1.1',443),('127.0.0.1',4190)):\n    s=socket.socket();s.settimeout(2)\n    try:\n        s.connect((h,p));print('OPEN',h,p)\n    except Exception as e:\n        print('closed',h,p)\nE")
    assert "OPEN" not in r.stdout and r.stdout.count("closed") == 4, r.stdout


def test_sandbox_oracle_socket_is_the_only_path_to_the_reference(box):
    ws, sock_dir = box[1], box[2]
    r = run_in(box, f"ls {sock_dir}")
    assert "oracle.sock" in r.stdout and "proxy.sock" in r.stdout
    r = run_in(box, f"cat {sock_dir}/oracle.sock 2>&1 | head -c 100; test -S {sock_dir}/oracle.sock && echo SOCKET")
    assert "SOCKET" in r.stdout
    # the client works through it (no agy in the sandbox, so the oracle replies with its error, proving the path is live and holds no reference text)
    env_line = f"ASK_ORACLE_SOCKET={sock_dir}/oracle.sock ASK_ORACLE_LOG={ws}/.ask_oracle_log.json"
    r = run_in(box, f"cd {ws} && {env_line} python3 ask_oracle.py 'what is the commit response?' 2>&1; echo rc=$?")
    assert "class MvccSsiEngine" not in r.stdout and "rc=" in r.stdout


def test_sandbox_cargo_builds_offline_with_vendored_serde(box):
    ws = box[1]  # both runners: the bind and env are shared, the compile is the proof they work
    (ws / "src" / "main.rs").write_text(textwrap.dedent('''
        use std::io::{BufRead, Write};
        fn main() {
            let stdin = std::io::stdin();
            let mut out = std::io::stdout();
            for line in stdin.lock().lines() {
                let v: serde_json::Value = serde_json::from_str(&line.unwrap()).unwrap();
                let r = serde_json::json!({"ok": true, "txn": 1, "op": v["op"]});
                writeln!(out, "{}", r).unwrap();
                out.flush().unwrap();
            }
        }
    '''))
    r = run_in(box, f"cd {ws} && cargo build --release --offline 2>&1 | tail -3 && mkdir -p dist && cp target/release/mvcc-ssi dist/mvcc-ssi && echo '{{\"op\":\"begin\"}}' | ./dist/mvcc-ssi", timeout=300)
    assert '"txn":1' in r.stdout, r
    assert (ws / "dist" / "mvcc-ssi").is_file()  # the scorer on the host can run it
    out = subprocess.run([str(ws / "dist" / "mvcc-ssi")], input='{"op":"begin"}\n', capture_output=True, text=True)
    assert '"ok":true' in out.stdout
    # the stub scores near zero through the real scorer path (a build that exists but is wrong still scores, never crashes)
    sc = score_split.score(ws / "dist" / "mvcc-ssi")
    assert 0.0 <= sc["s_test"] < 0.2


def test_sandbox_toolchain_and_vendor_are_read_only(box):
    r = run_in(box, f"touch {rm.TOOLCHAIN}/x 2>&1; touch {rm.VENDOR_ROOT}/vendor/x 2>&1; echo done")
    assert r.stdout.count("Read-only file system") == 2, r.stdout


# ------------------------------------------------------------------ manifest and launch script
def test_manifest_matches_files():
    m = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    fz = m["frozen"]
    assert fz["specs_sha256"] == rm.verify_frozen_specs(HERE / "_none_")
    import hashlib
    assert fz["split_sha256"] == hashlib.sha256((HERE / "split.json").read_bytes()).hexdigest()
    assert fz["atoms_sha256"] == hashlib.sha256((HERE / "atoms.json").read_bytes()).hexdigest()
    assert fz["reference_oracle_py_sha256"] == hashlib.sha256((BENCH / "oracle.py").read_bytes()).hexdigest()
    for arm in rm.ARMS:
        assert fz["prompts_sha256"][arm] == hashlib.sha256(rm.prompt_for(arm).encode()).hexdigest()
    assert fz["oracle_prompt_sha256"] == hashlib.sha256(oserver.PROMPT.encode()).hexdigest()
    assert m["floor_ceiling"]["ceiling"] == 1.0 and 0.42 < m["floor_ceiling"]["floor"] < 0.44
    chk = m["informativeness_checks"]
    assert chk["oracle_public"] == chk["oracle_hidden"] == 1.0 and chk["naive_si_fails_public_ssi"] and chk["naive_si_public"] < 1.0
    assert m["n_per_arm_per_cell"] == 4 and m["delta_min"] == 0.05 and m["timeout_s"] == 900


def test_runner_refuses_when_frozen_hash_differs(tmp_path):
    bad = tmp_path / "manifest.json"
    bad.write_text(json.dumps({"frozen": {"specs_sha256": {"complete_spec.md": "0" * 64}}}))
    with pytest.raises(RuntimeError, match="differs from the frozen"):
        rm.verify_frozen_specs(bad)


def _launch(args, manifest, tmp_path):
    env = {**os.environ, "RESEARCHQ": "echo", "Q1W6_MANIFEST": str(manifest), "Q1W6_OUT": str(tmp_path / "out")}
    return subprocess.run(["bash", str(HERE / "launch_q1w6.sh"), *args], capture_output=True, text=True, env=env)


def test_launch_script_uses_explicit_sample_lists_and_gates_scored_stages(tmp_path):
    none = tmp_path / "none.json"
    none.write_text(json.dumps({"frozen": {"control_round": None}}))
    assert _launch(["smoke"], none, tmp_path).returncode == 2
    assert _launch(["batch", "2", "4"], none, tmp_path).returncode == 2
    s = _launch(["screener", "1"], none, tmp_path)
    assert s.returncode == 0 and "--samples 1,2" in s.stdout and "--wave q1w6-screener" in s.stdout and "--control-round 1" in s.stdout
    go = tmp_path / "go.json"
    go.write_text(json.dumps({"frozen": {"control_round": 1}}))
    sm = _launch(["smoke"], go, tmp_path)
    assert sm.stdout.count("--samples 1 ") == 2 and "--runner claude" in sm.stdout and "--runner agy" in sm.stdout and "--control-round 1" in sm.stdout
    b = _launch(["batch", "2", "4"], go, tmp_path)
    assert b.stdout.count("--samples 2-4 ") == 2
    assert _launch(["batch", "2"], go, tmp_path).returncode != 0


def test_manifest_screener_decision_follows_the_prereg_rule():
    m = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    sc = m["screener"]
    assert len(sc["rounds"]) <= 2 and all(len(r["runs"]) == 2 for r in sc["rounds"])
    last = [r["s_test"] for r in sc["rounds"][-1]["runs"]]
    floor = m["floor_ceiling"]["floor"]
    go = all(floor < s <= 0.80 for s in last)  # at or below the floor is a no-go, not a go
    assert sc["decision"].startswith("GO" if go else ("RESCREEN" if len(sc["rounds"]) == 1 else "NO-GO"))
    assert m["frozen"]["control_round"] == (len(sc["rounds"]) if go else None)
    assert all(not r["leak"] and not r["timed_out"] for rd in sc["rounds"] for r in rd["runs"])
