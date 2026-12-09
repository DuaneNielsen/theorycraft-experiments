#!/usr/bin/env python3
"""Zero-dependency Python client for streaming benchmark runs into emcp-ledger.

Usage in any EMCP benchmark runner:
    from emcp_ledger_client import LedgerClient

    ledger = LedgerClient()  # reads EMCP_LEDGER_URL or defaults to http://127.0.0.1:4190
    ledger.start_run(
        run_id="fs-th104-s1",
        benchmark_id="frontier-spec-ab",
        arm="TH-104",
        theory_id="TH-104",
        model="gemini-4-hydrogen-medium",
        wave="wave11",
    )
    ledger.append_outcomes("fs-th104-s1", outcomes)
    ledger.complete_run("fs-th104-s1", status="ok", tokens=95400, agent_time_s=142.3)
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


RUN_STAGES = ("screener", "pilot", "smoke", "scored")


class _Retryable(Exception):
    """Internal: a failed attempt that may be repeated when the caller marked the request safe."""

    def __init__(self, cause_error: RuntimeError) -> None:
        super().__init__(str(cause_error))
        self.cause_error = cause_error


class LedgerRefusal(RuntimeError):
    """The ledger understood the request and did not apply it: HTTP 200 with {"ok": false, "applied": false, "code", "reason", "details"}."""

    def __init__(self, method: str, path: str, body: dict[str, Any]) -> None:
        self.code = body.get("code")
        self.reason = body.get("reason")
        self.details = body.get("details")
        self.body = body
        super().__init__(f"{method} {path} refused: [{self.code}] {self.reason}")


# Retry policy (#11218). Only requests that are safe to repeat are retried, and only on a connection-level
# failure (refused, reset, DNS) or an HTTP 5xx. A timeout is never retried: waiting out another timeout would hide an
# outage for tens of seconds. Backoff is short and the whole retry budget is bounded, so a real outage still raises
# within about 2-5 seconds.
RETRY_DELAYS = (0.2, 0.5, 1.0)
RETRY_DEADLINE_S = 5.0


class LedgerClient:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 15.0,
        fail_open: bool = False,
        raise_on_refusal: bool = False,
    ) -> None:
        self.base_url = (
            base_url
            or os.environ.get("EMCP_LEDGER_URL")
            or "http://127.0.0.1:4190"
        ).rstrip("/")
        self.timeout = timeout
        self.fail_open = fail_open
        # Some runners tolerate an outage but must stop on an explicit rejected write.
        self.raise_on_refusal = raise_on_refusal

    def _req(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        retry: bool = False,
    ) -> dict[str, Any] | None:
        """Send one request. retry=True only for requests that are safe to repeat (see RETRY_DELAYS)."""
        started = time.monotonic()
        attempt = 0
        while True:
            try:
                return self._req_once(method, path, body)
            except _Retryable as exc:
                delay = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else None
                if (
                    not retry
                    or delay is None
                    or time.monotonic() - started + delay > RETRY_DEADLINE_S
                ):
                    if self.fail_open:
                        return None
                    raise exc.cause_error from None
                attempt += 1
                time.sleep(delay)

    def _req_once(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any] | None:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                out = json.loads(raw) if raw else {}
            if isinstance(out, dict) and out.get("ok") is False:
                if self.fail_open and not self.raise_on_refusal:
                    print(f"emcp-ledger: {method} {path} refused: [{out.get('code')}] {out.get('reason')}", file=sys.stderr)
                    return out
                raise LedgerRefusal(method, path, out)
            return out
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            # OSError and HTTPException cover a failure while READING the response body (reset, truncated,
            # remote closed), which urlopen does not wrap in URLError.
            if isinstance(exc, urllib.error.HTTPError):
                msg = exc.read().decode("utf-8", errors="replace")
                err = RuntimeError(f"{method} {path} -> HTTP {exc.code}: {msg}")
                if exc.code >= 500:
                    raise _Retryable(err) from None
            else:
                err = RuntimeError(f"{method} {path} failed: {exc}")
                reason = getattr(exc, "reason", exc)
                if not isinstance(exc, TimeoutError) and not isinstance(reason, TimeoutError):
                    raise _Retryable(err) from None
            if self.fail_open:
                return None
            raise err from None

    def health(self) -> dict[str, Any] | None:
        return self._req("GET", "/api/v1/health", retry=True)

    def register_benchmark(
        self,
        benchmark_id: str,
        *,
        bench_type: str,
        official_scorer: str,
        status: str = "active",
        status_reason: str = "",
        description: str = "",
        version: str = "v1",
        measurement_class: str | None = None,
    ) -> dict[str, Any] | None:
        """measurement_class: binary_battery | continuous | judge_rubric. The ledger refuses an official_scorer that does
        not fit the class, and (once app.require_benchmark_class is on) a new benchmark without one."""
        payload: dict[str, Any] = {
            "benchmark_id": benchmark_id,
            "type": bench_type,
            "version": version,
            "official_scorer": official_scorer,
            "status": status,
            "status_reason": status_reason,
            "description": description,
        }
        if measurement_class is not None:
            payload["measurement_class"] = measurement_class
        return self._req("POST", "/api/v1/benchmarks", payload)

    def register_theory(
        self,
        theory_id: str = "",
        *,
        name: str,
        hypothesis: str = "",
        status: str = "testing",
        reference_url: str = "",
        reference_citation: str = "",
        relevant_benchmarks: list[str] | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any] | None:
        payload: dict[str, Any] = {
            "theory_id": theory_id,
            "name": name,
            "hypothesis": hypothesis,
            "status": status,
            "reference_url": reference_url,
            "reference_citation": reference_citation,
            "overwrite": overwrite,
        }
        if relevant_benchmarks is not None:
            payload["relevant_benchmarks"] = relevant_benchmarks
        return self._req("POST", "/api/v1/theories", payload)

    def map_theory_benchmarks(self, theory_id: str, benchmark_ids: list[str]) -> dict[str, Any] | None:
        return self._req(
            "PUT",
            f"/api/v1/theories/{theory_id}/benchmarks",
            {"benchmark_ids": benchmark_ids},
        )

    def attach_log(
        self,
        theory_id: str,
        *,
        body: str,
        kind: str = "note",
        author: str = "runner",
        run_ids: list[str] | None = None,
    ) -> dict[str, Any] | None:
        return self._req(
            "POST",
            f"/api/v1/theories/{theory_id}/logs",
            {
                "kind": kind,
                "author": author,
                "run_ids": run_ids or [],
                "body": body,
            },
        )

    def post_gate(
        self, gate_id: str, wave: str | None, benchmark_id: str, kind: str,
        passed: bool, run_ids: list[str], evidence_path: str, reason: str,
        theory_id: str | None = None, instrument: str | None = None,
    ) -> dict[str, Any] | None:
        body = {
            "gate_id": gate_id, "wave": wave, "benchmark_id": benchmark_id, "kind": kind,
            "passed": passed, "run_ids": run_ids, "evidence_path": evidence_path, "reason": reason,
        }
        if theory_id is not None:
            body["theory_id"] = theory_id
        if instrument is not None:
            body["instrument"] = instrument
        return self._req("POST", "/api/v1/gates", body)

    def start_run(
        self,
        *,
        run_id: str = "",
        benchmark_id: str,
        arm: str,
        model: str,
        theory_id: str | None = None,
        wave: str = "",
        stage: str = "scored",
        question: str | None = None,
        benchmark_rev: str | None = None,
        evidence_path: str | None = None,
        overwrite: bool = False,
        instrument: str | None = None,
    ) -> dict[str, Any] | None:
        if stage not in RUN_STAGES:
            raise ValueError(f"unknown run stage: {stage}")
        q = question if question is not None else os.environ.get("EMCP_QUESTION")
        tags: dict[str, Any] = {"stage": stage}
        if instrument:
            tags["instrument"] = instrument
        if q:
            tags["question"] = q
        payload: dict[str, Any] = {
            "run_id": run_id,
            "benchmark_id": benchmark_id,
            "arm": arm,
            "theory_id": theory_id,
            "model": model,
            "overwrite": overwrite,
            "wave": wave,
            "tags": tags,
            "status": "running",
            "outcomes": [],
        }
        if benchmark_rev:
            payload["benchmark_rev"] = benchmark_rev
        if evidence_path:
            payload["evidence_path"] = evidence_path
        # A POST with an explicit run_id is safe to repeat: the server answers an identical repeat with the same run
        # (HTTP 201) and refuses a different identity with 409, which is not retried. Without a run_id the server
        # allocates a new id each time, so an unkeyed create is never retried.
        return self._req("POST", "/api/v1/runs", payload, retry=bool(run_id))

    def append_outcomes(
        self,
        run_id: str,
        outcomes: list[dict[str, Any]],
        *,
        chunk_size: int = 200,
    ) -> None:
        enc_id = urllib.parse.quote(run_id, safe="")
        for i in range(0, len(outcomes), chunk_size):
            self._req(
                "POST",
                f"/api/v1/runs/{enc_id}/outcomes",
                {"outcomes": outcomes[i : i + chunk_size]},
                retry=True,  # the server upserts by (run_id, item_id): a repeated append does not add rows
            )

    def complete_run(
        self,
        run_id: str,
        *,
        status: str = "ok",
        tokens: int = 0,
        agent_time_s: float = 0.0,
        failure_reason: str | None = None,
        evidence_path: str | None = None,
        cause: str | None = None,
    ) -> dict[str, Any] | None:
        enc_id = urllib.parse.quote(run_id, safe="")
        body: dict[str, Any] = {
            "status": status,
            "tokens": int(tokens),
            "agent_time_s": float(agent_time_s),
            "failure_reason": failure_reason,
        }
        if cause:
            body["cause"] = cause
        if evidence_path:
            body["evidence_path"] = evidence_path
        return self._req("PATCH", f"/api/v1/runs/{enc_id}/complete", body, retry=True)

    def invalidate_runs(
        self,
        reason: str,
        *,
        run_ids: list[str] | None = None,
        wave: str | None = None,
        benchmark_id: str | None = None,
        arm: str | None = None,
        theory_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        """Mark bad experiments invalid: explicit run_ids, or every run of a wave (narrowed by the filters)."""
        body: dict[str, Any] = {"reason": reason}
        for key, val in (("run_ids", run_ids), ("wave", wave), ("benchmark_id", benchmark_id),
                         ("arm", arm), ("theory_id", theory_id), ("status", status)):
            if val:
                body[key] = val
        return self._req("POST", "/api/v1/runs/invalidate", body)

    def set_evidence_path(self, run_id: str, evidence_path: str) -> dict[str, Any] | None:
        """Record where the run's raw evidence was archived (see archive_run.py)."""
        enc_id = urllib.parse.quote(run_id, safe="")
        return self._req(
            "PATCH",
            f"/api/v1/runs/{enc_id}/evidence",
            {"evidence_path": str(evidence_path)},
            retry=True,
        )
