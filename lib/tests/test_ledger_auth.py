"""Sign-in of LedgerClient: a ready bearer token (env, token file) or a client-credentials token from the env.

A local fake token endpoint and a fake ledger (http.server) stand in for WorkOS AuthKit and Theorycraft. lib/conftest.py
clears the sign-in env and points the config dirs at a temp dir for every test.
"""
import base64
import json
import os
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


def test_default_ledger_url_is_unchanged(monkeypatch):
    monkeypatch.delenv("EMCP_LEDGER_URL", raising=False)
    assert LedgerClient().base_url == "http://127.0.0.1:4190"


TOKEN = "emcp_pat_abc123_notarealsecret"


def _write_token(path, text=TOKEN + "\n", mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


def _default_file(monkeypatch):
    import pathlib
    return pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "theorycraft" / "token"


def test_env_token_is_sent_as_is(monkeypatch, ledger):
    monkeypatch.setenv("EMCP_LEDGER_TOKEN", TOKEN)
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"]


def test_token_file_env_is_read(monkeypatch, tmp_path, ledger):
    f = _write_token(tmp_path / "elsewhere" / "tok")
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_FILE", str(f))
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"]


def test_default_xdg_token_file_is_read(monkeypatch, ledger):
    _write_token(_default_file(monkeypatch))
    client = LedgerClient(ledger.url)
    _run(client)
    _run(client)
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"] * 2


def test_default_path_falls_back_to_home_config(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert elc.default_token_file() == os.path.join(str(tmp_path), ".config", "theorycraft", "token")


def test_default_path_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert elc.default_token_file() == os.path.join(str(tmp_path / "xdg"), "theorycraft", "token")


def test_default_path_on_windows_uses_appdata(monkeypatch):
    monkeypatch.setenv("APPDATA", "C:/Users/me/AppData/Roaming")
    monkeypatch.setattr(elc.os, "name", "nt")
    assert elc.default_token_file() == os.path.join("C:/Users/me/AppData/Roaming", "theorycraft", "token")


def test_env_token_wins_over_token_file(monkeypatch, tmp_path, ledger):
    monkeypatch.setenv("EMCP_LEDGER_TOKEN", "env-tok")
    _write_token(_default_file(monkeypatch))
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == ["Bearer env-tok"]


def test_token_file_env_wins_over_default_file(monkeypatch, tmp_path, ledger):
    _write_token(_default_file(monkeypatch), "default-tok\n")
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_FILE", str(_write_token(tmp_path / "explicit")))
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"]


def test_token_file_wins_over_env_client_credentials(env_creds, monkeypatch, token_server, ledger):
    _write_token(_default_file(monkeypatch))
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"]
    assert token_server.requests == []


def test_whitespace_around_the_token_is_stripped(monkeypatch, ledger):
    _write_token(_default_file(monkeypatch), f"\n  {TOKEN} \r\n\n")
    _run(LedgerClient(ledger.url))
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_group_readable_token_file_is_used_with_one_warning(monkeypatch, ledger, capsys):
    f = _write_token(_default_file(monkeypatch), mode=0o640)
    elc._warned_files.discard(str(f))
    client = LedgerClient(ledger.url)
    _run(client)
    elc.read_token_file(str(f))
    err = capsys.readouterr().err
    assert [r["auth"] for r in ledger.requests] == [f"Bearer {TOKEN}"]
    assert err.count("accessible to other users") == 1
    assert TOKEN not in err


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_private_token_file_does_not_warn(monkeypatch, ledger, capsys):
    _write_token(_default_file(monkeypatch), mode=0o600)
    _run(LedgerClient(ledger.url))
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("content", [None, "", "  \n"], ids=["missing", "empty", "blank"])
def test_no_header_without_a_usable_token_file(monkeypatch, ledger, content):
    if content is not None:
        _write_token(_default_file(monkeypatch), content)
    assert _run(LedgerClient(ledger.url)) == {"ok": True}
    assert [r["auth"] for r in ledger.requests] == [None]


def test_token_file_env_pointing_nowhere_is_no_token(monkeypatch, tmp_path, ledger):
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_FILE", str(tmp_path / "nope"))
    assert _run(LedgerClient(ledger.url)) == {"ok": True}
    assert [r["auth"] for r in ledger.requests] == [None]


def test_file_token_401_raises_once_without_the_token(monkeypatch, token_server, ledger, capsys):
    _write_token(_default_file(monkeypatch))
    monkeypatch.setenv("EMCP_LEDGER_TOKEN_URL", token_server.url + "/oauth2/token")
    ledger.rejected.add(TOKEN)
    with pytest.raises(RuntimeError, match="HTTP 401") as info:
        _run(LedgerClient(ledger.url))
    assert "rejected the ready bearer token" in str(info.value)
    assert TOKEN not in str(info.value)
    assert TOKEN not in capsys.readouterr().err
    assert len(ledger.requests) == 1, "no retry loop"
    assert token_server.requests == []


def test_env_token_401_raises_once_without_the_token(monkeypatch, ledger):
    monkeypatch.setenv("EMCP_LEDGER_TOKEN", TOKEN)
    ledger.rejected.add(TOKEN)
    with pytest.raises(RuntimeError, match="HTTP 401") as info:
        _run(LedgerClient(ledger.url))
    assert TOKEN not in str(info.value)
    assert len(ledger.requests) == 1
