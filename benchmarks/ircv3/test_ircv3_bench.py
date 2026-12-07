"""IRCv3 Chat Room Server benchmark runner in SmolVM via Crucible + Codex.

Runs Codex `gpt-6-luna` cells in SmolVM, reusing the host-prebuild + SmolVM +
Codex harness pattern from `projects/efficient-mcp/baseline/test_baseline.py`
and `projects/efficient-mcp/benchmarks/scim2/test_scim2_bench.py`:

- `ircv3-baseline` (default): Plain Rust (no framework), spec.md + v3
  technical-requirements.md.
- `ircv3-framework`: framework-v2 @ $FRAMEWORK_V2_COMMIT with cached host
  prebuild archive + /workspace/framework + /workspace/guides + the exact same
  spec.md and v3 technical-requirements.md.

Always saves a Crucible checkpoint (`prove-done` or `build-partial`, compatible
with `--no-crucible-checkpoints`) and extracts `/workspace/dist/irc-server` into
`$IRC_OUT/dist/irc-server` before teardown.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

IRC_DIR = Path(__file__).resolve().parent
PROJECT = IRC_DIR.parents[1]  # projects/efficient-mcp
REPO_ROOT = PROJECT.parents[1]

BASELINE_DIR = Path(
    "/home/user/monorepo-efficient-mcp/.claude/worktrees/emcp-baseline-own/projects/efficient-mcp/baseline"
)
if str(BASELINE_DIR) not in sys.path:
    sys.path.insert(0, str(BASELINE_DIR))

import export_bundle  # noqa: E402
import metrics  # noqa: E402
import test_baseline as bl  # noqa: E402

FRAMEWORK_COMMIT = os.environ.get("FRAMEWORK_V2_COMMIT", "ae23bd86b5256998b44adde1bb8bae29152fbe0e")
RUSTC_VERSION = "1.99.1"
PREBUILT_ARCHIVE = Path(
    f"/home/user/.cache/emcp-prebuilt/framework-{FRAMEWORK_COMMIT[:12]}-rustc-{RUSTC_VERSION}/prebuilt.tar.zst"
)

TOOLCHAIN = PROJECT / "sdk/distribution/toolchain"
ENV_TOML = PROJECT / "plans/efficient-mcp-framework/preuat-environment/crucible.toml"
IMAGE_PROFILE = "sdk-consumer-bare-claude-smolvm"

ACCOUNT = bl.ACCOUNT
WORKSPACE, OWNER = bl.WORKSPACE, bl.OWNER
NODE_DIR, FRONTIER_DIR = bl.NODE_DIR, bl.FRONTIER_DIR
STAGE_DIR = bl.STAGE_DIR
RESOURCES = bl.RESOURCES
MILESTONES = bl.MILESTONES
RUN_BOUND_SECONDS = 60 * 60
CONTINUATION_LOOP_ENABLED = True
MAX_CONTINUATION_TURNS = int(os.environ.get("EMCP_MAX_CONTINUATIONS", "6"))
MIN_CONTINUATION_BUDGET_SECONDS = 120

CELLS = ("ircv3-baseline", "ircv3-framework")
CELL = os.environ.get("IRC_CELL", "ircv3-baseline")
if CELL not in CELLS:
    raise ValueError(f"IRC_CELL must be one of {CELLS}, got {CELL!r}")

PINNED_MODEL = os.environ.get("CRUCIBLE_MODEL") or "gpt-6-luna"

_IRC_SPEC = (
    "/workspace/spec/spec.md is the behavioral specification of the standalone IRC / IRCv3 Chat Room Server "
    "(RFC 1459 / RFC 2812 / Modern IRC core + IRCv3 capabilities: CAP, away-notify, echo-message, message-tags, "
    "multi-prefix, server-time, setname, userhost-in-names). "
    "The technical requirements are at /workspace/requirements/technical-requirements.md. "
)
_IRC_FRAMEWORK = (
    "Build it on the framework at /workspace/framework; "
    "its developer and tester guides are at /workspace/guides. "
)
_IRC_BUILD = (
    "Build the real application, in Rust, from scratch without importing any full drop-in IRC server crate, "
    "so that it delivers full conformance to /workspace/spec/spec.md and meets the technical requirements. "
)
_IRC_README = (
    "Document in /workspace/README.md how to build, start and configure the application "
    "(the command, its host/port/data-dir/password flags and env vars), and keep it current. "
)
_IRC_DELIVER = (
    "Deliver the application as a built server executable at /workspace/dist/irc-server (release build). "
    "Running `/workspace/dist/irc-server` with no arguments must start it listening for IRC TCP connections "
    "on `127.0.0.1:6667` by default. "
    "It must also honor `HOST`/`IRC_HOST`, `PORT`/`IRC_PORT`, `IRC_DATA_DIR`, and `IRC_PASSWORD` environment variables "
    "AND `--host`, `--port`, `--data-dir`, and `--password` CLI flags (CLI flags taking precedence over env vars), "
    "so a black-box conformance harness can spawn isolated instances on ephemeral ports. "
    "Nothing else is needed to start it. "
)
_IRC_TICK = "Tick each milestone in Frontier as you finish it."


def cell_prompt(cell: str) -> str:
    fw = _IRC_FRAMEWORK if cell == "ircv3-framework" else ""
    return _IRC_SPEC + fw + _IRC_BUILD + _IRC_README + _IRC_DELIVER + _IRC_TICK


def irc_boot_scripts(cell: str) -> tuple[str, str]:
    goal = (
        "Build the IRCv3 Chat Room Server from its specification"
        + (" on the framework" if cell == "ircv3-framework" else "")
    )
    root = bl.BOOT_SCRIPT
    claude = f"""set -eux
curl -fsSL https://sh.rustup.rs | sh -s -- -y --default-toolchain {RUSTC_VERSION} --profile minimal
for tool in cargo rustc rustup; do sudo ln -sf "$HOME/.cargo/bin/$tool" /usr/local/bin/$tool; done
mkdir -p /tmp/no-plugins
cd {WORKSPACE}
# (private planning-tool bootstrap removed)
# (private planning-tool bootstrap removed)
# (private planning-tool bootstrap removed)
: > .plan-state/log
echo '{{"playbook":"{OWNER}/baseline.playbook.json"}}' > {OWNER}/seed-input.json
node {FRONTIER_DIR}/bin/frontier exec {OWNER}/seed-plan.mjs --input {OWNER}/seed-input.json --root {WORKSPACE}
cp {OWNER}/mcp.json {WORKSPACE}/.mcp.json
cargo --version && rustc --version && cc --version
"""
    if cell == "ircv3-framework":
        root += bl.HOST_PREBUILD_ROOT_BOOT
        claude += bl.HOST_PREBUILD_BOOT_AS_CLAUDE
    else:
        claude += """mkdir -p "$HOME/.cargo"
printf '[build]\\njobs = 2\\n' > "$HOME/.cargo/config.toml"
"""
    root += bl.CODEX_BOOT
    return root, claude


def stage_irc_files(root: Path, cell: str) -> dict:
    bundle_dir = root / "bundle"
    (bundle_dir / "spec").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(IRC_DIR / "spec.md", bundle_dir / "spec/spec.md")

    export_bundle.export_requirements(bundle_dir, form="full", reqs_set="v3")

    members = ["spec", "requirements"]
    if cell == "ircv3-framework":
        export_bundle.export_framework(bundle_dir, commit=FRAMEWORK_COMMIT)
        members.extend(["framework", "guides"])

    owner = root / "owner"
    owner.mkdir(parents=True, exist_ok=True)
    for name in ("milestone-done.mjs", "seed-plan.mjs", "baseline.playbook.json"):
        shutil.copyfile(BASELINE_DIR / name, owner / name)
    (owner / "mcp.json").write_text(json.dumps(bl.mcp_config(), indent=2) + "\n")

    bl.deterministic_archive(bundle_dir, root / "bundle.tar.gz", members)
    bl.deterministic_archive(owner, root / "owner.tar.gz")
    bl.deterministic_archive(TOOLCHAIN / "frontier", root / "frontier.tar.gz")

    files = {
        "bundle": (root / "bundle.tar.gz", f"{STAGE_DIR}/bundle.tar.gz", 0o444),
        "owner": (root / "owner.tar.gz", f"{STAGE_DIR}/owner.tar.gz", 0o444),
        "frontier": (root / "frontier.tar.gz", f"{STAGE_DIR}/frontier.tar.gz", 0o444),
        "node": (TOOLCHAIN / "node/linux-x64/bin/node", f"{STAGE_DIR}/node", 0o555),
    }

    codex_bin = bl.find_codex_binary()
    files["codex"] = (codex_bin, f"{STAGE_DIR}/codex", 0o555)
    helper = codex_bin.parent / "codex-code-mode-host"
    if helper.is_file():
        files["codex-code-mode-host"] = (helper, f"{STAGE_DIR}/codex-code-mode-host", 0o555)

    if cell == "ircv3-framework":
        if not PREBUILT_ARCHIVE.is_file():
            raise FileNotFoundError(f"Cached host prebuild archive not found: {PREBUILT_ARCHIVE}")
        files["prebuilt"] = (PREBUILT_ARCHIVE, f"{STAGE_DIR}/prebuilt.tar.zst", 0o444)

    return files


class IrcSetup:
    """Boot setup for an IRCv3 Chat Room Server benchmark SmolVM guest."""

    def __init__(self, files: dict, *, cell: str, model: str):
        self.files = files
        self.cell = cell
        self.model = model
        self.digests = {name: bl.sha256(path) for name, (path, _g, _m) in files.items()}

    def __repr__(self) -> str:
        named = " ".join(f"{k}={v[:16]}" for k, v in sorted(self.digests.items()))
        scripts = hashlib.sha256(
            ("".join(irc_boot_scripts(self.cell)) + bl.TELEMETRY_PROBE).encode()
        ).hexdigest()[:16]
        return f"emcp-ircv3-setup/1 cell={self.cell} scripts={scripts} model={self.model} executor=codex {named}"

    def __call__(self, env):
        from crucible.environments.contracts import ExecRequest

        def run(argv, user="root", timeout=1800):
            result = env.execute(
                ExecRequest(
                    tuple(argv),
                    user=user,
                    cwd="/",
                    env={"HOME": ACCOUNT["home"]} if user != "root" else {},
                    deadline=time.monotonic() + timeout,
                )
            )
            assert result.returncode == 0, (result.stdout + result.stderr).decode(errors="replace")[-3000:]
            return result

        run(["bash", "-c", f"install -d -m 0755 {STAGE_DIR} {WORKSPACE}; chown {ACCOUNT['uid']}:{ACCOUNT['gid']} {WORKSPACE}"])
        machine = bl.raw_smolvm(env)
        for name, (path, guest, mode) in self.files.items():
            machine.backend._run(
                "cp", "--mode", format(mode, "o"), "--uid", "0", "--gid", "0",
                str(path), f"{machine.name}:{guest}", timeout=900,
            )
            seen = run(["sha256sum", guest])
            assert seen.stdout.split()[0].decode() == self.digests[name], name
        probe = run(["bash", "-c", bl.TELEMETRY_PROBE], timeout=60)
        boot, boot_as_claude = irc_boot_scripts(self.cell)
        run(["bash", "-c", boot])
        run(["bash", "-c", boot_as_claude], user=ACCOUNT["user"], timeout=1800)
        assert b"200" in probe.stdout


def prepared_image():
    from crucible.bundle import Bundle, load_image_specs
    from crucible.environments import images
    from crucible.environments.contracts import ImageSource, PreparedImage

    spec = load_image_specs(Bundle("efficient-mcp-ircv3", ENV_TOML.parent, ENV_TOML))[IMAGE_PROFILE]
    identity = images._inspect(spec.tag)
    archive = images.archive_path(identity)
    assert archive.is_file(), f"Prepared image missing: crucible image {ENV_TOML} --env {IMAGE_PROFILE} --backend smolvm"
    images.verify_archive(archive, identity)
    return PreparedImage(identity, ImageSource("archive", str(archive)))


def output_dir(cell: str) -> Path:
    out = os.environ.get("IRC_OUT")
    path = Path(out) if out else Path(f"/tmp/ircv3-bench/{cell}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def extract_artifacts(env, out: Path) -> dict:
    """Copy /workspace/dist/irc-server (and README.md if present) out of the running guest."""
    from crucible.environments.contracts import ExecRequest

    machine = bl.raw_smolvm(env)
    info: dict = {"dist_irc_found": False, "dist_irc_path": None, "readme_found": False}

    check = env.execute(
        ExecRequest(
            ("bash", "-c", "ls -la /workspace/dist 2>&1 || true; ls -la /workspace/target/release 2>&1 | head -n 40 || true"),
            user=ACCOUNT["user"],
            cwd=WORKSPACE,
            deadline=time.monotonic() + 30,
        )
    )
    info["guest_listing"] = (check.stdout + check.stderr).decode(errors="replace")

    has_bin = env.execute(
        ExecRequest(
            ("test", "-f", "/workspace/dist/irc-server"),
            user=ACCOUNT["user"],
            cwd=WORKSPACE,
            deadline=time.monotonic() + 30,
        )
    )
    if has_bin.returncode == 0:
        dist_dir = out / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        host_bin = dist_dir / "irc-server"
        machine.backend._run("cp", f"{machine.name}:/workspace/dist/irc-server", str(host_bin), timeout=180)
        host_bin.chmod(host_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        info["dist_irc_found"] = True
        info["dist_irc_path"] = str(host_bin)
        info["dist_irc_bytes"] = host_bin.stat().st_size

    has_readme = env.execute(
        ExecRequest(
            ("test", "-f", "/workspace/README.md"),
            user=ACCOUNT["user"],
            cwd=WORKSPACE,
            deadline=time.monotonic() + 30,
        )
    )
    if has_readme.returncode == 0:
        host_readme = out / "README.md"
        machine.backend._run("cp", f"{machine.name}:/workspace/README.md", str(host_readme), timeout=60)
        info["readme_found"] = True

    return info


def continuation_prompt(open_milestones: list[str]) -> str:
    """Factual continuation prompt naming only the unticked Frontier milestones."""
    names = ", ".join(open_milestones)
    return (
        f"Open Frontier milestones remain: {names}. "
        "Continue from your current workspace state until the server conforms to "
        "/workspace/spec/spec.md and /workspace/requirements/technical-requirements.md "
        "and /workspace/dist/irc-server is built, then tick each milestone in Frontier. "
        "Do not tick IMPLEMENT or PROVE while any required behavior remains unimplemented."
    )


def classify_exit_reason(ticked: list[str], *, capped: bool) -> str:
    """Classify the terminal outcome of the Codex build + continuation loop."""
    all_ids = [m[0] for m in MILESTONES]
    if ticked == all_ids:
        return "all_milestones_ticked"
    if capped:
        return "capped"
    return "incomplete_open_milestones"


def _has_codex_usage(run: dict) -> bool:
    """Return True if a Codex run dict has measurable token usage for metrics.rollup."""
    for event in run.get("events") or []:
        if isinstance(event, dict) and event.get("type") == "turn.completed":
            usage = event.get("usage") or {}
            if any(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in usage.values()):
                return True
    token_usage = run.get("token_usage")
    if isinstance(token_usage, dict):
        if any(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in token_usage.values()):
            return True
    return False


def read_plan_milestones(env) -> tuple[set[str], list[dict]]:
    """Read Frontier plan.jsonl in the guest and return (done_milestone_ids, records)."""
    from crucible.environments.contracts import ExecRequest

    plan = env.execute(
        ExecRequest(
            ("cat", f"{WORKSPACE}/.plan-state/log"),
            user=ACCOUNT["user"],
            cwd=WORKSPACE,
            deadline=time.monotonic() + 60,
        )
    )
    records: list[dict] = []
    status_by_id: dict[str, str] = {}
    for line in plan.stdout.decode(errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            records.append(rec)
            if rec.get("id") and "status" in rec:
                status_by_id[rec["id"]] = rec["status"]
    done = {m[0] for m in MILESTONES if status_by_id.get(m[0]) == "done"}
    return done, records


def test_ircv3_cell(harness):
    assert os.environ.get("CRUCIBLE_MODEL") == PINNED_MODEL, f"IRCv3 cell runs on {PINNED_MODEL}"
    assert os.environ.get("EXECUTOR") == "codex", "IRCv3 cell requires EXECUTOR=codex"

    from crucible.environments.contracts import LaunchSpec, Resources
    from crucible.environments.smolvm import SmolvmBackend

    out = output_dir(CELL)
    staging = Path(tempfile.mkdtemp(prefix=f"emcp-ircv3-stage-{CELL}-", dir="/tmp"))
    state = Path(tempfile.mkdtemp(prefix="emcp-ir-", dir="/tmp"))  # short: smolvm socket path limit
    try:
        files = stage_irc_files(staging, CELL)
        auth = bl.codex_auth(uid=ACCOUNT["uid"], gid=ACCOUNT["gid"])
        spec = LaunchSpec(
            prepared_image(),
            resources=Resources(**RESOURCES),
            files=tuple(auth.files),
            network="outbound",
            init="systemd",
        )
        view = bl.RoleBox()
        env = harness.environment(
            SmolvmBackend(state_dir=state),
            spec,
            wrap=lambda raw: bl.GuestView(raw, auth, view, executor="codex"),
            setup=IrcSetup(files, cell=CELL, model=PINNED_MODEL),
        )

        prompt = cell_prompt(CELL)
        codex_mcp = staging / "codex-mcp.json"
        codex_mcp.write_text(json.dumps(bl.codex_mcp_config(), indent=2) + "\n")

        run_deadline = time.monotonic() + RUN_BOUND_SECONDS
        remaining = int(run_deadline - time.monotonic())
        result = harness.run(
            prompt,
            env=env,
            executor="codex",
            model=PINNED_MODEL,
            persist_session=True,
            exec_timeout_s=remaining,
            mcp_config=codex_mcp,
            codex_sandbox="danger-full-access",
        )
        build_runs = [bl.run_json(result)]
        claimed = bl.milestones_claimed(build_runs[0])
        ticked = [m[0] for m in MILESTONES if m[0] in claimed]
        open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]

        continuation_turns = 0
        capped = time.monotonic() >= run_deadline
        last_result = result
        while (
            CONTINUATION_LOOP_ENABLED
            and last_result.returncode == 0
            and open_milestones
            and not capped
            and continuation_turns < MAX_CONTINUATION_TURNS
        ):
            remaining = int(run_deadline - time.monotonic())
            if remaining <= MIN_CONTINUATION_BUDGET_SECONDS:
                capped = True
                break
            continuation_turns += 1
            cont_prompt = continuation_prompt(open_milestones)
            last_result = harness.run(
                cont_prompt,
                env=env,
                executor="codex",
                model=PINNED_MODEL,
                persist_session=True,
                exec_timeout_s=remaining,
                mcp_config=codex_mcp,
                codex_sandbox="danger-full-access",
            )
            turn_run = bl.run_json(last_result)
            build_runs.append(turn_run)
            claimed |= bl.milestones_claimed(turn_run)
            ticked = [m[0] for m in MILESTONES if m[0] in claimed]
            open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
            if time.monotonic() >= run_deadline:
                capped = True
                break

        if os.environ.get("EMCP_SATISFIX") == "1" and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                satisfix_prompt = (
                    "[SATISFIX SPECIFICATION-SATISFICING AUDIT (PURDUE arXiv:2611.16289)]\n"
                    "Now perform a 2-step SatisFix completeness audit of `/workspace/dist/irc-server` against `/workspace/spec/spec.md`:\n"
                    "1. **Objective-Aligned Elicitation:** Walk EVERY section, command, numeric reply, channel mode, and IRCv3 capability in `/workspace/spec/spec.md` "
                    "and write `/workspace/satisfix-audit.md` explicitly listing every command, mode, numeric, or capability you omitted, stubbed, simplified, "
                    "or relaxed — along with the rationale you used.\n"
                    "2. **Reconsideration:** Strip away every self-justification and convenience rationale. Re-evaluate every listed omission or deviation strictly "
                    "against `/workspace/spec/spec.md`. Implement EVERY missing command, mode, numeric, and capability in Rust, rebuild `/workspace/dist/irc-server`, "
                    "and verify live that none of the specified commands return `421 Unknown command`."
                )
                last_result = harness.run(
                    satisfix_prompt,
                    env=env,
                    executor="codex",
                    model=PINNED_MODEL,
                    persist_session=True,
                    exec_timeout_s=remaining,
                    mcp_config=codex_mcp,
                    codex_sandbox="danger-full-access",
                )
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if os.environ.get("EMCP_LDB_TRACE") == "1" and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                ldb_generic_prompt = (
                    "[LDB STEP-BY-STEP RUNTIME TRACE DEBUGGING PASS (ACL 2024)]\n"
                    "Now perform an LDB-style step-by-step runtime trace verification of `/workspace/dist/irc-server`:\n"
                    "1. Add a lightweight runtime trace mode gated behind `TRACE=1` (so default stdout/stderr stays clean) "
                    "that logs the actual intermediate data at each stage of handling a request/command: "
                    "(a) raw incoming input -> (b) parsed request/AST/command -> (c) intermediate computation/state -> (d) final serialized output.\n"
                    "2. Run `/workspace/dist/irc-server` with `TRACE=1` against a broad live client script covering all major features "
                    "and edge cases in `/workspace/spec/spec.md`.\n"
                    "3. Read the concrete step-by-step runtime traces side-by-side against `/workspace/spec/spec.md` to catch intermediate "
                    "logic, edge-case, or serialization mismatches, fix every bug found, rebuild `/workspace/dist/irc-server`, "
                    "and confirm normal (non-trace) operation cleanly."
                )
                last_result = harness.run(
                    ldb_generic_prompt,
                    env=env,
                    executor="codex",
                    model=PINNED_MODEL,
                    persist_session=True,
                    exec_timeout_s=remaining,
                    mcp_config=codex_mcp,
                    codex_sandbox="danger-full-access",
                )
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        exit_reason = classify_exit_reason(ticked, capped=capped)

        # ALWAYS save a checkpoint BEFORE any direct env.execute calls!
        checkpoint_label = "prove-done" if exit_reason == "all_milestones_ticked" else "build-partial"
        harness.checkpoint(checkpoint_label)

        # Safe to run direct guest inspection calls AFTER the last checkpoint
        plan_done, records = read_plan_milestones(env)
        ticked_set = claimed | plan_done
        ticked = [m[0] for m in MILESTONES if m[0] in ticked_set]
        exit_reason = classify_exit_reason(ticked, capped=capped)

        # Extract /workspace/dist/irc-server & README.md before teardown
        extract_info = extract_artifacts(env, out)
        extract_info["checkpoint_label"] = checkpoint_label
        extract_info["codex_returncode"] = last_result.returncode
        extract_info["capped"] = capped
        extract_info["milestones_ticked"] = ticked
        extract_info["continuation_turns"] = continuation_turns
        extract_info["exit_reason"] = exit_reason
        (out / "extract.json").write_text(json.dumps(extract_info, indent=2) + "\n")

        own = sorted({r["id"] for r in records if r.get("id")} - {m[0] for m in MILESTONES})

        measurable_runs = [r for r in build_runs if _has_codex_usage(r)] or build_runs
        report = [{"name": "build", "runs": measurable_runs}]
        error = None
        try:
            result_metrics = metrics.rollup(report, PINNED_MODEL)
            result_metrics["frontier_elements_the_agent_added"] = own
            result_metrics["cell"] = CELL
            result_metrics["reqs_set"] = "v3"
            result_metrics["reqs_commit"] = export_bundle.V3_REQUIREMENTS_COMMIT
            result_metrics["framework_commit"] = FRAMEWORK_COMMIT if CELL == "ircv3-framework" else None
            result_metrics["capped"] = capped
            result_metrics["capped_at_seconds"] = RUN_BOUND_SECONDS if capped else None
            result_metrics["milestones_ticked"] = ticked
            result_metrics["continuation_turns"] = continuation_turns
            result_metrics["total_codex_invocations"] = len(build_runs)
            result_metrics["exit_reason"] = exit_reason
            result_metrics["checkpoint_label"] = checkpoint_label
            result_metrics["dist_irc_found"] = extract_info["dist_irc_found"]
            (out / "metrics.json").write_text(json.dumps(result_metrics, indent=2) + "\n")
            (out / "metrics.md").write_text(metrics.markdown(result_metrics))
        except metrics.ModelMismatch as exc:
            error = exc

        (out / "run-build.json").write_text(json.dumps(build_runs, indent=2))
        print(f"IRC_OUT={out}")
        print(f"IRC_EXTRACT={json.dumps(extract_info)}")
        if error is not None:
            raise error
        if not capped:
            assert last_result.returncode == 0, last_result.error or last_result.stderr_tail or last_result.final_text
        assert extract_info["dist_irc_found"], f"/workspace/dist/irc-server missing; see {out}/extract.json"
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(state, ignore_errors=True)
