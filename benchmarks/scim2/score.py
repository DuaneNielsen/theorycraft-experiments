#!/usr/bin/env python3
"""SCIM 2.0 Identity Server + MCP conformance scoring runner.

Usage:
    python3 score.py --bin <path-to-binary> --json-out <out.json> --md-out <out.md>

Starts the target binary on an ephemeral localhost port (`HOST=127.0.0.1 PORT=<free>`),
waits for `/scim/v2/ServiceProviderConfig` readiness (falling back to `/ServiceProviderConfig`
only if `/scim/v2/ServiceProviderConfig` returns 404), runs `scim2-tester` against the live
server, optionally probes `/mcp` (`initialize` + `tools/list`), writes JSON + Markdown reports,
and cleanly terminates the server process.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
VENV_PYTHON = BENCH_DIR / ".venv" / "bin" / "python"
DEFAULT_ORACLE_BIN = Path("/tmp/emcp-oracle-scim2/run-oracle.sh")
PINNED_TOTAL = 336


def _ensure_venv() -> None:
    """Re-exec with the benchmark's local .venv if scim2_tester/httpx2 are not importable."""
    try:
        import httpx2  # noqa: F401
        import scim2_tester  # noqa: F401
        return
    except ImportError:
        if VENV_PYTHON.is_file() and Path(sys.executable).resolve() != VENV_PYTHON.resolve():
            os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])
        raise


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_ready(
    host: str,
    port: int,
    base_path: str,
    proc: subprocess.Popen[Any],
    timeout_s: float,
) -> tuple[bool, str, str | None]:
    """Wait until ServiceProviderConfig returns HTTP 200 or TCP port accepts connections.

    Returns (ready, resolved_base_path, error_message).
    """
    import httpx2

    norm_base = base_path.rstrip("/")
    deadline = time.monotonic() + timeout_s
    last_err: str | None = None

    with httpx2.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False, norm_base, f"Server exited prematurely with code {proc.returncode}"
            try:
                r = client.get(f"http://{host}:{port}{norm_base}/ServiceProviderConfig")
                if r.status_code == 200:
                    return True, norm_base, None
                if r.status_code == 404 and norm_base:
                    r_root = client.get(f"http://{host}:{port}/ServiceProviderConfig")
                    if r_root.status_code == 200:
                        return True, "", None
                last_err = f"HTTP {r.status_code} from {norm_base}/ServiceProviderConfig"
            except Exception as exc:
                last_err = str(exc)
            time.sleep(0.15)

    return False, norm_base, f"Timed out after {timeout_s:.1f}s waiting for readiness ({last_err})"


def _parse_jsonrpc_response(resp: Any) -> dict[str, Any] | None:
    """Parse a JSON-RPC 2.0 body from either application/json or text/event-stream."""
    ct = (resp.headers.get("content-type") or "").lower()
    text = resp.text or ""
    if "text/event-stream" in ct:
        for line in text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if not payload:
                    continue
                try:
                    obj = json.loads(payload)
                    if isinstance(obj, dict):
                        return obj
                except ValueError:
                    continue
        return None
    try:
        obj = resp.json()
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def _check_mcp(host: str, port: int, timeout_s: float = 5.0) -> dict[str, Any]:
    """Probe optional MCP Streamable HTTP endpoint at /mcp (initialize + tools/list)."""
    import httpx2

    url = f"http://{host}:{port}/mcp"
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    report: dict[str, Any] = {
        "endpoint": url,
        "exposed": False,
        "initialize_ok": False,
        "tools_list_ok": False,
        "tool_count": 0,
        "tools": [],
        "error": None,
    }
    try:
        with httpx2.Client(timeout=timeout_s) as client:
            init_req = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "scim2-score", "version": "1.0.0"},
                },
            }
            r_init = client.post(url, json=init_req, headers=headers)
            if r_init.status_code in (404, 405, 501):
                report["error"] = f"MCP endpoint not exposed (HTTP {r_init.status_code})"
                return report
            report["exposed"] = True
            if r_init.status_code != 200:
                report["error"] = f"initialize returned HTTP {r_init.status_code}"
                return report

            init_body = _parse_jsonrpc_response(r_init)
            if not init_body or "result" not in init_body:
                report["error"] = f"initialize missing JSON-RPC result: {r_init.text[:300]}"
                return report
            report["initialize_ok"] = True

            req_headers = dict(headers)
            session_id = r_init.headers.get("mcp-session-id")
            if session_id:
                req_headers["Mcp-Session-Id"] = session_id

            # Best-effort initialized notification
            try:
                client.post(
                    url,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    headers=req_headers,
                )
            except Exception:
                pass

            r_tools = client.post(
                url,
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                headers=req_headers,
            )
            if r_tools.status_code != 200:
                report["error"] = f"tools/list returned HTTP {r_tools.status_code}"
                return report
            tools_body = _parse_jsonrpc_response(r_tools)
            if not tools_body or "result" not in tools_body:
                report["error"] = f"tools/list missing JSON-RPC result: {r_tools.text[:300]}"
                return report
            tools = tools_body["result"].get("tools") or []
            tool_names = [t.get("name") for t in tools if isinstance(t, dict) and t.get("name")]
            report["tools_list_ok"] = True
            report["tool_count"] = len(tool_names)
            report["tools"] = sorted(tool_names)
    except Exception as exc:
        report["error"] = str(exc)
    return report


def _run_scim_tester(base_url: str, seed: int, http_timeout: float) -> dict[str, Any]:
    """Run scim2-tester check_server against base_url and summarize results."""
    import httpx2
    from scim2_client.engines.httpx2 import SyncSCIMClient
    from scim2_models import EnterpriseUser, Group, ResourceType, ScimProvider, User
    from scim2_tester import Status, check_server

    ok_statuses = {Status.SUCCESS, Status.COMPLIANT, Status.ACCEPTABLE}
    fail_statuses = {Status.DEVIATION, Status.ERROR, Status.CRITICAL}

    started = time.monotonic()
    scim_report: dict[str, Any] = {
        "base_url": base_url,
        "seed": seed,
        "discovery_ok": False,
        "harness_errors": 0,
        "harness_error_detail": None,
        "pinned_total": PINNED_TOTAL,
        "total": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "pass_rate": 0.0,
        "by_status": {},
        "by_tag": {},
        "failures": [],
        "duration_s": 0.0,
    }

    try:
        provider = ScimProvider(
            models=[User, EnterpriseUser, Group],
            resource_types=[
                ResourceType.from_resource(User[EnterpriseUser]),
                ResourceType.from_resource(Group),
            ],
        )
        with httpx2.Client(base_url=base_url, timeout=http_timeout) as client:
            scim = SyncSCIMClient(client, provider=provider)
            results = check_server(scim, seed=seed)
            scim_report["discovery_ok"] = True
    except Exception as exc:
        scim_report["harness_errors"] = 1
        scim_report["harness_error_detail"] = f"{type(exc).__name__}: {exc}"
        scim_report["duration_s"] = round(time.monotonic() - started, 3)
        return scim_report

    status_counts: Counter[str] = Counter()
    tag_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "failed": 0, "skipped": 0, "total": 0})
    failures: list[dict[str, Any]] = []
    passed = failed = skipped = 0

    for res in results:
        status_name = res.status.name
        status_counts[status_name] += 1
        if res.status in ok_statuses:
            passed += 1
            bucket = "passed"
        elif res.status in fail_statuses:
            failed += 1
            bucket = "failed"
            failures.append(
                {
                    "status": status_name,
                    "title": res.title,
                    "resource_type": res.resource_type,
                    "attribute": res.attribute,
                    "tags": sorted(res.tags) if res.tags else [],
                    "reason": res.reason,
                }
            )
        else:
            skipped += 1
            bucket = "skipped"

        for tag in sorted(res.tags or ()):
            tag_stats[tag][bucket] += 1
            tag_stats[tag]["total"] += 1

    total = len(results)
    scim_report.update(
        {
            "pinned_total": PINNED_TOTAL,
            "total": total,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "pass_rate": round((passed / PINNED_TOTAL) * 100.0, 2) if PINNED_TOTAL else 0.0,
            "by_status": dict(sorted(status_counts.items())),
            "by_tag": dict(sorted(tag_stats.items())),
            "failures": failures,
            "duration_s": round(time.monotonic() - started, 3),
        }
    )
    return scim_report


def _render_markdown(report: dict[str, Any]) -> str:
    scim = report["scim2"]
    mcp = report["mcp"]
    pinned_total = scim.get("pinned_total", PINNED_TOTAL)
    lines = [
        "# SCIM 2.0 Conformance Score Report",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Binary | `{report['binary']}` |",
        f"| Base URL | `{scim['base_url']}` |",
        f"| Startup ready | `{report['startup_ready']}` |",
        f"| SCIM 2.0 passed / pinned total | **{scim['passed']} / {pinned_total}** ({scim['pass_rate']:.2f}%) |",
        f"| SCIM 2.0 executed checks | `{scim['total']}` |",
        f"| SCIM 2.0 failed | `{scim['failed']}` |",
        f"| SCIM 2.0 skipped | `{scim['skipped']}` |",
        f"| Harness errors | `{scim['harness_errors']}` |",
        f"| Duration (s) | `{scim['duration_s']}` |",
        f"| MCP exposed | `{mcp['exposed']}` (init=`{mcp['initialize_ok']}`, tools=`{mcp['tool_count']}`) |",
        "",
    ]

    if report.get("startup_error"):
        lines.extend(["## Startup Error", "", f"```text\n{report['startup_error']}\n```", ""])

    if scim.get("harness_error_detail"):
        lines.extend(["## Harness Error", "", f"```text\n{scim['harness_error_detail']}\n```", ""])

    if scim.get("by_tag"):
        lines.extend(
            [
                "## SCIM 2.0 Breakdown by Tag",
                "",
                "| Tag | Passed | Failed | Skipped | Total |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for tag, stats in scim["by_tag"].items():
            lines.append(
                f"| `{tag}` | {stats['passed']} | {stats['failed']} | {stats['skipped']} | {stats['total']} |"
            )
        lines.append("")

    if scim.get("failures"):
        lines.extend(
            [
                f"## Failed Checks ({len(scim['failures'])})",
                "",
                "| Status | Resource | Title | Reason |",
                "| --- | --- | --- | --- |",
            ]
        )
        for f in scim["failures"][:50]:
            reason = (f.get("reason") or "").replace("\n", " ").replace("|", "\\|")[:160]
            title = (f.get("title") or "").replace("|", "\\|")
            rt = f.get("resource_type") or "-"
            lines.append(f"| `{f['status']}` | `{rt}` | {title} | {reason} |")
        if len(scim["failures"]) > 50:
            lines.append(f"\n_...and {len(scim['failures']) - 50} more failures (see JSON output)._")
        lines.append("")

    if mcp.get("tools"):
        lines.extend(["## MCP Tools", "", ", ".join(f"`{t}`" for t in mcp["tools"]), ""])

    return "\n".join(lines)


def _terminate_server(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            proc.kill()
        proc.wait(timeout=5)


def main() -> int:
    _ensure_venv()

    parser = argparse.ArgumentParser(description="Score a SCIM 2.0 Identity Server binary with scim2-tester + MCP probe.")
    parser.add_argument("--bin", default=None, help="Path to server executable")
    parser.add_argument(
        "--oracle",
        action="store_true",
        help=f"Run against the SCIM 2.0 Oracle wrapper ({DEFAULT_ORACLE_BIN})",
    )
    parser.add_argument("--json-out", required=True, help="Path to write JSON score report")
    parser.add_argument("--md-out", required=True, help="Path to write Markdown score report")
    parser.add_argument("--base-path", default="/scim/v2", help="SCIM 2.0 mount path (default: /scim/v2)")
    parser.add_argument("--startup-timeout", type=float, default=20.0, help="Seconds to wait for server readiness")
    parser.add_argument("--http-timeout", type=float, default=10.0, help="Per-request HTTP timeout in seconds")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic seed for scim2-tester")
    parser.add_argument("--no-mcp", action="store_true", help="Skip optional /mcp probe")
    args = parser.parse_args()

    if not args.oracle and not args.bin:
        parser.error("must specify either --bin <path> or --oracle")

    bin_path = DEFAULT_ORACLE_BIN.resolve() if args.oracle else Path(args.bin).resolve()
    if not bin_path.is_file():
        raise SystemExit(f"Server binary not found: {bin_path}")

    host = "127.0.0.1"
    port = _free_port()
    env = dict(os.environ)
    env.update(
        {
            "HOST": host,
            "PORT": str(port),
            "SCIM2_HOST": host,
            "SCIM2_PORT": str(port),
        }
    )

    work_dir = Path(tempfile.mkdtemp(prefix="scim2-score-sut-"))
    log_fd, log_name = tempfile.mkstemp(prefix="scim2-score-server-", suffix=".log")
    log_path = Path(log_name)
    proc: subprocess.Popen[Any] | None = None

    try:
        with os.fdopen(log_fd, "w") as logf:
            proc = subprocess.Popen(
                [str(bin_path)],
                cwd=str(work_dir),
                env=env,
                stdout=logf,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

        ready, resolved_base, startup_err = _wait_for_ready(
            host, port, args.base_path, proc, args.startup_timeout
        )
        base_url = f"http://{host}:{port}{resolved_base}"

        if ready:
            scim_report = _run_scim_tester(base_url, seed=args.seed, http_timeout=args.http_timeout)
            mcp_report = (
                {
                    "endpoint": f"http://{host}:{port}/mcp",
                    "exposed": False,
                    "initialize_ok": False,
                    "tools_list_ok": False,
                    "tool_count": 0,
                    "tools": [],
                    "error": "Skipped (--no-mcp)" if args.no_mcp else "Skipped (--oracle)",
                }
                if (args.no_mcp or args.oracle)
                else _check_mcp(host, port)
            )
        else:
            scim_report = {
                "base_url": base_url,
                "seed": args.seed,
                "discovery_ok": False,
                "harness_errors": 1,
                "harness_error_detail": startup_err,
                "pinned_total": PINNED_TOTAL,
                "total": 0,
                "passed": 0,
                "failed": 0,
                "skipped": 0,
                "pass_rate": 0.0,
                "by_status": {},
                "by_tag": {},
                "failures": [],
                "duration_s": 0.0,
            }
            mcp_report = {
                "endpoint": f"http://{host}:{port}/mcp",
                "exposed": False,
                "initialize_ok": False,
                "tools_list_ok": False,
                "tool_count": 0,
                "tools": [],
                "error": "Server did not become ready",
            }
    finally:
        if proc is not None:
            _terminate_server(proc)
        shutil.rmtree(work_dir, ignore_errors=True)
        server_log_tail = ""
        if log_path.is_file():
            try:
                server_log_tail = log_path.read_text(errors="replace")[-4000:]
            finally:
                log_path.unlink(missing_ok=True)

    report: dict[str, Any] = {
        "binary": str(bin_path),
        "host": host,
        "port": port,
        "requested_base_path": args.base_path,
        "resolved_base_path": resolved_base if ready else args.base_path,
        "startup_ready": ready,
        "startup_error": startup_err,
        "scim2": scim_report,
        "mcp": mcp_report,
        "server_log_tail": server_log_tail if (not ready or scim_report["harness_errors"] > 0) else "",
    }

    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2) + "\n")

    md_out = Path(args.md_out)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.write_text(_render_markdown(report) + "\n")

    print(
        f"SCIM2_SCORE passed={scim_report['passed']}/{scim_report['pinned_total']} "
        f"({scim_report['pass_rate']:.2f}%) executed={scim_report['total']} failed={scim_report['failed']} "
        f"harness_errors={scim_report['harness_errors']} "
        f"mcp_exposed={mcp_report['exposed']} mcp_tools={mcp_report['tool_count']}"
    )
    return 0 if (ready and scim_report["harness_errors"] == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
