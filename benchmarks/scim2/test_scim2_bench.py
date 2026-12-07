"""SCIM 2.0 Identity Server + MCP benchmark runner in SmolVM via Crucible + Codex.

Runs two Codex `gpt-6-luna` cells in parallel SmolVMs (one in `testvms.slice`, one in
`SMOLVM_SLICE=emcpbaselinevm.slice`), reusing the host-prebuild + SmolVM + Codex harness
pattern from `projects/efficient-mcp/baseline/test_baseline.py` and
`projects/efficient-mcp/benchmarks/conduit/test_conduit_bench.py`:

- `scim2-baseline`: Plain Rust (no framework), spec.md + v3 technical-requirements.md.
- `scim2-framework`: framework-v2 @ $FRAMEWORK_V2_COMMIT with cached host prebuild
  archive + /workspace/framework + /workspace/guides + the exact same spec.md and
  v3 technical-requirements.md.

Always saves a Crucible checkpoint (`prove-done` or `build-partial`) and extracts
`/workspace/dist/scim2-server` into `$SCIM2_OUT/dist/scim2-server` before teardown.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCIM2_DIR = Path(__file__).resolve().parent
SPEC_MD = SCIM2_DIR / "spec.md"
PROJECT = SCIM2_DIR.parents[1]  # projects/efficient-mcp
REPO_ROOT = PROJECT.parents[1]
VERIFIER_SCRIPT = PROJECT / "benchmarks" / "run_source_blind_verifier.py"
VERIFIER_TIMEOUT_SECONDS = 480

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
MAX_CONTINUATION_TURNS = 6
MIN_CONTINUATION_BUDGET_SECONDS = 120

CELLS = ("scim2-baseline", "scim2-framework")
CELL = os.environ.get("SCIM2_CELL", "scim2-baseline")
if CELL not in CELLS:
    raise ValueError(f"SCIM2_CELL must be one of {CELLS}, got {CELL!r}")

PINNED_MODEL = os.environ.get("CRUCIBLE_MODEL") or "gpt-6-luna"

_SCIM2_SPEC = (
    "/workspace/spec/spec.md is the behavioral specification of the SCIM 2.0 Identity Server + MCP application "
    "(RFC 7643 Core Schema, RFC 7644 Protocol, plus MCP tools on /mcp). "
    "The technical requirements are at /workspace/requirements/technical-requirements.md. "
)
_SCIM2_FRAMEWORK = (
    "Build it on the framework at /workspace/framework; "
    "its developer and tester guides are at /workspace/guides. "
)
_SCIM2_BUILD = (
    "Build the real application, in Rust, so that it delivers full SCIM 2.0 RFC 7643/7644 conformance "
    "and MCP User/Group tools as specified, meeting the technical requirements. "
)
_SCIM2_README = (
    "Document in /workspace/README.md how to build, start and configure the application "
    "(the command, its port and config), and keep it current. "
)
_SCIM2_DELIVER = (
    "Deliver the application as a built server executable at /workspace/dist/scim2-server (release build). "
    "Running `/workspace/dist/scim2-server` with no arguments must start it serving the SCIM 2.0 API under `/scim/v2` "
    "and MCP over Streamable HTTP at `/mcp` on `127.0.0.1:8765` by default. "
    "It must also honor `HOST`/`SCIM2_HOST` and `PORT`/`SCIM2_PORT` environment variables when set "
    "(e.g. `HOST=127.0.0.1 PORT=<port>`), so a conformance harness can bind it to an ephemeral port without extra arguments. "
    "Nothing else is needed to start it. "
)
_SCIM2_TICK = "Tick each milestone in Frontier as you finish it."
_SCIM2_EXEC_GATE = (
    "You MUST write and run a live-server black-box test script at `/workspace/tests/verify_live.py` "
    "(executable via `python3 /workspace/tests/verify_live.py`) that starts `/workspace/dist/scim2-server` "
    "on an ephemeral localhost port, sends at least 10 real HTTP requests covering every major spec area "
    "and edge case, asserts the expected responses, stops the server cleanly, and exits 0. "
    "Do NOT tick TESTS or PROVE until `python3 /workspace/tests/verify_live.py` passes cleanly against "
    "`/workspace/dist/scim2-server`. The harness will independently re-run `/workspace/tests/verify_live.py` "
    "to verify your TESTS and PROVE milestones."
)
_SCIM2_STAGED_SLICES = (
    "Execute in 3 strict vertical slices, proving each slice against the live running server BEFORE starting the next slice:\n"
    "- **Slice 1 (Protocol Kernel):** Implement and live-test the core request/response kernel first "
    "(for S3: SigV4 auth + XML error envelope + `x-amz-request-id`/`x-amz-id-2` + "
    "CreateBucket/PutObject/GetObject/HeadObject/DeleteObject/DeleteBucket; "
    "for SCIM 2.0: `/ServiceProviderConfig`, `/ResourceTypes`, `/Schemas` + shared RFC attribute-path resolver + "
    "Users/Groups CRUD + Error envelopes). Tick `SET-UP` and `TESTS` only after Slice 1 passes live tests.\n"
    "- **Slice 2 (Complex Workflows):** Implement and live-test advanced workflows "
    "(for S3: ListObjects/V2, CopyObject, byte ranges, conditionals, Tagging, full Multipart Upload; "
    "for SCIM 2.0: PATCH add/replace/remove, filters, `POST /.search`, enterprise-URN attributes/excludedAttributes, "
    "ETags, `/mcp` tools). Tick `IMPLEMENT` only after Slice 2 passes live tests.\n"
    "- **Slice 3 (Release Proof):** Build `/workspace/dist/scim2-server`, run your full live test suite against it, and tick `PROVE`."
)


_SCIM2_METAMORPHIC_GATE = (
    "You MUST write and run a stateful metamorphic & property-based verification suite at "
    "`/workspace/tests/verify_metamorphic.py` (executable via `python3 /workspace/tests/verify_metamorphic.py`) "
    "that starts `/workspace/dist/scim2-server` on an ephemeral localhost port and asserts at least 50 "
    "algebraic/metamorphic RFC 7643/7644 invariants across EVERY schema attribute and endpoint:\n"
    "1. Schema-driven discovery invariant: fetch `/scim/v2/Schemas` and `/scim/v2/ResourceTypes`, verify every "
    "declared attribute has valid RFC 7643 metadata (`name`, `type`, `multiValued`, `mutability`, `returned`, `uniqueness`) "
    "with no unknown extra top-level keys.\n"
    "2. Round-trip CRUD preservation invariant: for BOTH Users and Groups, `POST` then `GET`, and `PUT` replacement "
    "with EVERY mutable core attribute (including `externalId`, `displayName`, `name.*`, `emails`, `active`) AND "
    "enterprise extension (`urn:ietf:params:scim:schemas:extension:enterprise:2.0:User` + all 6 sub-attributes) "
    "must preserve every sent value identically.\n"
    "3. PATCH metamorphic invariants: for EVERY mutable core attribute AND every enterprise extension attribute/sub-attribute "
    "(both path-addressed and body-addressed), assert `PATCH add -> GET` adds it, `PATCH replace -> GET` updates it, "
    "and `PATCH remove -> GET` removes it (and rejects removing required attributes).\n"
    "4. Attribute-projection complementarity invariant: for `GET /Users/<id>?attributes=<A>` vs `?excludedAttributes=<A>` "
    "(including enterprise URN paths like `urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department`), "
    "assert `attributes` returns ONLY requested + `always`-returned attributes, and `excludedAttributes` omits `<A>`.\n"
    "5. Error & negative invariants: unknown URL, deleted resource, malformed filter, invalid PATCH path/op all return "
    "a valid SCIM Error JSON object with `schemas: [\"urn:ietf:params:scim:api:messages:2.0:Error\"]` and string `status`.\n"
    "Print `METAMORPHIC_CHECKS=<count>` (must be >= 50), stop the server cleanly, and exit 0. "
    "The harness will independently re-run `/workspace/tests/verify_metamorphic.py` to gate completion."
)
_SCIM2_PDR_DISTILL = (
    "A structured Parallel-Distill-Refine (PDR) synthesis from two prior independent build attempts is staged at "
    "`/workspace/spec/pdr-distillation.md`. Read `/workspace/spec/pdr-distillation.md` alongside `/workspace/spec/spec.md` "
    "before designing your architecture so you incorporate the proven patterns and avoid the subtle pitfalls identified across prior runs."
)
_SCIM2_ALPHACODIUM = (
    "[ALPHACODIUM FLOW ENGINEERING]\n"
    "Follow the AlphaCodium multi-stage flow strictly before and during implementation:\n"
    "1. **Problem Reflection:** Read `/workspace/spec/spec.md` and write `/workspace/reflection.md` listing the 10 trickiest "
    "RFC 7643/7644 & MCP edge cases (e.g., `/Schemas` exact structure, `405` on discovery endpoints, `PUT` preserving `externalId`, "
    "enterprise URN paths in `PATCH` and `attributes`/`excludedAttributes`, atomic `PATCH` rollback, malformed filter `400`, error envelopes).\n"
    "2. **Concrete Test Table:** Add a crisp input -> expected-output table in `/workspace/reflection.md` covering those 10 edge cases.\n"
    "3. **Iterative Code & Test:** Implement the Rust server, run live HTTP checks against your test table, and iterate until every row passes.\n"
    "4. **Enrich & Re-Verify:** Add 5 more corner cases to your live checks, fix any failures, and rebuild `/workspace/dist/scim2-server`."
)
_SCIM2_PROMPT_PLAN = (
    "[HARPER REED PROMPT-PLAN WORKFLOW]\n"
    "A granular, step-by-step implementation plan derived from `/workspace/spec/spec.md` is staged at "
    "`/workspace/spec/prompt_plan.md`. Read `/workspace/spec/prompt_plan.md` and execute its numbered steps in order, "
    "verifying each step's deliverable before moving to the next."
)
_SCIM2_PY_REF_CROSSCHECK = (
    "[PYTHON REFERENCE PROTOTYPE -> RUST CROSS-CHECK]\n"
    "Before writing Rust, build a clean, minimal in-memory Python reference server at `/workspace/ref_server.py` "
    "(~200-300 lines, stdlib `http.server`) implementing `/workspace/spec/spec.md` (discovery, Users/Groups CRUD, `PUT`, "
    "`PATCH` including enterprise URN paths, `attributes`/`excludedAttributes`, filters, `/.search`, error envelopes).\n"
    "Then build the real Rust server at `/workspace/dist/scim2-server` (including `/mcp` tools), start BOTH servers on separate "
    "ephemeral localhost ports, send at least 35 identical live HTTP requests to BOTH, diff their status codes and JSON payloads, "
    "resolve every disagreement against `/workspace/spec/spec.md`, fix the Rust server, rebuild `/workspace/dist/scim2-server`, "
    "and stop both servers cleanly."
)
_SCIM2_TDD_COEVOLVE = (
    "[TDD-AGENT DUAL-TRACK CO-EVOLUTION (OCT 2026)]\n"
    "Follow the TDD-Agent dual-track workflow:\n"
    "1. Before writing server implementation code, write an executable black-box test suite `/workspace/tests/tdd_spec.py` "
    "translating `/workspace/spec/spec.md` into concrete live HTTP & MCP assertions.\n"
    "2. Implement the Rust server and run `/workspace/tests/tdd_spec.py` against it.\n"
    "3. **Dual-Track Refinement:** Whenever a test fails or exposes an ambiguity, inspect BOTH the implementation AND "
    "`/workspace/tests/tdd_spec.py` against `/workspace/spec/spec.md` — fixing the server bug AND strengthening/correcting "
    "the test suite across at least 2 refinement rounds until both code and tests agree with `/workspace/spec/spec.md`."
)
_SCIM2_MAPCODER = (
    "[MAPCODER 4-STAGE PIPELINE (ACL 2024)]\n"
    "Execute strictly in MapCoder's 4 stages:\n"
    "1. **Retrieval:** Write `/workspace/stage1-retrieval.md` recalling canonical RFC 7643/7644 SCIM 2.0 & Streamable HTTP MCP patterns and pitfalls.\n"
    "2. **Planning:** Write `/workspace/stage2-plan.md` specifying exact Rust structs, router table, filter/PATCH AST, and error types.\n"
    "3. **Code Generation:** Implement the full Rust server following your plan and build `/workspace/dist/scim2-server`.\n"
    "4. **Debugging:** Run live HTTP + MCP requests against `/workspace/dist/scim2-server`, debug every discrepancy against `/workspace/spec/spec.md`, and rebuild."
)


def cell_prompt(
    cell: str,
    *,
    exec_gate: bool | None = None,
    staged_slices: bool | None = None,
    metamorphic_gate: bool | None = None,
    pdr_distill: bool | None = None,
    alphacodium: bool | None = None,
    prompt_plan: bool | None = None,
    py_ref_crosscheck: bool | None = None,
    tdd_coevolve: bool | None = None,
    mapcoder: bool | None = None,
) -> str:
    fw = _SCIM2_FRAMEWORK if cell == "scim2-framework" else ""
    prompt = _SCIM2_SPEC + fw + _SCIM2_BUILD + _SCIM2_README + _SCIM2_DELIVER + _SCIM2_TICK
    use_exec_gate = (os.environ.get("EMCP_EXEC_GATE") == "1") if exec_gate is None else exec_gate
    use_staged_slices = (os.environ.get("EMCP_STAGED_SLICES") == "1") if staged_slices is None else staged_slices
    use_metamorphic = (os.environ.get("EMCP_METAMORPHIC_GATE") == "1") if metamorphic_gate is None else metamorphic_gate
    use_pdr = bool(os.environ.get("EMCP_PDR_DISTILL_PATH")) if pdr_distill is None else pdr_distill
    use_alpha = (os.environ.get("EMCP_ALPHACODIUM") == "1") if alphacodium is None else alphacodium
    use_plan = bool(os.environ.get("EMCP_PROMPT_PLAN_PATH")) if prompt_plan is None else prompt_plan
    use_pyref = (os.environ.get("EMCP_PY_REF_CROSSCHECK") == "1") if py_ref_crosscheck is None else py_ref_crosscheck
    use_tdd = (os.environ.get("EMCP_TDD_COEVOLVE") == "1") if tdd_coevolve is None else tdd_coevolve
    use_mapcoder = (os.environ.get("EMCP_MAPCODER") == "1") if mapcoder is None else mapcoder
    if use_pdr:
        prompt += "\n\n" + _SCIM2_PDR_DISTILL
    if use_plan:
        prompt += "\n\n" + _SCIM2_PROMPT_PLAN
    if use_alpha:
        prompt += "\n\n" + _SCIM2_ALPHACODIUM
    if use_pyref:
        prompt += "\n\n" + _SCIM2_PY_REF_CROSSCHECK
    if use_tdd:
        prompt += "\n\n" + _SCIM2_TDD_COEVOLVE
    if use_mapcoder:
        prompt += "\n\n" + _SCIM2_MAPCODER
    if use_exec_gate:
        prompt += "\n\n" + _SCIM2_EXEC_GATE
    if use_metamorphic:
        prompt += "\n\n" + _SCIM2_METAMORPHIC_GATE
    if use_staged_slices:
        prompt += "\n\n" + _SCIM2_STAGED_SLICES
    return prompt


def scim2_boot_scripts(cell: str) -> tuple[str, str]:
    goal = (
        "Build the SCIM 2.0 Identity Server + MCP application from its specification"
        + (" on the framework" if cell == "scim2-framework" else "")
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
    if cell == "scim2-framework":
        root += bl.HOST_PREBUILD_ROOT_BOOT
        claude += bl.HOST_PREBUILD_BOOT_AS_CLAUDE
    else:
        claude += """mkdir -p "$HOME/.cargo"
printf '[build]\\njobs = 2\\n' > "$HOME/.cargo/config.toml"
"""
    root += bl.CODEX_BOOT
    return root, claude


def stage_scim2_files(root: Path, cell: str) -> dict:
    bundle_dir = root / "bundle"
    (bundle_dir / "spec").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SCIM2_DIR / "spec.md", bundle_dir / "spec/spec.md")
    pdr_path = os.environ.get("EMCP_PDR_DISTILL_PATH")
    if pdr_path:
        pdr_src = Path(pdr_path)
        if not pdr_src.is_file():
            raise FileNotFoundError(f"EMCP_PDR_DISTILL_PATH not found: {pdr_src}")
        shutil.copyfile(pdr_src, bundle_dir / "spec/pdr-distillation.md")
    prompt_plan_path = os.environ.get("EMCP_PROMPT_PLAN_PATH")
    if prompt_plan_path:
        plan_src = Path(prompt_plan_path)
        if not plan_src.is_file():
            raise FileNotFoundError(f"EMCP_PROMPT_PLAN_PATH not found: {plan_src}")
        shutil.copyfile(plan_src, bundle_dir / "spec/prompt_plan.md")
    agents_md_path = os.environ.get("EMCP_AGENTS_MD_PATH")
    if agents_md_path:
        agents_src = Path(agents_md_path)
        if not agents_src.is_file():
            raise FileNotFoundError(f"EMCP_AGENTS_MD_PATH not found: {agents_src}")
        shutil.copyfile(agents_src, bundle_dir / "AGENTS.md")

    export_bundle.export_requirements(bundle_dir, form="full", reqs_set="v3")

    members = ["spec", "requirements"]
    if cell == "scim2-framework":
        export_bundle.export_framework(bundle_dir, commit=FRAMEWORK_COMMIT)
        members.extend(["framework", "guides"])

    if os.environ.get("EMCP_AGENTS_MD_PATH"):
        # staged above into bundle_dir / "AGENTS.md"; ensure member is included once
        if "AGENTS.md" not in members:
            members.append("AGENTS.md")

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

    if cell == "scim2-framework":
        if not PREBUILT_ARCHIVE.is_file():
            raise FileNotFoundError(f"Cached host prebuild archive not found: {PREBUILT_ARCHIVE}")
        files["prebuilt"] = (PREBUILT_ARCHIVE, f"{STAGE_DIR}/prebuilt.tar.zst", 0o444)

    return files


class Scim2Setup:
    """Boot setup for a SCIM 2.0 benchmark SmolVM guest."""

    def __init__(self, files: dict, *, cell: str, model: str):
        self.files = files
        self.cell = cell
        self.model = model
        self.digests = {name: bl.sha256(path) for name, (path, _g, _m) in files.items()}

    def __repr__(self) -> str:
        named = " ".join(f"{k}={v[:16]}" for k, v in sorted(self.digests.items()))
        scripts = hashlib.sha256(
            ("".join(scim2_boot_scripts(self.cell)) + bl.TELEMETRY_PROBE).encode()
        ).hexdigest()[:16]
        return f"emcp-scim2-setup/1 cell={self.cell} scripts={scripts} model={self.model} executor=codex {named}"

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
        boot, boot_as_claude = scim2_boot_scripts(self.cell)
        run(["bash", "-c", boot])
        run(["bash", "-c", boot_as_claude], user=ACCOUNT["user"], timeout=1800)
        assert b"200" in probe.stdout


def prepared_image():
    from crucible.bundle import Bundle, load_image_specs
    from crucible.environments import images
    from crucible.environments.contracts import ImageSource, PreparedImage

    spec = load_image_specs(Bundle("efficient-mcp-scim2", ENV_TOML.parent, ENV_TOML))[IMAGE_PROFILE]
    identity = images._inspect(spec.tag)
    archive = images.archive_path(identity)
    assert archive.is_file(), f"Prepared image missing: crucible image {ENV_TOML} --env {IMAGE_PROFILE} --backend smolvm"
    images.verify_archive(archive, identity)
    return PreparedImage(identity, ImageSource("archive", str(archive)))


def output_dir(cell: str) -> Path:
    out = os.environ.get("SCIM2_OUT")
    path = Path(out) if out else Path(f"/tmp/scim2-bench/{cell}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def extract_artifacts(env, out: Path) -> dict:
    """Copy /workspace/dist/scim2-server (and README.md if present) out of the running guest."""
    from crucible.environments.contracts import ExecRequest

    machine = bl.raw_smolvm(env)
    info: dict = {"dist_scim2_found": False, "dist_scim2_path": None, "readme_found": False}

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
            ("test", "-f", "/workspace/dist/scim2-server"),
            user=ACCOUNT["user"],
            cwd=WORKSPACE,
            deadline=time.monotonic() + 30,
        )
    )
    if has_bin.returncode == 0:
        dist_dir = out / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        host_bin = dist_dir / "scim2-server"
        machine.backend._run("cp", f"{machine.name}:/workspace/dist/scim2-server", str(host_bin), timeout=180)
        host_bin.chmod(host_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        info["dist_scim2_found"] = True
        info["dist_scim2_path"] = str(host_bin)
        info["dist_scim2_bytes"] = host_bin.stat().st_size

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
        "Continue from your current workspace state to complete and verify the work described in "
        "/workspace/spec/spec.md and /workspace/requirements/technical-requirements.md, "
        "deliver /workspace/dist/scim2-server, and tick each milestone in Frontier as you finish it."
    )


def exec_gate_continuation_prompt(returncode: int, output_tail: str, script_path: str = "/workspace/tests/verify_live.py") -> str:
    """Concise continuation prompt refusing completion until the gate script passes."""
    detail = output_tail[-2000:] if output_tail else "(no output)"
    return (
        "Completion refused by the executable-proof gate: "
        f"`python3 {script_path}` exited with code {returncode}.\n"
        f"Failure output:\n```\n{detail}\n```\n"
        f"Fix `/workspace/dist/scim2-server` and/or `{script_path}` so that "
        f"`python3 {script_path}` starts `/workspace/dist/scim2-server` on an ephemeral localhost port, "
        "runs all required live HTTP checks, stops the server cleanly, and exits 0."
    )


def run_exec_gate(env, *, timeout_s: int = 120, script_path: str = "/workspace/tests/verify_live.py") -> tuple[bool, int, str]:
    """Run the gate script inside the guest and return (passed, returncode, output_tail)."""
    from crucible.environments.contracts import ExecRequest, ExecutionTimeout

    try:
        res = env.execute(
            ExecRequest(
                ("python3", script_path),
                user=ACCOUNT["user"],
                cwd=WORKSPACE,
                env={"HOME": ACCOUNT["home"]},
                deadline=time.monotonic() + timeout_s,
            )
        )
    except ExecutionTimeout:
        return False, -1, f"{script_path} timed out after {timeout_s}s"
    combined = (res.stdout + res.stderr).decode(errors="replace").strip()
    return res.returncode == 0, res.returncode, combined[-3000:]


def verifier_fix_prompt() -> str:
    """Concise, domain-agnostic prompt handing reproduced black-box defects back to the builder."""
    return (
        "An independent, source-blind black-box verifier tested `/workspace/dist/scim2-server` "
        "against `/workspace/spec/spec.md` and recorded concrete reproduced failures in "
        "`/workspace/verifier-report.md`. Read `/workspace/verifier-report.md`, fix every "
        "reproduced defect cleanly at its root cause, rebuild the release binary at "
        "`/workspace/dist/scim2-server`, and verify your fixes without introducing regressions."
    )


def run_post_build_verifier(
    env,
    out: Path,
    *,
    executor: str,
    model: str,
    timeout_s: int = VERIFIER_TIMEOUT_SECONDS,
) -> dict:
    """Extract /workspace/dist/scim2-server and run the host source-blind verifier against SPEC_MD."""
    from crucible.environments.contracts import ExecRequest

    info: dict = {
        "ran": True,
        "binary_found": False,
        "no_src_access": None,
        "defects_found": None,
        "wall_seconds": None,
        "report_found": False,
        "report_path": None,
    }
    has_bin = env.execute(
        ExecRequest(
            ("test", "-f", "/workspace/dist/scim2-server"),
            user=ACCOUNT["user"],
            cwd=WORKSPACE,
            deadline=time.monotonic() + 30,
        )
    )
    if has_bin.returncode != 0:
        return info

    info["binary_found"] = True
    pre_verify_dir = out / "dist-pre-verify"
    pre_verify_dir.mkdir(parents=True, exist_ok=True)
    pre_verify_bin = pre_verify_dir / "scim2-server"
    machine = bl.raw_smolvm(env)
    machine.backend._run("cp", f"{machine.name}:/workspace/dist/scim2-server", str(pre_verify_bin), timeout=180)
    pre_verify_bin.chmod(pre_verify_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    verifier_out = out / "verifier"
    subprocess.run(
        [
            sys.executable,
            str(VERIFIER_SCRIPT),
            "--spec",
            str(SPEC_MD),
            "--bin",
            str(pre_verify_bin),
            "--executor",
            executor,
            "--model",
            model,
            "--out-dir",
            str(verifier_out),
            "--timeout",
            str(timeout_s),
        ],
        check=False,
    )

    vm_path = verifier_out / "verifier-metrics.json"
    vr_path = verifier_out / "verifier-report.md"
    if vm_path.is_file():
        vm = json.loads(vm_path.read_text(encoding="utf-8"))
        info["no_src_access"] = vm.get("no_src_access")
        info["defects_found"] = vm.get("defect_count")
        info["wall_seconds"] = vm.get("wall_seconds")
        info["report_found"] = bool(vm.get("report_found"))
    if vr_path.is_file():
        info["report_path"] = vr_path
    return info


def classify_exit_reason(
    ticked: list[str],
    *,
    capped: bool,
    exec_gate_enabled: bool = False,
    exec_gate_passed: bool | None = None,
) -> str:
    """Classify the terminal outcome of the Codex build + continuation loop."""
    all_ids = [m[0] for m in MILESTONES]
    if ticked == all_ids:
        if exec_gate_enabled and exec_gate_passed is False:
            return "capped" if capped else "exec_gate_failed"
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


def test_scim2_cell(harness):
    assert os.environ.get("CRUCIBLE_MODEL") == PINNED_MODEL, f"SCIM2 cell runs on {PINNED_MODEL}"
    executor = os.environ.get("EXECUTOR", "codex")
    assert executor in ("codex", "claude"), f"SCIM2 cell requires EXECUTOR in ('codex', 'claude'), got {executor!r}"

    from crucible.claude_auth import oauth_token_auth
    from crucible.environments.contracts import LaunchSpec, Resources
    from crucible.environments.smolvm import SmolvmBackend

    out = output_dir(CELL)
    staging = Path(tempfile.mkdtemp(prefix=f"emcp-scim2-stage-{CELL}-", dir="/tmp"))
    state = Path(tempfile.mkdtemp(prefix="emcp-s2-", dir="/tmp"))  # short: smolvm socket path limit
    try:
        files = stage_scim2_files(staging, CELL)
        auth = (
            bl.codex_auth(uid=ACCOUNT["uid"], gid=ACCOUNT["gid"])
            if executor == "codex"
            else oauth_token_auth(uid=ACCOUNT["uid"], gid=ACCOUNT["gid"])
        )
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
            wrap=lambda raw: bl.GuestView(raw, auth, view, executor=executor),
            setup=Scim2Setup(files, cell=CELL, model=PINNED_MODEL),
        )

        exec_gate_enabled = os.environ.get("EMCP_EXEC_GATE") == "1"
        metamorphic_gate_enabled = os.environ.get("EMCP_METAMORPHIC_GATE") == "1"
        pdr_distill_enabled = bool(os.environ.get("EMCP_PDR_DISTILL_PATH"))
        agents_md_enabled = bool(os.environ.get("EMCP_AGENTS_MD_PATH"))
        ralph_reset_enabled = os.environ.get("EMCP_RALPH_RESET") == "1"
        coverup_loop_enabled = os.environ.get("EMCP_COVERUP_LOOP") == "1"
        mutgen_loop_enabled = os.environ.get("EMCP_MUTGEN_LOOP") == "1"
        cove_loop_enabled = os.environ.get("EMCP_COVE_LOOP") == "1"
        alphacodium_enabled = os.environ.get("EMCP_ALPHACODIUM") == "1"
        prompt_plan_enabled = bool(os.environ.get("EMCP_PROMPT_PLAN_PATH"))
        ldb_trace_enabled = os.environ.get("EMCP_LDB_TRACE") == "1"
        py_ref_crosscheck_enabled = os.environ.get("EMCP_PY_REF_CROSSCHECK") == "1"
        tdd_coevolve_enabled = os.environ.get("EMCP_TDD_COEVOLVE") == "1"
        mapcoder_enabled = os.environ.get("EMCP_MAPCODER") == "1"
        metagpt_sop_enabled = os.environ.get("EMCP_METAGPT_SOP") == "1"
        satisfix_enabled = os.environ.get("EMCP_SATISFIX") == "1"
        agentcoder_enabled = os.environ.get("EMCP_AGENTCODER") == "1"
        pgs_pbt_enabled = os.environ.get("EMCP_PGS_PBT") == "1"
        contracteval_enabled = os.environ.get("EMCP_CONTRACTEVAL") == "1"
        self_debug_enabled = os.environ.get("EMCP_SELF_DEBUG") == "1"
        tracecoder_enabled = os.environ.get("EMCP_TRACECODER") == "1"
        codex_verify_enabled = os.environ.get("EMCP_CODEX_VERIFY") == "1"
        trails_enabled = os.environ.get("EMCP_TRAILS") == "1"
        psm_mbt_enabled = os.environ.get("EMCP_PSM_MBT") == "1"
        reflexion_enabled = os.environ.get("EMCP_REFLEXION") == "1"
        staged_slices_enabled = os.environ.get("EMCP_STAGED_SLICES") == "1"
        verifier_loop_enabled = os.environ.get("EMCP_VERIFIER_LOOP") == "1"
        verifier_executor: str | None = (
            (os.environ.get("EMCP_VERIFIER_EXECUTOR") or "codex") if verifier_loop_enabled else None
        )
        verifier_model: str | None = (
            (os.environ.get("EMCP_VERIFIER_MODEL") or "gpt-6-luna") if verifier_loop_enabled else None
        )
        if verifier_loop_enabled:
            assert verifier_executor in ("codex", "claude"), (
                f"EMCP_VERIFIER_EXECUTOR must be 'codex' or 'claude', got {verifier_executor!r}"
            )
        treatment = os.environ.get("EMCP_TREATMENT", "control")

        prompt = cell_prompt(
            CELL,
            exec_gate=exec_gate_enabled,
            staged_slices=staged_slices_enabled,
            metamorphic_gate=metamorphic_gate_enabled,
            pdr_distill=pdr_distill_enabled,
            alphacodium=alphacodium_enabled,
            prompt_plan=prompt_plan_enabled,
            py_ref_crosscheck=py_ref_crosscheck_enabled,
            tdd_coevolve=tdd_coevolve_enabled,
            mapcoder=mapcoder_enabled,
        )
        active_gate_script = (
            "/workspace/tests/verify_metamorphic.py"
            if metamorphic_gate_enabled
            else ("/workspace/tests/verify_live.py" if exec_gate_enabled else None)
        )
        codex_mcp = staging / "codex-mcp.json"
        codex_mcp.write_text(json.dumps(bl.codex_mcp_config(), indent=2) + "\n")

        def _run_agent(agent_prompt: str, timeout_s: int):
            if executor == "codex":
                return harness.run(
                    agent_prompt,
                    env=env,
                    executor="codex",
                    model=PINNED_MODEL,
                    persist_session=True,
                    exec_timeout_s=timeout_s,
                    mcp_config=codex_mcp,
                    codex_sandbox="danger-full-access",
                )
            return harness.run(
                agent_prompt,
                env=env,
                model=PINNED_MODEL,
                max_turns=None,
                budget_usd=bl.BUDGET_USD,
                persist_session=True,
                exec_timeout_s=timeout_s,
            )

        run_deadline = time.monotonic() + RUN_BOUND_SECONDS
        remaining = int(run_deadline - time.monotonic())
        if ralph_reset_enabled:
            ralph_prompts = [
                (
                    prompt
                    + "\n\n[RALPH / ANTHROPIC HARNESS — SESSION 1 OF 3 (INITIALIZER + KERNEL)]\n"
                    "You are Session 1 in a 3-session fresh-context build loop. Do ONLY Slice 1 now:\n"
                    "1. Initialize git in `/workspace` (`git init`) and create `/workspace/feature_list.json` "
                    "listing all SCIM 2.0 + MCP features from `/workspace/spec/spec.md` with `passes: false`.\n"
                    "2. Implement & live-test Slice 1 (Discovery `/ServiceProviderConfig`, `/ResourceTypes`, `/Schemas`, "
                    "Users/Groups CRUD, `PUT` replacement, SCIM Error envelopes).\n"
                    "3. Update `feature_list.json`, write `/workspace/progress.txt` summarizing architecture + next steps, "
                    "commit everything to git, tick `UNDERSTAND` and `SET-UP` in Frontier, and STOP cleanly so Session 2 can start fresh."
                ),
                (
                    "[RALPH / ANTHROPIC HARNESS — SESSION 2 OF 3 (FRESH CONTEXT — ADVANCED SCIM)]\n"
                    "You are starting with a FRESH context window. Read `/workspace/progress.txt`, "
                    "`/workspace/feature_list.json`, `git log -n 5`, and `/workspace/spec/spec.md`.\n"
                    "Implement & live-test Slice 2: `PATCH` add/replace/remove (including enterprise URN paths & sub-attributes, "
                    "atomicity, required-attribute checks), `attributes`/`excludedAttributes` (including enterprise URN paths), "
                    "filters, sorting/pagination, `POST /.search`, and ETags.\n"
                    "Update `feature_list.json` and `/workspace/progress.txt`, commit to git, tick `TESTS` and `IMPLEMENT` "
                    "in Frontier, and STOP cleanly so Session 3 can start fresh."
                ),
                (
                    "[RALPH / ANTHROPIC HARNESS — SESSION 3 OF 3 (FRESH CONTEXT — MCP + RELEASE PROOF)]\n"
                    "You are starting with a FRESH context window. Read `/workspace/progress.txt`, "
                    "`/workspace/feature_list.json`, `git log -n 5`, and `/workspace/spec/spec.md`.\n"
                    "Implement `/mcp` Streamable HTTP tools (all 10 SCIM User/Group tools), build the release binary at "
                    "`/workspace/dist/scim2-server`, run end-to-end live verification across ALL features in `feature_list.json`, "
                    "update `/workspace/README.md` & `/workspace/progress.txt`, commit to git, and tick `PROVE` "
                    "(plus any other open Frontier milestones)."
                ),
            ]
            build_runs = []
            claimed = set()
            last_result = None
            for idx, r_prompt in enumerate(ralph_prompts):
                if idx > 0:
                    harness.reset_session()
                remaining = int(run_deadline - time.monotonic())
                if remaining <= MIN_CONTINUATION_BUDGET_SECONDS:
                    break
                last_result = _run_agent(r_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
            assert last_result is not None
            result = last_result
        elif metagpt_sop_enabled:
            sop_prompts = [
                (
                    "[METAGPT ROLE 1 OF 3 — ARCHITECT (FRESH CONTEXT)]\n"
                    "You are the Software Architect. Read `/workspace/spec/spec.md` and `/workspace/requirements/technical-requirements.md`. "
                    "Do NOT write implementation code. Produce a crisp, complete architecture & API contract document at `/workspace/design.md` "
                    "covering exact data models, HTTP routes & status codes, error envelopes, PATCH/filter/projection rules, and MCP tool schemas. "
                    "Tick `UNDERSTAND` in Frontier and STOP cleanly."
                ),
                (
                    prompt
                    + "\n\n[METAGPT ROLE 2 OF 3 — ENGINEER (FRESH CONTEXT)]\n"
                    "You are the Software Engineer starting in a fresh session. Read `/workspace/design.md`, `/workspace/spec/spec.md`, and "
                    "`/workspace/requirements/technical-requirements.md`. Implement the full Rust server, build `/workspace/dist/scim2-server`, "
                    "write `/workspace/README.md`, tick `SET-UP`, `TESTS`, and `IMPLEMENT` in Frontier, and STOP cleanly for QA."
                ),
                (
                    "[METAGPT ROLE 3 OF 3 — QA ENGINEER + FIX (FRESH CONTEXT)]\n"
                    "You are the QA Engineer starting in a fresh session. Read `/workspace/spec/spec.md`, start `/workspace/dist/scim2-server` "
                    "on an ephemeral port, run thorough live HTTP & MCP tests covering every section of `/workspace/spec/spec.md`, record "
                    "reproduced failures in `/workspace/qa-report.md`, fix every reproduced defect in Rust, rebuild `/workspace/dist/scim2-server`, "
                    "re-verify, and tick `PROVE` (and any remaining Frontier milestones)."
                ),
            ]
            build_runs = []
            claimed = set()
            last_result = None
            for idx, s_prompt in enumerate(sop_prompts):
                if idx > 0:
                    harness.reset_session()
                remaining = int(run_deadline - time.monotonic())
                if remaining <= MIN_CONTINUATION_BUDGET_SECONDS:
                    break
                last_result = _run_agent(s_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
            assert last_result is not None
            result = last_result
        else:
            result = _run_agent(prompt, remaining)
            build_runs = [bl.run_json(result)]
            claimed = bl.milestones_claimed(build_runs[0])
        ticked = [m[0] for m in MILESTONES if m[0] in claimed]
        open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]

        exec_gate_ran = False
        exec_gate_passed: bool | None = None
        exec_gate_returncode: int | None = None
        exec_gate_output_tail: str | None = None

        continuation_turns = 0
        capped = time.monotonic() >= run_deadline
        last_result = result
        while (
            CONTINUATION_LOOP_ENABLED
            and last_result.returncode == 0
            and not capped
        ):
            exec_gate_failure_prompt = None
            if not open_milestones:
                if active_gate_script is None:
                    break
                remaining = int(run_deadline - time.monotonic())
                gate_timeout = min(120, max(15, remaining)) if remaining > 0 else 15
                exec_gate_passed, exec_gate_returncode, exec_gate_output_tail = run_exec_gate(
                    env, timeout_s=gate_timeout, script_path=active_gate_script
                )
                exec_gate_ran = True
                if exec_gate_passed:
                    break
                exec_gate_failure_prompt = exec_gate_continuation_prompt(
                    exec_gate_returncode, exec_gate_output_tail, script_path=active_gate_script
                )

            if continuation_turns >= MAX_CONTINUATION_TURNS:
                break
            remaining = int(run_deadline - time.monotonic())
            if remaining <= MIN_CONTINUATION_BUDGET_SECONDS:
                capped = True
                break
            continuation_turns += 1
            cont_prompt = exec_gate_failure_prompt or continuation_prompt(open_milestones)
            last_result = _run_agent(cont_prompt, remaining)
            turn_run = bl.run_json(last_result)
            build_runs.append(turn_run)
            claimed |= bl.milestones_claimed(turn_run)
            ticked = [m[0] for m in MILESTONES if m[0] in claimed]
            open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
            if time.monotonic() >= run_deadline:
                capped = True
                break

        if coverup_loop_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                coverup_prompt = (
                    "[COVERUP COVERAGE-GUIDED HARDENING PASS]\n"
                    "Now perform a CoverUp-style objective code-coverage hardening pass on your Rust SCIM 2.0 + MCP server:\n"
                    "1. Measure line/branch coverage of your handlers (using `RUSTFLAGS='-C instrument-coverage'` + "
                    "`llvm-profdata`/`llvm-cov` if available, or by instrumenting/auditing every `match` arm, error branch, "
                    "filter operator, `PATCH` op, `attributes`/`excludedAttributes` branch, and `/mcp` tool handler against `/workspace/spec/spec.md`).\n"
                    "2. Identify every uncovered or lightly-tested branch and write targeted live/integration tests exercising each one.\n"
                    "3. Fix every bug or spec gap exposed by covering those branches, rebuild the release binary at `/workspace/dist/scim2-server`, "
                    "and verify all tests pass cleanly."
                )
                last_result = _run_agent(coverup_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if mutgen_loop_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                mutgen_prompt = (
                    "[META ACH / MUTGEN MUTATION-GUIDED HARDENING PASS]\n"
                    "Now perform a Meta ACH / MutGen mutation-testing hardening pass on your Rust SCIM 2.0 + MCP server:\n"
                    "1. Save a clean backup/commit of your working source first.\n"
                    "2. Design and test at least 10 concrete semantic mutants in your Rust handlers (e.g., dropping `externalId` on `PUT`, "
                    "returning non-SCIM error JSON, breaking enterprise URN path parsing on `PATCH` and `attributes`, disabling atomic `PATCH` rollback, "
                    "allowing removal of required attributes, breaking filter `pr`/`co`/malformed-filter 400, dropping `If-Match` 412, dropping `/mcp` tools).\n"
                    "3. For each mutant, verify whether your test suite kills it; whenever a mutant SURVIVES, strengthen your test suite "
                    "(and fix any real spec bugs you discover in your implementation!) until all non-equivalent mutants are killed.\n"
                    "4. Restore the clean, un-mutated (fixed) source code, rebuild the release binary at `/workspace/dist/scim2-server`, "
                    "and confirm all tests pass cleanly."
                )
                last_result = _run_agent(mutgen_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if cove_loop_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                cove_prompt = (
                    "[CHAIN-OF-VERIFICATION (CoVe) PASS]\n"
                    "Now perform a Chain-of-Verification audit of `/workspace/dist/scim2-server` against `/workspace/spec/spec.md`:\n"
                    "1. Write `/workspace/cove_questions.md` with at least 25 specific, independent yes/no compliance questions "
                    "covering EVERY section of `/workspace/spec/spec.md` (discovery endpoints + 405 on invalid methods, `/Schemas` "
                    "exact RFC 7643 structure, Users/Groups CRUD + `PUT` preserving `externalId` & enterprise extensions, `PATCH` "
                    "add/replace/remove on core + enterprise URN paths + atomicity + required-attr rejection, `attributes`/`excludedAttributes` "
                    "with enterprise URNs, filters & malformed-filter 400, `POST /.search`, ETags, unknown-route 404 SCIM Error, and `/mcp` 10 tools).\n"
                    "2. Start `/workspace/dist/scim2-server` on an ephemeral port and answer EVERY question independently using live HTTP requests.\n"
                    "3. For every 'NO' answer, fix the root cause in Rust, rebuild `/workspace/dist/scim2-server`, re-verify until every question is 'YES', and stop the server cleanly."
                )
                last_result = _run_agent(cove_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if satisfix_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                satisfix_prompt = (
                    "[SATISFIX SPECIFICATION-SATISFICING AUDIT (PURDUE arXiv:2611.16289)]\n"
                    "Now perform a 2-step SatisFix audit of `/workspace/dist/scim2-server` against `/workspace/spec/spec.md`:\n"
                    "1. **Objective-Aligned Elicitation:** Walk EVERY section of `/workspace/spec/spec.md` and write `/workspace/satisfix-audit.md` "
                    "explicitly listing every requirement, endpoint, HTTP status code, filter/PATCH/projection rule, schema field, or MCP tool "
                    "where you took a shortcut, simplified behavior, deferred an edge case, or omitted a requirement — along with the rationale you used.\n"
                    "2. **Reconsideration:** Strip away every self-justification and convenience rationale. Re-evaluate every listed deviation strictly "
                    "against `/workspace/spec/spec.md`. Implement every missing or weakened requirement in Rust, rebuild `/workspace/dist/scim2-server`, "
                    "and verify every fixed item with live requests."
                )
                last_result = _run_agent(satisfix_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if agentcoder_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                harness.reset_session()
                designer_prompt = (
                    "[AGENTCODER — ISOLATED SPEC-ONLY TEST DESIGNER (FRESH CONTEXT)]\n"
                    "You are the independent Test Designer agent. STRICT RULE: Read ONLY `/workspace/spec/spec.md` — "
                    "do NOT read any Rust source files under `/workspace/src` or `/workspace/Cargo.toml`.\n"
                    "1. Write an executable black-box Python test suite `/workspace/tests/agentcoder_blind_suite.py` covering all requirements "
                    "and edge cases in `/workspace/spec/spec.md` (discovery, schemas, CRUD, PUT, PATCH, filters, projection, pagination, /.search, "
                    "ETags, error envelopes, and all 10 /mcp tools).\n"
                    "2. Start `/workspace/dist/scim2-server` on an ephemeral port, execute `/workspace/tests/agentcoder_blind_suite.py` against it, "
                    "stop the server cleanly, and save a concise failure report (test name, HTTP request, expected vs actual response) to "
                    "`/workspace/tests/agentcoder_failures.txt`. Do NOT edit the Rust source code."
                )
                last_result = _run_agent(designer_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                if time.monotonic() >= run_deadline:
                    capped = True
            if not capped:
                remaining = int(run_deadline - time.monotonic())
                if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                    harness.reset_session()
                    fix_prompt = (
                        "[AGENTCODER — PROGRAMMER FIX PASS (FRESH CONTEXT)]\n"
                        "Read `/workspace/tests/agentcoder_failures.txt` and `/workspace/spec/spec.md`.\n"
                        "For every failing test that reflects a real spec violation in the Rust server, fix the root cause in `/workspace/src`, "
                        "rebuild `/workspace/dist/scim2-server`, re-run `/workspace/tests/agentcoder_blind_suite.py` against the rebuilt binary "
                        "until all valid spec tests pass, and stop the server cleanly."
                    )
                    last_result = _run_agent(fix_prompt, remaining)
                    turn_run = bl.run_json(last_result)
                    build_runs.append(turn_run)
                    claimed |= bl.milestones_claimed(turn_run)
                    ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                    open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                    if time.monotonic() >= run_deadline:
                        capped = True

        if pgs_pbt_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                harness.reset_session()
                pbt_prompt = (
                    "[PROPERTY-GENERATED SOLVER (PGS) — SEPARATE PBT TESTER (FRESH CONTEXT)]\n"
                    "You are the independent Property-Based Testing (PBT) agent. STRICT RULE: Read ONLY `/workspace/spec/spec.md` — "
                    "do NOT read any Rust source files under `/workspace/src`.\n"
                    "1. Write a Python Property-Based Testing script `/workspace/tests/pgs_pbt.py` that defines high-level algebraic/protocol invariants "
                    "and randomized input generators with shrinking (CRUD create->get->put->delete roundtrip invariants, filter soundness & subset invariants, "
                    "pagination completeness/disjointness invariants, PATCH add/replace/remove idempotency & atomicity invariants, ETag/If-Match invariants, "
                    "and MCP <-> SCIM state equivalence invariants).\n"
                    "2. Start `/workspace/dist/scim2-server` on an ephemeral port, run `/workspace/tests/pgs_pbt.py` across >= 100 generated cases per property, "
                    "shrink any failing input to its minimal counterexample, stop the server cleanly, and write ONLY the violated properties and minimal shrunk "
                    "counterexamples to `/workspace/tests/pgs_counterexamples.md`. Do NOT edit Rust source."
                )
                last_result = _run_agent(pbt_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                if time.monotonic() >= run_deadline:
                    capped = True
            if not capped:
                remaining = int(run_deadline - time.monotonic())
                if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                    harness.reset_session()
                    pbt_fix_prompt = (
                        "[PROPERTY-GENERATED SOLVER (PGS) — GENERATOR FIX PASS (FRESH CONTEXT)]\n"
                        "Read `/workspace/tests/pgs_counterexamples.md` and `/workspace/spec/spec.md`.\n"
                        "Fix every violated invariant in the Rust server, rebuild `/workspace/dist/scim2-server`, re-run `/workspace/tests/pgs_pbt.py` "
                        "to confirm all properties hold cleanly, and stop the server."
                    )
                    last_result = _run_agent(pbt_fix_prompt, remaining)
                    turn_run = bl.run_json(last_result)
                    build_runs.append(turn_run)
                    claimed |= bl.milestones_claimed(turn_run)
                    ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                    open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                    if time.monotonic() >= run_deadline:
                        capped = True

        if contracteval_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                contract_prompt = (
                    "[CONTRACTEVAL / PACT — PRECONDITION & NEGATIVE-INPUT CONTRACT PASS (ACL/ICLR 2026)]\n"
                    "Now perform a ContractEval precondition and negative-input audit of `/workspace/dist/scim2-server` against `/workspace/spec/spec.md`:\n"
                    "1. Enumerate EVERY precondition, validation rule, disallowed mutation, invalid method, and error contract in `/workspace/spec/spec.md` "
                    "(exact HTTP status 400/404/405/409/412/415, exact `urn:ietf:params:scim:api:messages:2.0:Error` envelope, `scimType` values, "
                    "malformed filters, invalid PATCH ops/paths, mutating readOnly/immutable attributes, duplicate unique `userName`, missing required fields, "
                    "boundary/negative pagination, unknown routes, and invalid MCP arguments).\n"
                    "2. Run a live negative-input probe script testing EVERY contract against `/workspace/dist/scim2-server`.\n"
                    "3. Fix every violated precondition or malformed error response in Rust, rebuild `/workspace/dist/scim2-server`, and re-verify cleanly."
                )
                last_result = _run_agent(contract_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if self_debug_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                self_debug_prompt = (
                    "[SELF-DEBUGGING — STATIC LINE-BY-LINE CODE EXPLANATION PASS (ICLR 2024)]\n"
                    "Now perform a static Self-Debugging ('rubber-ducking') audit of your Rust server against `/workspace/spec/spec.md`:\n"
                    "1. Do NOT add runtime trace logging or `TRACE=1` instrumentation. Instead, read through your Rust source code line-by-line "
                    "for every handler (discovery, `/Schemas`, Users/Groups CRUD, `PUT`, `PATCH`, filter parser/evaluator, attribute projection, "
                    "`POST /.search`, ETags, error envelopes, and `/mcp` tools) and explain in `/workspace/self_debug_walkthrough.md` what each code path "
                    "actually does on tricky inputs compared to `/workspace/spec/spec.md`.\n"
                    "2. For every discrepancy or logic bug uncovered by your static line-by-line explanation, fix the Rust code, rebuild "
                    "`/workspace/dist/scim2-server`, and confirm it builds and starts cleanly."
                )
                last_result = _run_agent(self_debug_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if tracecoder_enabled and not capped:
            for tc_round in (1, 2):
                remaining = int(run_deadline - time.monotonic())
                if remaining < MIN_CONTINUATION_BUDGET_SECONDS:
                    break
                tc_prompt = (
                    f"[TRACECODER — ITERATIVE TRACE-DRIVEN CAUSAL DEBUGGING ROUND {tc_round} OF 2 (FEB 2026)]\n"
                    "Perform a TraceCoder causal trace-debugging pass on `/workspace/dist/scim2-server`:\n"
                    "1. Ensure `SCIM2_TRACE=1` emits fine-grained intermediate runtime traces (raw request -> parsed filter/PATCH/projection AST -> "
                    "pre/post resource state -> serialized HTTP response), keeping default stdout/stderr clean when unset.\n"
                    "2. Run `/workspace/dist/scim2-server` with `SCIM2_TRACE=1` against a broad live test script covering ALL spec areas "
                    "(discovery + 405, `/Schemas` RFC 7643 fields, CRUD, `PUT`, `PATCH` core + enterprise URN + invalid paths + atomicity, "
                    "`attributes`/`excludedAttributes` with enterprise URNs, filters + malformed filter 400, `/.search`, ETags, errors, `/mcp` 10 tools).\n"
                    "3. Perform causal root-cause analysis on every mismatch between traces and `/workspace/spec/spec.md`. "
                    "Append concise root causes and durable rules to `/workspace/tracecoder_lessons.md` (and consult prior lessons so you never regress them).\n"
                    "4. Fix every root cause in Rust, rebuild `/workspace/dist/scim2-server`, and verify non-trace operation cleanly."
                )
                last_result = _run_agent(tc_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True
                    break

        if codex_verify_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                harness.reset_session()
                cv_prompt = (
                    "[CODEX-VERIFY — 4 ORTHOGONAL SPECIALIST VERIFICATION LENSES (arXiv:2511.16708)]\n"
                    "You are a 4-lens verification panel auditing `/workspace/dist/scim2-server` live against `/workspace/spec/spec.md`.\n"
                    "Run FOUR strictly separate, non-overlapping live probe suites (each in its own section of `/workspace/codex_verify_report.md`):\n"
                    "- **Lens 1 (Discovery & Schema Structure):** `/ServiceProviderConfig`, `/ResourceTypes`, `/Schemas` exact RFC 7643 attributes/mutability/subAttributes, 405 on invalid methods.\n"
                    "- **Lens 2 (State Mutations & PATCH/ETag):** Users/Groups CRUD, `PUT` preserving `externalId` & enterprise extensions, `PATCH` add/replace/remove on core + enterprise URN paths + atomicity + required attrs, `If-Match`/`If-None-Match` ETags.\n"
                    "- **Lens 3 (Query, Filter & Projection):** All filter operators + precedence + malformed-filter 400, `attributes`/`excludedAttributes` with enterprise URNs, sorting, pagination, `POST /.search`.\n"
                    "- **Lens 4 (Preconditions, Errors & MCP):** Exact `400`/`404`/`409`/`412`/`415` SCIM Error envelopes + `scimType`, readOnly/immutable checks, unknown routes, and all 10 `/mcp` tools.\n"
                    "Record every concrete failing HTTP/MCP request and expected vs actual output in `/workspace/codex_verify_report.md`. Do NOT edit Rust source."
                )
                last_result = _run_agent(cv_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                if time.monotonic() >= run_deadline:
                    capped = True
            if not capped:
                remaining = int(run_deadline - time.monotonic())
                if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                    harness.reset_session()
                    cv_fix = (
                        "[CODEX-VERIFY — UNIFIED FIX PASS (FRESH CONTEXT)]\n"
                        "Read `/workspace/codex_verify_report.md` and `/workspace/spec/spec.md`. "
                        "Fix every real spec defect reported across all 4 lenses in Rust, rebuild `/workspace/dist/scim2-server`, "
                        "re-verify all 4 lenses live, and stop the server cleanly."
                    )
                    last_result = _run_agent(cv_fix, remaining)
                    turn_run = bl.run_json(last_result)
                    build_runs.append(turn_run)
                    claimed |= bl.milestones_claimed(turn_run)
                    ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                    open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                    if time.monotonic() >= run_deadline:
                        capped = True

        if trails_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                harness.reset_session()
                trails_prompt = (
                    "[TRAILS — SPEC-ONLY CATEGORY-PARTITIONING CONFORMANCE (MAY 2026)]\n"
                    "STRICT RULE: Read ONLY `/workspace/spec/spec.md` — do NOT read Rust source under `/workspace/src`.\n"
                    "1. Apply systematic **category partitioning** to every endpoint and parameter in `/workspace/spec/spec.md`: "
                    "partition each input domain into equivalence classes (valid minimal, valid full+enterprise, boundary, malformed/invalid, missing required).\n"
                    "2. Write and run `/workspace/tests/trails_partitions.py` executing the partitioned input matrix against live `/workspace/dist/scim2-server`.\n"
                    "3. Judge every input-output pair strictly against `/workspace/spec/spec.md`, stop the server cleanly, and save all mismatches to "
                    "`/workspace/tests/trails_mismatches.md`. Do NOT edit Rust source."
                )
                last_result = _run_agent(trails_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                if time.monotonic() >= run_deadline:
                    capped = True
            if not capped:
                remaining = int(run_deadline - time.monotonic())
                if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                    harness.reset_session()
                    trails_fix = (
                        "[TRAILS — FIX PASS (FRESH CONTEXT)]\n"
                        "Read `/workspace/tests/trails_mismatches.md` and `/workspace/spec/spec.md`. "
                        "Fix every real spec mismatch in Rust, rebuild `/workspace/dist/scim2-server`, re-run `/workspace/tests/trails_partitions.py` "
                        "to confirm conformance, and stop the server cleanly."
                    )
                    last_result = _run_agent(trails_fix, remaining)
                    turn_run = bl.run_json(last_result)
                    build_runs.append(turn_run)
                    claimed |= bl.milestones_claimed(turn_run)
                    ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                    open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                    if time.monotonic() >= run_deadline:
                        capped = True

        if psm_mbt_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                psm_prompt = (
                    "[PSM / MODEL-BASED PROTOCOL STATE-MACHINE CONFORMANCE (PSMBENCH / IETF ANRW)]\n"
                    "Now perform a Protocol State-Machine (PSM) conformance audit of `/workspace/dist/scim2-server` against `/workspace/spec/spec.md`:\n"
                    "1. Write `/workspace/psm_model.md` extracting the explicit finite-state transition graph for Users, Groups, Group memberships, ETags, "
                    "and MCP sessions (every valid transition AND every forbidden transition, e.g., duplicate create, PUT/PATCH/GET after DELETE, "
                    "stale If-Match after mutation, removing required attr, adding/removing group members + User.groups back-reference consistency).\n"
                    "2. Write and run a stateful model-based test script exercising multi-step valid AND forbidden transition sequences against live `/workspace/dist/scim2-server`.\n"
                    "3. Fix every state or transition violation in Rust, rebuild `/workspace/dist/scim2-server`, and re-verify cleanly."
                )
                last_result = _run_agent(psm_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        if reflexion_enabled and not capped:
            for ref_round in (1, 2):
                remaining = int(run_deadline - time.monotonic())
                if remaining < MIN_CONTINUATION_BUDGET_SECONDS:
                    break
                ref_prompt = (
                    f"[REFLEXION — EPISODIC VERBAL SELF-REFLECTION ROUND {ref_round} OF 2 (NEURIPS 2023)]\n"
                    "Perform a Reflexion test-reflect-repair cycle on `/workspace/dist/scim2-server`:\n"
                    "1. Consult `/workspace/reflexion_memory.md` (if it exists) and run a thorough live HTTP + MCP test suite against `/workspace/dist/scim2-server` "
                    "checking every requirement in `/workspace/spec/spec.md`.\n"
                    "2. Before editing any code, append a concise verbal self-reflection to `/workspace/reflexion_memory.md` diagnosing: "
                    "(a) what failed, (b) what wrong assumption caused it, and (c) what explicit rule you must follow so you do not repeat or regress it.\n"
                    "3. Fix every bug in Rust following your reflection rules, rebuild `/workspace/dist/scim2-server`, and confirm the tests pass cleanly."
                )
                last_result = _run_agent(ref_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True
                    break

        if ldb_trace_enabled and not capped:
            remaining = int(run_deadline - time.monotonic())
            if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                ldb_prompt = (
                    "[LDB STEP-BY-STEP RUNTIME TRACE DEBUGGING PASS (ACL 2024)]\n"
                    "Now perform an LDB-style block-by-block runtime trace verification of your Rust SCIM 2.0 + MCP server:\n"
                    "1. Instrument your core request pipeline (gated behind `SCIM2_TRACE=1` env var so default stdout/stderr stays clean) "
                    "to emit step-by-step intermediate state traces: (a) raw method/path/query/body -> (b) parsed filter/PATCH/attributes AST -> "
                    "(c) pre- vs post-mutation resource JSON -> (d) projected/serialized HTTP response.\n"
                    "2. Run `/workspace/dist/scim2-server` with `SCIM2_TRACE=1` against a comprehensive live request script covering discovery, "
                    "CRUD, `PUT`, `PATCH` (core + enterprise URN + invalid path), `attributes`/`excludedAttributes`, filters, `/.search`, errors, and `/mcp`.\n"
                    "3. Inspect the step-by-step intermediate traces against `/workspace/spec/spec.md` to spot any intermediate logic or serialization bugs, "
                    "fix every bug found, rebuild the release binary at `/workspace/dist/scim2-server`, and verify default (non-trace) behavior cleanly."
                )
                last_result = _run_agent(ldb_prompt, remaining)
                turn_run = bl.run_json(last_result)
                build_runs.append(turn_run)
                claimed |= bl.milestones_claimed(turn_run)
                ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                if time.monotonic() >= run_deadline:
                    capped = True

        verifier_ran = False
        verifier_no_src_access: bool | None = None
        verifier_defects_found: int | None = None
        verifier_wall_seconds: float | None = None
        verifier_fix_turn_ran = False

        if verifier_loop_enabled:
            assert verifier_executor is not None and verifier_model is not None
            v_info = run_post_build_verifier(
                env,
                out,
                executor=verifier_executor,
                model=verifier_model,
                timeout_s=VERIFIER_TIMEOUT_SECONDS,
            )
            verifier_ran = v_info["ran"]
            verifier_no_src_access = v_info["no_src_access"]
            verifier_defects_found = v_info["defects_found"]
            verifier_wall_seconds = v_info["wall_seconds"]
            if (
                v_info["report_found"]
                and (verifier_defects_found or 0) > 0
                and v_info["report_path"] is not None
            ):
                remaining = int(run_deadline - time.monotonic())
                if remaining >= MIN_CONTINUATION_BUDGET_SECONDS:
                    machine = bl.raw_smolvm(env)
                    machine.backend._run(
                        "cp",
                        "--mode",
                        "644",
                        "--uid",
                        str(ACCOUNT["uid"]),
                        "--gid",
                        str(ACCOUNT["gid"]),
                        str(v_info["report_path"]),
                        f"{machine.name}:/workspace/verifier-report.md",
                        timeout=60,
                    )
                    last_result = harness.run(
                        verifier_fix_prompt(),
                        env=env,
                        executor="codex",
                        model=PINNED_MODEL,
                        persist_session=True,
                        exec_timeout_s=remaining,
                        mcp_config=codex_mcp,
                        codex_sandbox="danger-full-access",
                    )
                    fix_run = bl.run_json(last_result)
                    build_runs.append(fix_run)
                    claimed |= bl.milestones_claimed(fix_run)
                    ticked = [m[0] for m in MILESTONES if m[0] in claimed]
                    open_milestones = [m[0] for m in MILESTONES if m[0] not in claimed]
                    verifier_fix_turn_ran = True
                    if time.monotonic() >= run_deadline:
                        capped = True

        exit_reason = classify_exit_reason(
            ticked,
            capped=capped,
            exec_gate_enabled=exec_gate_enabled,
            exec_gate_passed=exec_gate_passed,
        )

        # ALWAYS save a checkpoint BEFORE any direct env.execute calls!
        # When EMCP_EXEC_GATE=1 or EMCP_VERIFIER_LOOP=1 ran env.execute prior to checkpointing,
        # Crucible marks the segment dirty and raises CheckpointError on harness.checkpoint(), so skip it there.
        checkpoint_label: str | None = (
            "prove-done" if exit_reason == "all_milestones_ticked" else "build-partial"
        )
        if not exec_gate_ran and not verifier_ran:
            harness.checkpoint(checkpoint_label)
        else:
            checkpoint_label = None

        # Safe to run direct guest inspection calls AFTER the last checkpoint
        if exec_gate_enabled and not exec_gate_ran:
            exec_gate_passed, exec_gate_returncode, exec_gate_output_tail = run_exec_gate(
                env, timeout_s=120
            )
            exec_gate_ran = True

        plan_done, records = read_plan_milestones(env)
        ticked_set = claimed | plan_done
        ticked = [m[0] for m in MILESTONES if m[0] in ticked_set]
        exit_reason = classify_exit_reason(
            ticked,
            capped=capped,
            exec_gate_enabled=exec_gate_enabled,
            exec_gate_passed=exec_gate_passed,
        )

        # Extract /workspace/dist/scim2-server & README.md before teardown
        extract_info = extract_artifacts(env, out)
        extract_info["checkpoint_label"] = checkpoint_label
        extract_info["codex_returncode"] = last_result.returncode
        extract_info["capped"] = capped
        extract_info["milestones_ticked"] = ticked
        extract_info["continuation_turns"] = continuation_turns
        extract_info["exit_reason"] = exit_reason
        extract_info["exec_gate_enabled"] = exec_gate_enabled
        extract_info["exec_gate_passed"] = exec_gate_passed
        extract_info["exec_gate_returncode"] = exec_gate_returncode
        extract_info["exec_gate_output_tail"] = exec_gate_output_tail
        extract_info["verifier_loop_enabled"] = verifier_loop_enabled
        extract_info["verifier_executor"] = verifier_executor
        extract_info["verifier_model"] = verifier_model
        extract_info["verifier_no_src_access"] = verifier_no_src_access
        extract_info["verifier_defects_found"] = verifier_defects_found
        extract_info["verifier_wall_seconds"] = verifier_wall_seconds
        extract_info["verifier_fix_turn_ran"] = verifier_fix_turn_ran
        (out / "extract.json").write_text(json.dumps(extract_info, indent=2) + "\n")

        own = sorted({r["id"] for r in records if r.get("id")} - {m[0] for m in MILESTONES})

        measurable_runs = (
            ([r for r in build_runs if _has_codex_usage(r)] or build_runs)
            if executor == "codex"
            else build_runs
        )
        report = [{"name": "build", "runs": measurable_runs}]
        error = None
        try:
            result_metrics = metrics.rollup(report, PINNED_MODEL)
            result_metrics["frontier_elements_the_agent_added"] = own
            result_metrics["cell"] = CELL
            result_metrics["treatment"] = treatment
            result_metrics["staged_slices_enabled"] = staged_slices_enabled
            result_metrics["metamorphic_gate_enabled"] = metamorphic_gate_enabled
            result_metrics["pdr_distill_enabled"] = pdr_distill_enabled
            result_metrics["agents_md_enabled"] = agents_md_enabled
            result_metrics["ralph_reset_enabled"] = ralph_reset_enabled
            result_metrics["coverup_loop_enabled"] = coverup_loop_enabled
            result_metrics["mutgen_loop_enabled"] = mutgen_loop_enabled
            result_metrics["cove_loop_enabled"] = cove_loop_enabled
            result_metrics["alphacodium_enabled"] = alphacodium_enabled
            result_metrics["prompt_plan_enabled"] = prompt_plan_enabled
            result_metrics["ldb_trace_enabled"] = ldb_trace_enabled
            result_metrics["py_ref_crosscheck_enabled"] = py_ref_crosscheck_enabled
            result_metrics["exec_gate_enabled"] = exec_gate_enabled or metamorphic_gate_enabled
            result_metrics["exec_gate_passed"] = exec_gate_passed
            result_metrics["exec_gate_returncode"] = exec_gate_returncode
            result_metrics["exec_gate_output_tail"] = exec_gate_output_tail
            result_metrics["verifier_loop_enabled"] = verifier_loop_enabled
            result_metrics["verifier_executor"] = verifier_executor
            result_metrics["verifier_model"] = verifier_model
            result_metrics["verifier_no_src_access"] = verifier_no_src_access
            result_metrics["verifier_defects_found"] = verifier_defects_found
            result_metrics["verifier_wall_seconds"] = verifier_wall_seconds
            result_metrics["verifier_fix_turn_ran"] = verifier_fix_turn_ran
            result_metrics["reqs_set"] = "v3"
            result_metrics["reqs_commit"] = export_bundle.V3_REQUIREMENTS_COMMIT
            result_metrics["framework_commit"] = FRAMEWORK_COMMIT if CELL == "scim2-framework" else None
            result_metrics["capped"] = capped
            result_metrics["capped_at_seconds"] = RUN_BOUND_SECONDS if capped else None
            result_metrics["milestones_ticked"] = ticked
            result_metrics["continuation_turns"] = continuation_turns
            result_metrics["total_codex_invocations"] = len(build_runs)
            result_metrics["exit_reason"] = exit_reason
            result_metrics["checkpoint_label"] = checkpoint_label
            result_metrics["dist_scim2_found"] = extract_info["dist_scim2_found"]
            (out / "metrics.json").write_text(json.dumps(result_metrics, indent=2) + "\n")
            (out / "metrics.md").write_text(metrics.markdown(result_metrics))
        except metrics.ModelMismatch as exc:
            error = exc

        (out / "run-build.json").write_text(json.dumps(build_runs, indent=2))
        print(f"SCIM2_OUT={out}")
        print(f"SCIM2_EXTRACT={json.dumps(extract_info)}")
        if error is not None:
            raise error
        if not capped:
            assert last_result.returncode == 0, last_result.error or last_result.stderr_tail or last_result.final_text
        assert extract_info["dist_scim2_found"], f"/workspace/dist/scim2-server missing; see {out}/extract.json"
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(state, ignore_errors=True)
