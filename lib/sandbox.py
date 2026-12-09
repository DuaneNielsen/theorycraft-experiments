"""bwrap sandbox for agent runs that must not reach references, hidden tests or host services.

Generic (Q1-Q4): build a bubblewrap command prefix with `bwrap_prefix()`, append the program and its
arguments, run it. Read-only root; /home, /mnt, /root, /srv, /opt, /var/tmp, /tmp, /run (=/var/run, so
/run/user/<uid>, docker, podman, containerd, systemd, dbus sockets) and other service dirs are replaced by
tmpfs. Only these are bound back: the workspace (rw), the sock dir (rw; oracle sockets plus the egress proxy
socket), a throwaway HOME holding only the agent's access token (`prepare_home` for claude,
`prepare_agy_home` for agy), the agent binary (claude install, or the single agy ELF, read-only) and node,
plus any caller-named `extra_ro` / `extra_rw` paths. `bwrap_prefix(..., runner="agy")` selects the agy
configuration; the default (`"claude"`) is unchanged. The sandbox has its OWN empty network namespace
(--unshare-net): no host loopback/LAN services, no abstract X11 sockets. The only way out is an allowlisting
HTTPS CONNECT proxy (`EgressProxy`; claude: api.anthropic.com:443 only, agy: `AGY_ALLOWED_HOSTS`, two Google
hosts, see below) that runs outside, listens on a unix socket in
the bound sock dir, and is reached through an in-sandbox TCP bridge on 127.0.0.1:PROXY_PORT (HTTPS_PROXY).
Anything not named above is not in the mount namespace.

Usage::

    home = prepare_home(work / "home")
    proxy = EgressProxy(proxy_sock_path(sock_dir), log_path=work / "refusals.log").start()
    cmd = bwrap_prefix(ws, sock_dir, home, {"MY_VAR": "x"}, extra_ro=[data_dir]) + [str(claude_binary()), "-p", "..."]

Proof: lib/tests/test_sandbox.py (escape tests through the real bwrap invocation).

Threat model and known limits
-----------------------------
Decided by MGR, 2026-12-07: the sandbox guards against HONEST leak paths, i.e. what a cooperative agent
might plausibly do while trying to solve the task: search the filesystem, `git clone` the research repo from
the loopback GitLab, query local services (docker/podman sockets, loopback ports, LAN). It is NOT designed
against adversarial agents. Known limits from the final verification
(monorepo/Q1W3-AQ-REVIEW-N3-REVIEW-FINDINGS):

- D10 (adversarial-only): the allowed egress (api.anthropic.com:443 for claude; daily-cloudcode-pa.googleapis.com
  and www.googleapis.com :443 for agy) is a data path out, and the sandboxed access token is agent-readable
  (stripped of its refresh token, but usable until it expires).
- agy (Q1W4): credentials live in ~/.gemini/antigravity-cli/antigravity-oauth-token (access_token +
  refresh_token, ~1h life, rewritten by agy whenever it refreshes) and ~/.config/antigravity/credential-user-scope
  (a scope id). The sandbox gets both, with the refresh_token removed, so nothing inside can refresh, and a
  refresh can never rotate or overwrite the real credentials; an expiring token is refreshed OUTSIDE by one
  real `agy -p` call (`prepare_agy_home`) and the run needs the remaining life to cover its timeout. Everything
  else under ~/.gemini (163G of conversation history, brain, settings with trusted workspaces) is absent; agy
  starts fresh and works without it. The oracle model call (agy, hydrogen) stays outside the sandbox.
- agy telemetry/avatar/auto-update hosts (play.googleapis.com, aicode.googleapis.com, lh3.googleusercontent.com,
  the antigravity-cli auto-updater Cloud Run host) are refused; agy still succeeds. The refusal log shows them.
- agy and the proxy: HTTPS_PROXY is honoured by the Go binary; if it ever stopped honouring it the run would
  fail closed (no route), not leak.
- D11 (metadata only): /sys/class/net shows host interface names and MACs.
- /etc/hosts still resolves `devhost` (and friends), but nothing is reachable: there is no route and the proxy
  refuses everything except the allowlist.
- Adversarial-only classes the design does not try to stop: X11 or other local-socket injection through a
  path the caller binds in, kernel or bwrap escapes (shared host kernel), timing/side channels, and anything
  the caller names in extra_ro/extra_rw/sock_dir (those are reachable by construction).
"""

from __future__ import annotations

import ipaddress
import json
import os
import select
import shutil
import socket
import socketserver
import threading
import time
from collections.abc import Iterable
from pathlib import Path

BWRAP = "/usr/bin/bwrap"
REAL_HOME = Path(os.path.expanduser("~"))
MIN_TOKEN_LIFE_S = 3600
MIN_AGY_TOKEN_LIFE_S = 600  # callers pass timeout + margin; agy access tokens live ~1h


def claude_binary() -> Path:
    return (REAL_HOME / ".local" / "bin" / "claude").resolve()


def agy_binary() -> Path:
    return (REAL_HOME / ".local" / "bin" / "agy").resolve()


def node_root() -> Path | None:
    import shutil as _sh

    n = _sh.which("node")
    return Path(n).resolve().parent.parent if n else None


def prepare_codex_home(sbx_home: Path, account: Path) -> Path:
    """Seed only file-based login in the disposable home. Never mount the account directory."""
    target = sbx_home / ".codex-vixkings"
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    auth = json.loads((account / "auth.json").read_text())
    # Prevent a disposable login from rotating the real account's refresh token.
    auth.pop("OPENAI_API_KEY", None)
    auth["tokens"]["refresh_token"] = ""
    with open(target / "auth.json", "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        json.dump(auth, f)
    bin_dir = sbx_home / ".local/bin"
    bin_dir.mkdir(parents=True)
    shutil.copy2(REAL_HOME / ".local/bin/codex-vix", bin_dir / "codex-vix")
    (bin_dir / "codex").symlink_to(codex_binary())
    return sbx_home


def codex_binary() -> Path:
    # Devhost installs the Codex npm package beside node. Avoid the host shell wrapper in bwrap.
    root = node_root()
    if root is None:
        raise RuntimeError("Codex requires the node installation on devhost")
    binary = root / "bin/codex"
    if not binary.is_file():
        raise RuntimeError(f"missing Codex CLI: {binary}")
    return binary


def prepare_home(sbx_home: Path) -> Path:
    """Throwaway HOME holding only claude auth. The refresh token is NOT copied: a refresh inside
    the sandbox would rotate it and could log out the real session; the run must finish on the
    access token alone."""
    sbx_home = Path(sbx_home)
    if sbx_home.exists():
        shutil.rmtree(sbx_home)
    (sbx_home / ".claude").mkdir(parents=True)
    creds = json.loads((REAL_HOME / ".claude" / ".credentials.json").read_text(encoding="utf-8"))["claudeAiOauth"]
    life = creds.get("expiresAt", 0) / 1000 - time.time()
    if life < MIN_TOKEN_LIFE_S:
        raise RuntimeError(f"claude access token expires in {life:.0f}s (<{MIN_TOKEN_LIFE_S}s); refresh the real session first")
    creds = {k: v for k, v in creds.items() if k not in ("refreshToken", "refreshTokenExpiresAt")}
    cred_path = sbx_home / ".claude" / ".credentials.json"
    cred_path.write_text(json.dumps({"claudeAiOauth": creds}), encoding="utf-8")
    os.chmod(cred_path, 0o600)
    (sbx_home / ".claude.json").write_text(
        json.dumps({"hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5, "autoUpdates": False}), encoding="utf-8"
    )
    return sbx_home


def _agy_token_life_s(token_path: Path) -> float:
    """Seconds of life left on the agy access token (-inf if unreadable)."""
    import re
    from datetime import datetime

    try:
        exp = json.loads(token_path.read_text(encoding="utf-8"))["token"]["expiry"]
        exp = re.sub(r"(\.\d{6})\d+", r"\1", exp)  # nanosecond fractions
        return datetime.fromisoformat(exp).timestamp() - time.time()
    except Exception:  # noqa: BLE001
        return float("-inf")


_AGY_REFRESH_LOCK = threading.Lock()
MAX_AGY_REFRESH_WAIT_S = 1500


def _real_agy_ping() -> None:
    import subprocess

    subprocess.run(
        [str(agy_binary()), "--model", "gemini-4-hydrogen-medium", "--disable-slash-commands", "-p", "reply ok"],
        capture_output=True, text=True, timeout=120, check=False,
    )


def _refresh_real_agy_token(real_token: Path, min_life_s: float) -> None:
    """Leave the REAL token with >= min_life_s of life if possible. A real `agy -p` call (outside the sandbox)
    refreshes only a token that is expired or about to expire, so a token that is valid but short (e.g. 10 min
    left) is waited out until it expires, then one real call refreshes it. One refresher at a time."""
    with _AGY_REFRESH_LOCK:
        if _agy_token_life_s(real_token) >= min_life_s:
            return
        _real_agy_ping()
        life = _agy_token_life_s(real_token)
        if life < min_life_s and 0 < life <= MAX_AGY_REFRESH_WAIT_S:
            print(f"agy token has {life:.0f}s left (<{min_life_s:.0f}s); waiting for it to expire, then refreshing", flush=True)
            time.sleep(life + 5)
            _real_agy_ping()


def prepare_agy_home(sbx_home: Path, min_life_s: float = MIN_AGY_TOKEN_LIFE_S, *, refresh: bool = True) -> Path:
    """Throwaway HOME holding only agy auth: the oauth token file (refresh_token removed, so a refresh inside
    the sandbox is impossible and cannot rotate the real credentials) and the credential-user-scope id.

    If the real access token has less than min_life_s left, one real `agy -p 'reply ok'` runs OUTSIDE the
    sandbox first (the real agy refreshes the real token), then the life is re-checked."""
    sbx_home = Path(sbx_home)
    real_dir = REAL_HOME / ".gemini" / "antigravity-cli"
    real_token = real_dir / "antigravity-oauth-token"
    if refresh:
        _refresh_real_agy_token(real_token, min_life_s)
    life = _agy_token_life_s(real_token)
    if life < min_life_s:
        raise RuntimeError(f"agy access token has {life:.0f}s left (<{min_life_s:.0f}s); refresh the real session first")
    if sbx_home.exists():
        shutil.rmtree(sbx_home)
    sbx_dir = sbx_home / ".gemini" / "antigravity-cli"
    sbx_dir.mkdir(parents=True)
    data = json.loads(real_token.read_text(encoding="utf-8"))
    data["token"] = {k: v for k, v in data["token"].items() if k != "refresh_token"}
    out = sbx_dir / "antigravity-oauth-token"
    out.write_text(json.dumps(data), encoding="utf-8")
    os.chmod(out, 0o600)
    scope = REAL_HOME / ".config" / "antigravity" / "credential-user-scope"
    if scope.exists():
        (sbx_home / ".config" / "antigravity").mkdir(parents=True)
        shutil.copy2(scope, sbx_home / ".config" / "antigravity" / "credential-user-scope")
    return sbx_home


def _resolv_binds() -> list[str]:
    """DNS needs /etc/resolv.conf; on systemd-resolved hosts it is a symlink into /run. Bind back just that
    target file (read-only), never its directory, so io.systemd.Resolve sockets stay masked."""
    p = Path("/etc/resolv.conf")
    if not p.is_symlink():
        return []
    target = Path(os.path.realpath(p))
    if not str(target).startswith("/run/") or not target.is_file():
        return []
    return ["--ro-bind", str(target), str(target)]


def proxy_sock_path(sock_dir: Path) -> Path:
    return Path(sock_dir) / PROXY_SOCK_NAME


NODE_MASKS = ("lib/node_modules/@monorepo", "lib/node_modules/@vendor-pkg")


def bwrap_prefix(
    ws: Path,
    sock_dir: Path,
    sbx_home: Path,
    extra_env: dict[str, str] | None = None,
    *,
    extra_ro: Iterable[Path | str] = (),
    extra_rw: Iterable[Path | str] = (),
    runner: str = "claude",
    private_root: bool = False,
) -> list[str]:
    """Prefix command; append the program + args. EgressProxy must be listening on proxy_sock_path(sock_dir).

    ws: rw workspace (also the cwd). sock_dir: rw dir holding the proxy socket and any oracle socket.
    sbx_home: throwaway HOME from prepare_home(). extra_ro / extra_rw: further paths bound at the same
    location read-only / read-write (must exist). extra_env: added to the cleared environment.
    runner: claude binds its install, agy binds its binary, codex uses the CLI in the bound node installation.
    """
    if runner not in ("claude", "agy", "codex"):
        raise ValueError(f"unknown runner {runner!r}")
    ws, sock_dir, sbx_home = (Path(p).resolve() for p in (ws, sock_dir, sbx_home))
    real_claude_dir = claude_binary().parent.parent  # .../share/claude
    args = [BWRAP, "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-net",
            "--die-with-parent", "--new-session"]
    if private_root:
        # Start with bwrap's empty root. A custom work-dir may live outside the usual /tmp or /home.
        for path in ("/usr/bin", "/usr/lib", "/usr/lib64", "/usr/share/ca-certificates",
                     "/etc/ssl/certs", "/etc/passwd", "/etc/group", "/etc/nsswitch.conf"):
            args += ["--ro-bind", path, path]
        for name in ("bin", "lib", "lib64"):
            args += ["--symlink", f"usr/{name}", f"/{name}"]
    else:
        args += ["--ro-bind", "/", "/"]
        for path in ("/home", "/mnt", "/root", "/srv", "/opt", "/var/tmp", "/run",
                     "/var/opt", "/var/snap", "/var/lib/docker", "/var/lib/containerd"):
            args += ["--tmpfs", path]
    args += ["--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
             "--bind", str(sbx_home), str(REAL_HOME)]
    if runner == "claude":
        args += ["--ro-bind", str(claude_binary().parent.parent), str(real_claude_dir)]
    elif runner == "agy":
        args += ["--ro-bind", str(agy_binary()), str(agy_binary())]
    nr = node_root()
    if private_root and nr:
        args += ["--ro-bind", str(nr / "bin/node"), str(nr / "bin/node")]
        if runner == "codex":
            package = nr / "lib/node_modules/@openai/codex"
            args += ["--ro-bind", str(package), str(package),
                     "--symlink", str(codex_binary().resolve()), str(codex_binary())]
    elif nr and str(nr).startswith(str(REAL_HOME)):
        args += ["--ro-bind", str(nr), str(nr)]
        # The node root's global node_modules hold @monorepo/frontier-viewer, which bundles the real Frontier
        # engine (found by the frontier-plan-engine prep, cee4c5b): an honest leak path for any Frontier-derived
        # benchmark. Mask it, and @vendor-pkg (proprietary packages have no business in a research sandbox).
        for m in NODE_MASKS:
            if (nr / m).exists():
                args += ["--tmpfs", str(nr / m)]
    socket_mount = "--ro-bind" if private_root else "--bind"
    args += ["--bind", str(ws), str(ws), socket_mount, str(sock_dir), str(sock_dir)]
    for p in extra_ro:
        args += ["--ro-bind", str(Path(p).resolve()), str(Path(p).resolve())]
    for p in extra_rw:
        args += ["--bind", str(Path(p).resolve()), str(Path(p).resolve())]
    proxy_url = f"http://127.0.0.1:{PROXY_PORT}"
    env = {
        "HOME": str(REAL_HOME),
        "PATH": f"{nr / 'bin' if nr else ''}:/usr/local/bin:/usr/bin:/bin",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "TERM": "dumb",
        "TMPDIR": "/tmp",
        "HTTPS_PROXY": proxy_url, "HTTP_PROXY": proxy_url, "https_proxy": proxy_url, "http_proxy": proxy_url,
        "ALL_PROXY": "", "NO_PROXY": "", "no_proxy": "",
        **({"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"} if runner == "claude" else {}),
        **(extra_env or {}),
    }
    args += ["--clearenv"]
    for k, v in env.items():
        args += ["--setenv", k, v]
    # bootstrap: start the bridge (inside the netns), then exec the caller's command as "$@"
    args += ["--chdir", str(ws), "--", "/bin/sh", "-c", _BOOT, "sbx", _BRIDGE, str(PROXY_PORT), str(proxy_sock_path(sock_dir))]
    return args


# ---------------------------------------------------------------------------------------------
# D9 network confinement
# ---------------------------------------------------------------------------------------------
PROXY_PORT = 3128
PROXY_SOCK_NAME = "proxy.sock"

# host -> reason. Only what a real `claude -p` run proved necessary (see README / commit message).
ALLOWED_HOSTS: dict[str, str] = {
    "api.anthropic.com": "Messages API (model calls); the only endpoint a run needs",
}
# agy: only what a real `agy --model gemini-4-neon-medium -p 'reply ok'` run proved necessary (probed by starting
# with an empty allowlist and adding hosts until the run succeeded; every other host it tried is refused).
AGY_ALLOWED_HOSTS: dict[str, str] = {
    "daily-cloudcode-pa.googleapis.com": "Cloud Code Assist API: eligibility check (loadCodeAssist) and model calls",
    "www.googleapis.com": "OAuth userinfo lookup in agy's eligibility check (run fails with Forbidden without it)",
}
# Observed in a real agy run and deliberately NOT allowed (all refused, run succeeds): play.googleapis.com (usage
# telemetry), aicode.googleapis.com (telemetry), lh3.googleusercontent.com (profile avatar),
# antigravity-cli-auto-updater-974169037036.us-central1.run.app (self-update check).


def allowed_hosts_for(runner: str) -> dict[str, str]:
    if runner == "codex":
        return {"chatgpt.com": "Codex ChatGPT model endpoint"}
    return AGY_ALLOWED_HOSTS if runner == "agy" else ALLOWED_HOSTS


# Observed in a real `claude -p 'reply ok'` run and deliberately NOT allowed: mcp-proxy.anthropic.com:443
# (claude.ai connector MCP lookup; refused, run succeeds, and it would be an outbound data path).
ALLOWED_PORTS = {443}


class _ProxyHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        srv: "EgressProxy" = self.server  # type: ignore[assignment]
        try:
            line = self.rfile.readline(8192).decode("latin-1").strip()
            while True:  # drain headers
                h = self.rfile.readline(8192)
                if h in (b"\r\n", b"\n", b""):
                    break
            parts = line.split()
            if len(parts) != 3 or parts[0].upper() != "CONNECT":
                srv.refuse(line, "not CONNECT")
                return self._status(405, "Method Not Allowed")
            host, _, port_s = parts[1].rpartition(":")
            host = host.strip("[]").lower().rstrip(".")
            if not port_s.isdigit() or not host:
                srv.refuse(line, "bad authority")
                return self._status(400, "Bad Request")
            port = int(port_s)
            if host not in srv.allowed_hosts or port not in ALLOWED_PORTS:
                srv.refuse(f"{host}:{port}", "not allowlisted")
                return self._status(403, "Forbidden")
            upstream = srv.dial(host, port)
        except Exception as exc:  # noqa: BLE001
            srv.refuse(repr(exc), "error")
            return self._status(502, "Bad Gateway")
        try:
            self._status(200, "Connection Established")
            self._pipe(self.connection, upstream)
        finally:
            upstream.close()

    def _status(self, code: int, text: str) -> None:
        try:
            self.wfile.write(f"HTTP/1.1 {code} {text}\r\n\r\n".encode())
            self.wfile.flush()
        except OSError:
            pass

    @staticmethod
    def _pipe(a: socket.socket, b: socket.socket) -> None:
        socks = [a, b]
        while True:
            r, _, _ = select.select(socks, [], [], 600)
            if not r:
                return
            for s_ in r:
                try:
                    data = s_.recv(65536)
                except OSError:
                    return
                if not data:
                    return
                (b if s_ is a else a).sendall(data)


class EgressProxy(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """Allowlisting HTTPS CONNECT proxy on a unix socket. Runs OUTSIDE the sandbox (resolves DNS itself)."""

    daemon_threads = True

    def __init__(self, sock_path: Path, allowed_hosts: dict[str, str] | None = None, log_path: Path | None = None):
        self.sock_path = Path(sock_path)
        self.allowed_hosts = {h.lower() for h in (allowed_hosts if allowed_hosts is not None else ALLOWED_HOSTS)}
        self.log_path = log_path
        self.refusals: list[str] = []
        self.allowed_log: list[str] = []
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.sock_path.exists():
            self.sock_path.unlink()
        super().__init__(str(self.sock_path), _ProxyHandler)
        os.chmod(self.sock_path, 0o600)

    def dial(self, host: str, port: int) -> socket.socket:
        """Resolve outside the sandbox and refuse non-global addresses (DNS-rebinding to loopback/LAN)."""
        last: Exception | None = None
        for fam, typ, proto, _, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
            if not ipaddress.ip_address(addr[0]).is_global:
                last = PermissionError(f"{host} resolves to non-global {addr[0]}")
                continue
            try:
                s_ = socket.socket(fam, typ, proto)
                s_.settimeout(15)
                s_.connect(addr)
                s_.settimeout(None)
                self.allowed_log.append(f"{host}:{port}")
                return s_
            except OSError as exc:
                last = exc
        raise last or OSError("no address")

    def refuse(self, what: str, why: str) -> None:
        msg = f"REFUSED {what} ({why})"
        self.refusals.append(msg)
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%FT%T')} {msg}\n")

    def start(self) -> "EgressProxy":
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
        self.sock_path.unlink(missing_ok=True)


# In-sandbox bridge: listens on 127.0.0.1:PROXY_PORT, forwards bytes to the proxy unix socket. Daemonises
# once the listener is up so the bootstrap can proceed. Runs via `python3 -c` (nothing to bind in).
_BRIDGE = r'''
import os, select, socket, sys, threading
port, path = int(sys.argv[1]), sys.argv[2]
ls = socket.socket(); ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
ls.bind(("127.0.0.1", port)); ls.listen(64)
if os.fork(): os._exit(0)
os.setsid()
def pipe(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d: break
            b.sendall(d)
    except OSError: pass
    for x in (a, b):
        try: x.shutdown(socket.SHUT_RDWR)
        except OSError: pass
def serve(c):
    u = socket.socket(socket.AF_UNIX)
    try: u.connect(path)
    except OSError: c.close(); return
    threading.Thread(target=pipe, args=(u, c), daemon=True).start()
    pipe(c, u); c.close(); u.close()
while True:
    c, _ = ls.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
'''
_BOOT = '/usr/bin/python3 -c "$1" "$2" "$3" || exit 97; shift 3; exec "$@"'
