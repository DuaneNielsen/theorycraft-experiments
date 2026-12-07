#!/usr/bin/env python3
"""TH-076: List-Wise Verifier Selection (Trae Agent / Test-Time Scaling, 2025-2026).

Tier 1 ($0 rebuild) evaluation on 6 scored gpt-6-luna SCIM 2.0 binaries.
Runs a compact spec-derived live probe against each anonymized binary (A..F),
presents all 6 response profiles side-by-side to a same-model gpt-6-luna
list-wise verifier against spec.md, and scores ranking accuracy (Top-1 + Spearman rho).
"""
from __future__ import annotations

import json
import os
import random
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SCIM2_DIR = Path(__file__).resolve().parent
SPEC_PATH = SCIM2_DIR / "spec.md"
RESULTS_DIR = SCIM2_DIR / "results"

CANDIDATES = [
    ("scim2-th062-ldb", 326, "/tmp/scim2-bench/scim2-th062-ldb/dist/scim2-server"),
    ("scim2-staged-slices", 304, "/tmp/scim2-bench/scim2-staged-slices/dist/scim2-server"),
    ("scim2-th066-metagpt-sop", 302, "/tmp/scim2-bench/scim2-th066-metagpt-sop/dist/scim2-server"),
    ("scim2-th067-human-agents-md", 291, "/tmp/scim2-bench/scim2-th067-human-agents-md/dist/scim2-server"),
    ("scim2-baseline-v2", 274, "/tmp/scim2-bench/scim2-baseline-v2/dist/scim2-server"),
    ("scim2-th051-metamorphic", 209, "/tmp/scim2-bench/scim2-th051-metamorphic/dist/scim2-server"),
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_req(
    url: str,
    method: str = "GET",
    body: dict | str | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    hdrs = {"Accept": "application/scim+json, application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        if isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/scim+json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers.items()), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read().decode("utf-8", errors="replace")
    except Exception as e:
        return 0, {}, f"EXC: {e}"


def wait_ready(base: str, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code, _, _ = http_req(f"{base}/scim/v2/ServiceProviderConfig")
        if code in (200, 404, 405):
            return True
        time.sleep(0.15)
    return False


def compact(text: str, limit: int = 240) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "..."


def probe_binary(bin_path: str) -> list[dict[str, str | int]]:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["HOST"] = "127.0.0.1"
    env["PORT"] = str(port)
    env["SCIM2_HOST"] = "127.0.0.1"
    env["SCIM2_PORT"] = str(port)
    proc = subprocess.Popen(
        [bin_path],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    probes: list[dict[str, str | int]] = []
    try:
        if not wait_ready(base):
            return [{"probe": "startup", "status": 0, "snippet": "failed to start"}]

        def record(name: str, status: int, body: str) -> None:
            probes.append({"probe": name, "status": status, "snippet": compact(body)})

        # 1. Discovery + 405
        st, _, b = http_req(f"{base}/scim/v2/ServiceProviderConfig")
        record("GET /ServiceProviderConfig", st, b)
        st, _, b = http_req(f"{base}/scim/v2/ServiceProviderConfig", method="POST", body={})
        record("POST /ServiceProviderConfig (expect 405)", st, b)
        st, _, b = http_req(f"{base}/scim/v2/Schemas")
        record("GET /Schemas", st, b)

        # 2. Create User with externalId + enterprise extension
        u_payload = {
            "schemas": [
                "urn:ietf:params:scim:schemas:core:2.0:User",
                "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User",
            ],
            "userName": "alice.listwise",
            "externalId": "ext-101",
            "name": {"givenName": "Alice", "familyName": "Smith"},
            "active": True,
            "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User": {
                "employeeNumber": "E-42",
                "department": "R&D",
            },
        }
        st, _, b = http_req(f"{base}/scim/v2/Users", method="POST", body=u_payload)
        record("POST /Users (core+enterprise)", st, b)
        uid = None
        try:
            uid = json.loads(b).get("id")
        except Exception:
            pass

        # 3. Duplicate userName (expect 409 uniqueness)
        st, _, b = http_req(f"{base}/scim/v2/Users", method="POST", body=u_payload)
        record("POST /Users duplicate (expect 409)", st, b)

        if uid:
            # 4. attributes projection with enterprise URN
            st, _, b = http_req(
                f"{base}/scim/v2/Users/{uid}?attributes=userName,urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department"
            )
            record("GET /Users/{id}?attributes=userName,enterprise:department", st, b)

            # 5. excludedAttributes projection
            st, _, b = http_req(f"{base}/scim/v2/Users/{uid}?excludedAttributes=name")
            record("GET /Users/{id}?excludedAttributes=name", st, b)

            # 6. PUT update preserving externalId + enterprise ext
            put_body = dict(u_payload)
            put_body["displayName"] = "Alice Updated"
            st, _, b = http_req(f"{base}/scim/v2/Users/{uid}", method="PUT", body=put_body)
            record("PUT /Users/{id} (preserve externalId+ext)", st, b)

            # 7. PATCH enterprise URN path
            patch_ent = {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                "Operations": [
                    {
                        "op": "replace",
                        "path": "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department",
                        "value": "Platform",
                    }
                ],
            }
            st, _, b = http_req(f"{base}/scim/v2/Users/{uid}", method="PATCH", body=patch_ent)
            record("PATCH /Users/{id} enterprise URN path", st, b)

            # 8. PATCH remove required userName (expect 400 mutability/invalidValue)
            patch_bad = {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                "Operations": [{"op": "remove", "path": "userName"}],
            }
            st, _, b = http_req(f"{base}/scim/v2/Users/{uid}", method="PATCH", body=patch_bad)
            record("PATCH remove required userName (expect 400)", st, b)

            # 9. PATCH invalid path (expect 400 invalidPath)
            patch_inv = {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                "Operations": [{"op": "replace", "path": "bad[[path", "value": "x"}],
            }
            st, _, b = http_req(f"{base}/scim/v2/Users/{uid}", method="PATCH", body=patch_inv)
            record("PATCH invalid path (expect 400)", st, b)

        # 10. Malformed filter (expect 400 invalidFilter)
        st, _, b = http_req(f"{base}/scim/v2/Users?filter=userName%20bogusop%20%22a%22")
        record("GET /Users?filter=malformed (expect 400)", st, b)

        # 11. POST /.search
        search_body = {
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:SearchRequest"],
            "filter": 'userName eq "alice.listwise"',
            "startIndex": 1,
            "count": 10,
        }
        st, _, b = http_req(f"{base}/scim/v2/.search", method="POST", body=search_body)
        record("POST /.search", st, b)

        # 12. Unknown route (expect 404 SCIM Error)
        st, _, b = http_req(f"{base}/scim/v2/DoesNotExist")
        record("GET /DoesNotExist (expect 404 SCIM Error)", st, b)

        # 13. MCP initialize + tools/list
        mcp_init = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "probe", "version": "1.0"},
            },
        }
        st, hdrs, b = http_req(
            f"{base}/mcp",
            method="POST",
            body=mcp_init,
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        )
        record("POST /mcp initialize", st, b)
        sess = hdrs.get("Mcp-Session-Id") or hdrs.get("mcp-session-id")
        mcp_hdrs = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if sess:
            mcp_hdrs["Mcp-Session-Id"] = sess
        st, _, b = http_req(
            f"{base}/mcp",
            method="POST",
            body={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            headers=mcp_hdrs,
        )
        record("POST /mcp tools/list", st, b)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    return probes


def spearman_rho(true_order: list[str], pred_order: list[str]) -> float:
    n = len(true_order)
    t_rank = {k: i + 1 for i, k in enumerate(true_order)}
    p_rank = {k: i + 1 for i, k in enumerate(pred_order)}
    d2 = sum((t_rank[k] - p_rank[k]) ** 2 for k in true_order)
    return 1.0 - (6.0 * d2) / (n * (n * n - 1))


def main() -> None:
    started = time.monotonic()
    rng = random.Random(42)
    shuffled = list(CANDIDATES)
    rng.shuffle(shuffled)
    labels = ["A", "B", "C", "D", "E", "F"]
    label_map = {lbl: cand for lbl, cand in zip(labels, shuffled)}

    dossier_lines = [
        "# Anonymized SCIM 2.0 Candidate Live Probe Profiles (A..F)\n",
        "Each candidate binary was probed identically against the same 15 live HTTP/MCP requests.\n",
    ]
    probe_data: dict[str, list[dict[str, str | int]]] = {}
    for lbl in labels:
        _, _, path = label_map[lbl]
        probes = probe_binary(path)
        probe_data[lbl] = probes
        dossier_lines.append(f"## Candidate {lbl}\n")
        for p in probes:
            dossier_lines.append(f"- `{p['probe']}` -> HTTP `{p['status']}`: `{p['snippet']}`")
        dossier_lines.append("")

    work_dir = Path(tempfile.mkdtemp(prefix="emcp-th076-listwise-", dir="/tmp"))
    dossier_path = work_dir / "dossier.md"
    dossier_path.write_text("\n".join(dossier_lines), encoding="utf-8")

    codex_home = work_dir / "codex_home"
    codex_home.mkdir()
    auth_src = Path(os.environ.get("CODEX_AUTH_FILE", "/home/user/.codex-vixkings/auth.json"))
    shutil.copy2(auth_src, codex_home / "auth.json")

    prompt = (
        f"You are a list-wise conformance verifier (Trae Agent / Scaling Test-Time Compute).\n"
        f"Read the SCIM 2.0 + MCP specification at `{SPEC_PATH}` and the side-by-side live probe profiles "
        f"of 6 anonymized candidate servers (A, B, C, D, E, F) at `{dossier_path}`.\n"
        f"Compare ALL 6 candidates simultaneously against the spec (pay close attention to HTTP status codes, "
        f"SCIM error envelopes, enterprise URN PATCH & attribute projection, PUT preservation, malformed filter 400, "
        f"POST /.search, 405 on invalid methods, and MCP tools/list).\n"
        f"Return ONLY a single JSON object (no markdown fences) of the form:\n"
        f'{{"ranking": ["<best>", "...", "<worst>"], "reasons": {{"A": "...", "B": "...", "C": "...", "D": "...", "E": "...", "F": "..."}}}}'
    )

    env = os.environ.copy()
    env["CODEX_HOME"] = str(codex_home)
    out_msg = work_dir / "last_message.txt"
    proc = subprocess.run(
        [
            "codex",
            "exec",
            "--model",
            "gpt-6-luna",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "-o",
            str(out_msg),
            prompt,
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    wall_s = round(time.monotonic() - started, 2)
    raw_reply = out_msg.read_text(encoding="utf-8").strip() if out_msg.exists() else proc.stdout.strip()

    # Extract JSON object
    start_idx = raw_reply.find("{")
    end_idx = raw_reply.rfind("}")
    parsed = json.loads(raw_reply[start_idx : end_idx + 1])
    pred_labels: list[str] = [x.strip().upper() for x in parsed["ranking"]]

    true_sorted = sorted(labels, key=lambda l: label_map[l][1], reverse=True)
    rho = round(spearman_rho(true_sorted, pred_labels), 4)
    top1_hit = pred_labels[0] == true_sorted[0]

    result = {
        "theory": "TH-076",
        "method": "List-Wise Verifier Selection (gpt-6-luna, Tier 1)",
        "wall_s": wall_s,
        "codex_rc": proc.returncode,
        "top1_hit": top1_hit,
        "spearman_rho": rho,
        "true_order": [
            {"label": l, "cell": label_map[l][0], "score": label_map[l][1]} for l in true_sorted
        ],
        "predicted_order": [
            {"label": l, "cell": label_map[l][0], "score": label_map[l][1]} for l in pred_labels
        ],
        "reasons": parsed.get("reasons", {}),
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "scim2-th076-listwise.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    md = [
        "# TH-076 — List-Wise Verifier Selection (Tier 1, `gpt-6-luna`)\n",
        f"- **Top-1 Pick Correct:** `{top1_hit}` (predicted `{result['predicted_order'][0]['cell']}` = `{result['predicted_order'][0]['score']}/336` vs true `#1` `{result['true_order'][0]['cell']}` = `{result['true_order'][0]['score']}/336`)",
        f"- **Spearman Rank Correlation (`rho`):** `{rho}`",
        f"- **Wall Time:** `{wall_s}s`\n",
        "| Predicted Rank | Label | Candidate Cell | True Score | True Rank |",
        "| ---: | :---: | --- | ---: | ---: |",
    ]
    true_rank_map = {l: i + 1 for i, l in enumerate(true_sorted)}
    for idx, item in enumerate(result["predicted_order"], 1):
        md.append(
            f"| {idx} | `{item['label']}` | `{item['cell']}` | `{item['score']}/336` | #{true_rank_map[item['label']]} |"
        )
    (RESULTS_DIR / "scim2-th076-listwise.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(
        f"TH076_LISTWISE top1_hit={top1_hit} rho={rho} "
        f"pred={[x['cell'] + ':' + str(x['score']) for x in result['predicted_order']]} wall_s={wall_s}"
    )


if __name__ == "__main__":
    main()
