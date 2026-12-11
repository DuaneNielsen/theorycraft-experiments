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

Sign-in (multi-user ledger). A ledger with sign-in on needs a bearer token on every write; reads work without one.
The client sends `Authorization: Bearer <token>` when it has one, from the first source that is configured:

1. `EMCP_LEDGER_TOKEN` (or `token=`): a ready access token, sent as is;
2. `EMCP_LEDGER_TOKEN_FILE`: path of a file holding a ready token (a long-lived API token, `emcp_pat_<id>_<secret>`);
3. the default token file: `$XDG_CONFIG_HOME/theorycraft/token`, else `~/.config/theorycraft/token` on Linux and macOS,
   `%APPDATA%\\theorycraft\\token` on Windows. Surrounding whitespace is stripped; a missing file means no token, no error.
   On POSIX a token file readable by group or others is still used, with one warning on stderr (never the token);
4. `EMCP_LEDGER_CLIENT_ID` + `EMCP_LEDGER_CLIENT_SECRET` (or `token_provider=`): a runner's machine credentials;
5. nothing.

A ready token (1-3) is never refetched: a 401 raises once.

With machine credentials the client fetches a token with the OAuth client-credentials grant (`ClientCredentials`)
from `EMCP_LEDGER_TOKEN_URL` (default: the TheoryCraft WorkOS AuthKit token endpoint), caches it until shortly
before it expires, and fetches a new one once on a 401. `EMCP_LEDGER_SCOPE` and `EMCP_LEDGER_RESOURCE` are optional
and unset by default (WorkOS M2M tokens ignore RFC 8707 resource; their audience is the environment's client id).

With none of these, no Authorization header is sent: a single-user ledger (sign-in off) behaves exactly as before,
and a ledger with sign-in off ignores a bearer token it is sent.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable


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


# Sign-in default: the TheoryCraft WorkOS environment's token endpoint.
DEFAULT_TOKEN_URL = "https://example-sandbox.authkit.app/oauth2/token"


class _SignInFailed(RuntimeError):
    """Internal: the client could not obtain a bearer token. retryable when the token endpoint was unreachable."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


def fetch_client_credentials_token(
    token_url: str,
    client_id: str,
    client_secret: str,
    *,
    scope: str | None = None,
    resource: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """One OAuth 2.0 client-credentials grant (RFC 6749 4.4) for a runner: returns the token response
    ({"access_token", "token_type", "expires_in", ...}). The client authenticates with HTTP Basic and repeats
    client_id in the form, which AuthKit and the other OIDC providers accept. `resource` (RFC 8707) is sent only
    when given."""
    form: dict[str, str] = {"grant_type": "client_credentials", "client_id": client_id}
    if scope:
        form["scope"] = scope
    if resource:
        form["resource"] = resource
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        token_url,
        data=urllib.parse.urlencode(form).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "Authorization": f"Basic {basic}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            out = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        msg = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"token request to {token_url} -> HTTP {exc.code}: {msg}") from None
    except ValueError:
        raise RuntimeError(f"token request to {token_url} returned a body that is not JSON") from None
    if not isinstance(out, dict) or not out.get("access_token"):
        keys = sorted(out) if isinstance(out, dict) else type(out).__name__
        raise RuntimeError(f"token request to {token_url} returned no access_token (got {keys})")
    return out


_warned_files: set[str] = set()


def default_token_file() -> str:
    """Where a runner's token lives when EMCP_LEDGER_TOKEN_FILE is not set: $XDG_CONFIG_HOME/theorycraft/token,
    else ~/.config/theorycraft/token (Linux, macOS), %APPDATA%\\theorycraft\\token (Windows)."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "theorycraft", "token")


def read_token_file(path: str) -> str | None:
    """The stripped token in `path`, or None when the file is missing, unreadable or empty. A token file readable by
    group or others (POSIX) is used, with one warning per path; the token is never printed."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        mode = os.stat(path).st_mode
    except (OSError, UnicodeDecodeError):
        return None
    if os.name != "nt" and mode & (stat.S_IRWXG | stat.S_IRWXO) and path not in _warned_files:
        _warned_files.add(path)
        print(f"emcp-ledger: token file {path} is accessible to other users (mode {stat.S_IMODE(mode):o}); chmod 600 it",
              file=sys.stderr)
    return text.strip() or None


def token_from_file() -> str | None:
    """EMCP_LEDGER_TOKEN_FILE, else the default token file."""
    return read_token_file(os.environ.get("EMCP_LEDGER_TOKEN_FILE") or default_token_file())


class ClientCredentials:
    """A runner's machine credentials: a callable that returns a current access token, fetched with
    `fetch_client_credentials_token` and cached until 60 s before it expires. `invalidate()` drops the cache
    (the client calls it on a 401)."""

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        *,
        scope: str | None = None,
        resource: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.scope = scope
        self.resource = resource
        self.timeout = timeout
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def __repr__(self) -> str:  # never show the secret
        return f"ClientCredentials(token_url={self.token_url!r}, client_id={self.client_id!r})"

    @classmethod
    def _with_env_options(cls, client_id: str, client_secret: str) -> "ClientCredentials":
        env = os.environ
        return cls(
            env.get("EMCP_LEDGER_TOKEN_URL") or DEFAULT_TOKEN_URL,
            client_id,
            client_secret,
            scope=env.get("EMCP_LEDGER_SCOPE") or None,
            resource=env.get("EMCP_LEDGER_RESOURCE") or None,
        )

    @classmethod
    def from_env(cls) -> "ClientCredentials | None":
        """EMCP_LEDGER_CLIENT_ID and EMCP_LEDGER_CLIENT_SECRET (both, or None); EMCP_LEDGER_TOKEN_URL (default
        DEFAULT_TOKEN_URL), EMCP_LEDGER_SCOPE and EMCP_LEDGER_RESOURCE optional."""
        cid, secret = os.environ.get("EMCP_LEDGER_CLIENT_ID"), os.environ.get("EMCP_LEDGER_CLIENT_SECRET")
        if not (cid and secret):
            return None
        return cls._with_env_options(cid, secret)

    def invalidate(self) -> None:
        with self._lock:
            self._token = None
            self._expires_at = 0.0

    def __call__(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._expires_at:
                return self._token
            out = fetch_client_credentials_token(
                self.token_url, self.client_id, self.client_secret,
                scope=self.scope, resource=self.resource, timeout=self.timeout,
            )
            self._token = str(out["access_token"])
            expires_in = float(out.get("expires_in") or 300)
            self._expires_at = time.monotonic() + max(expires_in - 60.0, expires_in / 2)
            return self._token


# Retry policy (#11218). Only requests that are safe to repeat are retried, and only on a connection-level
# failure (refused, reset, DNS) or an HTTP 5xx. A timeout is never retried: waiting out another timeout would hide an
# outage for tens of seconds. Backoff is short and the whole retry budget is bounded, so a real outage still raises
# within about 2-5 seconds.
RETRY_DELAYS = (0.2, 0.5, 1.0)
RETRY_DEADLINE_S = 5.0


def run_field(run: dict[str, Any], name: str) -> Any:
    """A run's field, failing loudly when the ledger left it out (a compact or partial listing) instead of defaulting."""
    if name not in run:
        raise KeyError(f"run {run.get('run_id')!r} has no field {name!r}: list runs with fields=all (LedgerClient.iter_runs)")
    return run[name]


class LedgerClient:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 15.0,
        fail_open: bool = False,
        raise_on_refusal: bool = False,
        token: str | None = None,
        token_provider: Callable[[], str] | None = None,
    ) -> None:
        """`token` (default EMCP_LEDGER_TOKEN, else the token file, read on the first request) or
        `token_provider` (default: machine credentials from the env) supplies the bearer token a ledger with sign-in on needs; with
        none, requests carry no Authorization header."""
        self.base_url = (
            base_url
            or os.environ.get("EMCP_LEDGER_URL")
            or "http://127.0.0.1:4190"
        ).rstrip("/")
        self.timeout = timeout
        self.fail_open = fail_open
        # Some runners tolerate an outage but must stop on an explicit rejected write.
        self.raise_on_refusal = raise_on_refusal
        self.token = token or os.environ.get("EMCP_LEDGER_TOKEN") or None
        self._token_provider = token_provider
        self._provider_resolved = token_provider is not None or self.token is not None
        self._provider_lock = threading.Lock()

    @property
    def token_provider(self) -> Callable[[], str] | None:
        """The machine-credential source, looked up once on first use: None when a ready token (env, then token file)
        exists, else machine credentials from the env."""
        if not self._provider_resolved:
            with self._provider_lock:
                if not self._provider_resolved:
                    self.token = token_from_file()
                    if not self.token:
                        self._token_provider = ClientCredentials.from_env()
                    self._provider_resolved = True
        return self._token_provider

    def _bearer(self) -> str | None:
        if self.token:
            return self.token
        provider = self.token_provider  # may find a ready token in the token file
        if self.token:
            return self.token
        if provider is None:
            return None
        try:
            return provider()
        except RuntimeError as exc:
            raise _SignInFailed(f"ledger sign-in failed: {exc}", retryable=False) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            reason = getattr(exc, "reason", exc)
            timed_out = isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError)
            raise _SignInFailed(f"ledger sign-in failed: token request: {exc}", retryable=not timed_out) from None

    def _open(self, method: str, url: str, data: bytes | None) -> Any:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        bearer = self._bearer()
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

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
        try:
            try:
                out = self._open(method, url, data)
            except urllib.error.HTTPError as exc:
                # A cached machine token the ledger no longer accepts: fetch a fresh one and send once more.
                # A ready token (env or token file) is sent as is: a 401 is final.
                invalidate = getattr(self.token_provider, "invalidate", None) if exc.code == 401 and not self.token else None
                if invalidate is None:
                    raise
                exc.close()
                invalidate()
                out = self._open(method, url, data)
            if isinstance(out, dict) and out.get("ok") is False:
                if self.fail_open and not self.raise_on_refusal:
                    print(f"emcp-ledger: {method} {path} refused: [{out.get('code')}] {out.get('reason')}", file=sys.stderr)
                    return out
                raise LedgerRefusal(method, path, out)
            return out
        except _SignInFailed as exc:
            err = RuntimeError(f"{method} {path} failed: {exc}")
            if exc.retryable:
                raise _Retryable(err) from None
            if self.fail_open:
                return None
            raise err from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            # OSError and HTTPException cover a failure while READING the response body (reset, truncated,
            # remote closed), which urlopen does not wrap in URLError.
            if isinstance(exc, urllib.error.HTTPError):
                msg = exc.read().decode("utf-8", errors="replace")
                err = RuntimeError(f"{method} {path} -> HTTP {exc.code}: {msg}")
                if exc.code == 401 and self.token:
                    err = RuntimeError(f"{err} (the ledger rejected the ready bearer token; it is not refetched, replace it)")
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

    def iter_runs(self, *, fields: str = "all", page_size: int = 500, **filters: Any):
        """Every run matching `filters` (benchmark_id, benchmark_rev, model, arm, theory_id, status, wave), following `next`.

        GET /api/v1/runs pages by default and returns a compact field set (Theorycraft #11307), so a single unpaged call
        silently misses runs and fields. fields="all" asks for every field. A server from before #11307 answers
        everything in one response without `next`, which is read as one page."""
        offset = 0
        while True:
            query = {**{k: v for k, v in filters.items() if v is not None},
                     "fields": fields, "limit": page_size, "offset": offset}
            path = "/api/v1/runs?" + urllib.parse.urlencode(query)
            body = self._req("GET", path, retry=True)
            if body is None:
                raise RuntimeError(f"GET {path}: no answer from the ledger")
            runs = body.get("runs") if isinstance(body, dict) else body
            if not isinstance(runs, list):
                raise RuntimeError(f"GET {path}: unexpected answer {str(body)[:200]}")
            yield from runs
            nxt = body.get("next") if isinstance(body, dict) else None
            if nxt is None:
                return
            offset = nxt

    def list_runs(self, **kwargs: Any) -> list[dict[str, Any]]:
        """All of iter_runs as a list."""
        return list(self.iter_runs(**kwargs))

    def health(self) -> dict[str, Any] | None:
        return self._req("GET", "/api/v1/health", retry=True)

    def whoami(self) -> dict[str, Any] | None:
        """The identity this client acts as: {identity, issuer, authenticated, multi_user, owns}."""
        return self._req("GET", "/api/v1/whoami", retry=True)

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
