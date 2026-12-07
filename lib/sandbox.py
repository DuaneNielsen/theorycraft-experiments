"""bwrap sandbox for agent runs that must not reach references, hidden tests or host services.

Generic (Q1-Q4): build a bubblewrap command prefix with `bwrap_prefix()`, append the program and its
arguments, run it. Read-only root; /home, /mnt, /root, /srv, /opt, /var/tmp, /tmp, /run (=/var/run, so
/run/user/<uid>, docker, podman, containerd, systemd, dbus sockets) and other service dirs are replaced by
tmpfs. Only these are bound back: the workspace (rw), the sock dir (rw; oracle sockets plus the egress proxy
socket), a throwaway HOME holding only the claude access token (`prepare_home`), the claude install and node,
plus any caller-named `extra_ro` / `extra_rw` paths. The sandbox has its OWN empty network namespace
(--unshare-net): no host loopback/LAN services, no abstract X11 sockets. The only way out is an allowlisting
HTTPS CONNECT proxy (`EgressProxy`, api.anthropic.com:443 only) that runs outside, listens on a unix socket in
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

- D10 (adversarial-only): the allowed api.anthropic.com:443 egress is a data path out, and the sandboxed
  claude access token is agent-readable (stripped of its refresh token, but usable until it expires).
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


def claude_binary() -> Path:
    return (REAL_HOME / ".local" / "bin" / "claude").resolve()


def node_root() -> Path | None:
    import shutil as _sh

    n = _sh.which("node")
    return Path(n).resolve().parent.parent if n else None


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


def bwrap_prefix(
    ws: Path,
    sock_dir: Path,
    sbx_home: Path,
    extra_env: dict[str, str] | None = None,
    *,
    extra_ro: Iterable[Path | str] = (),
    extra_rw: Iterable[Path | str] = (),
) -> list[str]:
    """Prefix command; append the program + args. EgressProxy must be listening on proxy_sock_path(sock_dir).

    ws: rw workspace (also the cwd). sock_dir: rw dir holding the proxy socket and any oracle socket.
    sbx_home: throwaway HOME from prepare_home(). extra_ro / extra_rw: further paths bound at the same
    location read-only / read-write (must exist). extra_env: added to the cleared environment.
    """
    ws, sock_dir, sbx_home = (Path(p).resolve() for p in (ws, sock_dir, sbx_home))
    real_claude_dir = claude_binary().parent.parent  # .../share/claude
    args = [
        BWRAP, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
        "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-net", "--die-with-parent", "--new-session",
        "--tmpfs", "/home", "--tmpfs", "/mnt", "--tmpfs", "/root", "--tmpfs", "/srv", "--tmpfs", "/opt",
        "--tmpfs", "/var/tmp", "--tmpfs", "/tmp",
        # D1: host control sockets (docker, podman, containerd, systemd, dbus, ...) live under /run
        # (/var/run -> /run) and in a few /var service dirs; mask them all, bind back only resolv.conf.
        "--tmpfs", "/run", "--tmpfs", "/var/opt", "--tmpfs", "/var/snap", "--tmpfs", "/var/lib/docker",
        "--tmpfs", "/var/lib/containerd",
        "--bind", str(sbx_home), str(REAL_HOME),
        "--ro-bind", str(claude_binary().parent.parent), str(real_claude_dir),
    ]
    nr = node_root()
    if nr and str(nr).startswith(str(REAL_HOME)):
        args += ["--ro-bind", str(nr), str(nr)]
    args += ["--bind", str(ws), str(ws), "--bind", str(sock_dir), str(sock_dir)]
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
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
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
