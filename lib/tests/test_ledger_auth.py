"""Sign-in of LedgerClient: a client-credentials bearer token from the env or the keyring.

A local fake token endpoint and a fake ledger (http.server) stand in for WorkOS AuthKit and Theorycraft. The keyring
helper is stubbed by monkeypatching the subprocess call. lib/conftest.py clears the sign-in env and disables the real
keyring lookup for every test.
"""
import base64
import json
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emcp_ledger_client as elc
from emcp_ledger_client import ClientCredentials, LedgerClient

CLIENT_ID = "client_runner_test"
CLIENT_SECRET = "sk_test_not_a_real_secret"


class _Server:
    def __init__(self, handler_cls):
        self.requests = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.httpd.owner = self
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n).decode() if n else ""


class _TokenHandler(_Handler):
    def do_POST(self):
        owner = self.server.owner
        owner.requests.append({"auth": self.headers.get("Authorization"), "form": urllib.parse.parse_qs(self._body())})
        if owner.status != 200:
            self._send(owner.status, {"error": "invalid_client"})
            return
        self._send(200, {"access_token": f"tok{len(owner.requests)}", "token_type": "Bearer", "expires_in": 3600})


class _LedgerHandler(_Handler):
    def _handle(self):
        owner = self.server.owner
        self._body()
        auth = self.headers.get("Authorization")
        owner.requests.append({"method": self.command, "path": self.path, "auth": auth})
        if owner.reject_all or (auth and auth.removeprefix("Bearer ") in owner.rejected):
            self._send(401, {"error": "invalid_token"})
            return
        self._send(200, {"ok": True})

    do_GET = do_POST = do_PATCH = _handle


@pytest.fixture
def token_server():
    s = _Server(_TokenHandler)
    s.status = 200
    yield s
    s.close()


@pytest.fixture
def ledger():
    s = _Server(_LedgerHandler)
    s.rejected = set()
    s.reject_all = False
    yield s
    s.close()


@pytest.fixture
def env_creds(monkeypatch, token_server):
    monkeypatch.setenv("EMCP_LEDGER_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("EMCP_LEDGER_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_URL", token_server.url + "/oauth2/token")


def _keyring_stub(monkeypatch, values, calls=None):
    """Stub the `secret get <name>` subprocess: values maps name -> secret (missing name = exit 1);
    an Exception value is raised instead."""
    if isinstance(values, Exception):
        def run(cmd, **kw):
            if calls is not None:
                calls.append(cmd)
            raise values
    else:
        def run(cmd, **kw):
            if calls is not None:
                calls.append(cmd)
            name = cmd[-1]
            if name in values:
                return subprocess.CompletedProcess(cmd, 0, stdout=values[name] + "\n", stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
    monkeypatch.setattr(elc.subprocess, "run", run)
    monkeypatch.setenv("EMCP_LEDGER_KEYRING", "1")


def _run(client):
    return client.start_run(run_id="r1", benchmark_id="b", arm="a", model="m")


def test_env_creds_fetch_token_with_basic_auth_and_cache_it(env_creds, token_server, ledger):
    client = LedgerClient(ledger.url)
    assert _run(client) == {"ok": True}
    assert client.complete_run("r1") == {"ok": True}

    assert len(token_server.requests) == 1, "token cached across requests"
    tok = token_server.requests[0]
    assert tok["auth"] == "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    assert tok["form"]["grant_type"] == ["client_credentials"]
    assert tok["form"]["client_id"] == [CLIENT_ID]
    assert "resource" not in tok["form"] and "scope" not in tok["form"]
    assert [r["auth"] for r in ledger.requests] == ["Bearer tok1", "Bearer tok1"]


def test_scope_and_resource_are_sent_only_when_set(env_creds, monkeypatch, token_server, ledger):
    monkeypatch.setenv("EMCP_LEDGER_SCOPE", "ledger:write")
    monkeypatch.setenv("EMCP_LEDGER_RESOURCE", "https://ledger.example/mcp")
    _run(LedgerClient(ledger.url))
    form = token_server.requests[0]["form"]
    assert form["scope"] == ["ledger:write"]
    assert form["resource"] == ["https://ledger.example/mcp"]


def test_401_refetches_the_token_once(env_creds, token_server, ledger):
    ledger.rejected.add("tok1")
    assert _run(LedgerClient(ledger.url)) == {"ok": True}
    assert len(token_server.requests) == 2
    assert [r["auth"] for r in ledger.requests] == ["Bearer tok1", "Bearer tok2"]


def test_401_after_refetch_raises_without_looping(env_creds, token_server, ledger):
    ledger.reject_all = True
    with pytest.raises(RuntimeError, match="HTTP 401"):
        _run(LedgerClient(ledger.url))
    assert len(token_server.requests) == 2
    assert len(ledger.requests) == 2


def test_static_token_is_sent_as_is_and_not_refetched(monkeypatch, token_server, ledger):
    monkeypatch.setenv("EMCP_LEDGER_TOKEN", "static-tok")
    ledger.rejected.add("static-tok")
    with pytest.raises(RuntimeError, match="HTTP 401"):
        _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == ["Bearer static-tok"]
    assert token_server.requests == []


def test_token_endpoint_refusal_raises_without_the_secret(env_creds, token_server, ledger):
    token_server.status = 401
    with pytest.raises(RuntimeError, match="sign-in failed") as info:
        _run(LedgerClient(ledger.url))
    assert CLIENT_SECRET not in str(info.value)
    assert ledger.requests == [], "no unauthenticated write after a failed sign-in"
    assert len(token_server.requests) == 1, "a refused grant is not retried"


def test_token_endpoint_refusal_fail_open_returns_none(env_creds, token_server, ledger):
    token_server.status = 401
    assert _run(LedgerClient(ledger.url, fail_open=True)) is None


def test_keyring_fallback_supplies_the_machine_credentials(monkeypatch, token_server, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_CLIENT_ID: CLIENT_ID, elc.KEYRING_CLIENT_SECRET: CLIENT_SECRET}, calls)
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_URL", token_server.url + "/oauth2/token")
    client = LedgerClient(ledger.url)
    assert calls == [], "keyring is read on first use, not at construction"
    assert _run(client) == {"ok": True}
    _run(client)

    assert [c[-2:] for c in calls] == [
        ["get", elc.KEYRING_RUNNER_TOKEN], ["get", elc.KEYRING_CLIENT_ID], ["get", elc.KEYRING_CLIENT_SECRET]]
    assert token_server.requests[0]["auth"] == "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    assert [r["auth"] for r in ledger.requests] == ["Bearer tok1", "Bearer tok1"]


def test_keyring_defaults_to_the_workos_token_url(monkeypatch):
    _keyring_stub(monkeypatch, {elc.KEYRING_CLIENT_ID: CLIENT_ID, elc.KEYRING_CLIENT_SECRET: CLIENT_SECRET})
    creds = ClientCredentials.from_keyring()
    assert creds.token_url == "https://example-sandbox.authkit.app/oauth2/token"
    assert creds.resource is None and creds.scope is None
    assert CLIENT_SECRET not in repr(creds)


def test_env_creds_win_over_the_keyring(env_creds, monkeypatch, token_server, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_CLIENT_ID: "other", elc.KEYRING_CLIENT_SECRET: "other"}, calls)
    _run(LedgerClient(ledger.url))
    assert [c[-1] for c in calls] == [elc.KEYRING_RUNNER_TOKEN], "only the runner token is looked up, not the client id/secret"
    assert token_server.requests[0]["form"]["client_id"] == [CLIENT_ID]


@pytest.mark.parametrize(
    "keyring",
    [
        {},
        {elc.KEYRING_CLIENT_ID: CLIENT_ID},
        {elc.KEYRING_CLIENT_SECRET: CLIENT_SECRET},
        FileNotFoundError("secret"),
        subprocess.TimeoutExpired("secret", 10),
    ],
    ids=["empty", "id-only", "secret-only", "helper-missing", "helper-timeout"],
)
def test_no_header_when_the_keyring_has_no_credentials(monkeypatch, token_server, ledger, keyring):
    _keyring_stub(monkeypatch, keyring)
    assert _run(LedgerClient(ledger.url)) == {"ok": True}
    assert [r["auth"] for r in ledger.requests] == [None]
    assert token_server.requests == []


def test_no_header_when_nothing_is_configured(monkeypatch, ledger):
    calls = []
    _keyring_stub(monkeypatch, {}, calls)
    monkeypatch.setenv("EMCP_LEDGER_KEYRING", "0")
    assert _run(LedgerClient(ledger.url)) == {"ok": True}
    assert LedgerClient(ledger.url).health() == {"ok": True}
    assert [r["auth"] for r in ledger.requests] == [None, None]
    assert calls == [], "EMCP_LEDGER_KEYRING=0 skips the keyring"


def test_default_ledger_url_is_unchanged(monkeypatch):
    monkeypatch.delenv("EMCP_LEDGER_URL", raising=False)
    assert LedgerClient().base_url == "http://127.0.0.1:4190"


RUNNER_TOKEN = "emcp_pat_abc123_notarealsecret"


def test_keyring_runner_token_is_sent_as_is(monkeypatch, token_server, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_RUNNER_TOKEN: RUNNER_TOKEN}, calls)
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_URL", token_server.url + "/oauth2/token")
    client = LedgerClient(ledger.url)
    assert calls == [], "keyring is read on first use, not at construction"
    assert _run(client) == {"ok": True}
    _run(client)
    assert [c[-2:] for c in calls] == [["get", elc.KEYRING_RUNNER_TOKEN]], "one lookup, no client id/secret"
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {RUNNER_TOKEN}"] * 2
    assert token_server.requests == []


def test_env_token_wins_over_the_keyring_token(monkeypatch, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_RUNNER_TOKEN: RUNNER_TOKEN}, calls)
    monkeypatch.setenv("EMCP_LEDGER_TOKEN", "env-tok")
    _run(LedgerClient(ledger.url))
    assert calls == []
    assert [r["auth"] for r in ledger.requests] == ["Bearer env-tok"]


def test_keyring_runner_token_wins_over_env_client_credentials(env_creds, monkeypatch, token_server, ledger):
    _keyring_stub(monkeypatch, {elc.KEYRING_RUNNER_TOKEN: RUNNER_TOKEN})
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {RUNNER_TOKEN}"]
    assert token_server.requests == []


def test_keyring_runner_token_wins_over_keyring_client_credentials(monkeypatch, token_server, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_RUNNER_TOKEN: RUNNER_TOKEN, elc.KEYRING_CLIENT_ID: CLIENT_ID,
                                elc.KEYRING_CLIENT_SECRET: CLIENT_SECRET}, calls)
    _run(LedgerClient(ledger.url))
    assert [c[-1] for c in calls] == [elc.KEYRING_RUNNER_TOKEN]
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {RUNNER_TOKEN}"]


def test_client_credentials_still_used_when_the_keyring_has_no_runner_token(monkeypatch, token_server, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_CLIENT_ID: CLIENT_ID, elc.KEYRING_CLIENT_SECRET: CLIENT_SECRET}, calls)
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_URL", token_server.url + "/oauth2/token")
    _run(LedgerClient(ledger.url))
    assert [c[-1] for c in calls] == [elc.KEYRING_RUNNER_TOKEN, elc.KEYRING_CLIENT_ID, elc.KEYRING_CLIENT_SECRET]
    assert [r["auth"] for r in ledger.requests] == ["Bearer tok1"]


def test_keyring_runner_token_401_raises_once_without_the_token(monkeypatch, token_server, ledger, capsys):
    _keyring_stub(monkeypatch, {elc.KEYRING_RUNNER_TOKEN: RUNNER_TOKEN})
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_URL", token_server.url + "/oauth2/token")
    ledger.rejected.add(RUNNER_TOKEN)
    with pytest.raises(RuntimeError, match="HTTP 401") as info:
        _run(LedgerClient(ledger.url))
    assert "rejected the ready bearer token" in str(info.value)
    assert RUNNER_TOKEN not in str(info.value)
    assert RUNNER_TOKEN not in capsys.readouterr().err
    assert len(ledger.requests) == 1, "no retry loop"
    assert token_server.requests == []


def test_keyring_runner_token_is_skipped_with_the_keyring_switch_off(monkeypatch, ledger):
    calls = []
    _keyring_stub(monkeypatch, {elc.KEYRING_RUNNER_TOKEN: RUNNER_TOKEN}, calls)
    monkeypatch.setenv("EMCP_LEDGER_KEYRING", "0")
    _run(LedgerClient(ledger.url))
    assert calls == []
    assert [r["auth"] for r in ledger.requests] == [None]


@pytest.mark.parametrize("keyring", [FileNotFoundError("secret"), subprocess.TimeoutExpired("secret", 10), {}],
                         ids=["helper-missing", "helper-timeout", "empty"])
def test_no_header_when_the_keyring_runner_token_is_unavailable(monkeypatch, ledger, keyring):
    _keyring_stub(monkeypatch, keyring)
    assert _run(LedgerClient(ledger.url)) == {"ok": True}
    assert [r["auth"] for r in ledger.requests] == [None]
