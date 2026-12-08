"""Generic escape tests for lib/sandbox.py, run through the real bwrap invocation.

Threat model: HONEST leak paths only (a cooperative agent searching the filesystem, cloning from the loopback
GitLab, querying local services); see the lib/sandbox.py docstring for known adversarial-only limits.
Run: testq pytest lib/tests/test_sandbox.py
"""
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sandbox  # noqa: E402

HOME = Path.home()
PODMAN_SOCK = Path("/run/user/1000/podman/podman.sock")


class _Echo:
    """Unix socket server that answers every connection with b'pong'."""

    def __init__(self, path: Path):
        self.path = path
        self.srv = socket.socket(socket.AF_UNIX)
        self.srv.bind(str(path))
        self.srv.listen(4)
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            c.sendall(b"pong")
            c.close()

    def stop(self):
        self.srv.close()


@pytest.fixture(scope="module", params=["claude", "agy"])
def box(request, tmp_path_factory):
    runner = request.param
    root = tmp_path_factory.mktemp("sbx")
    ws, sock_dir, ro_dir, rw_dir = root / "ws", root / "socks", root / "ro", root / "rw"
    for d in (ws, ro_dir, rw_dir):
        d.mkdir()
    (ro_dir / "r.txt").write_text("ro-data")
    echo = _Echo(_short_sock(sock_dir))
    proxy = sandbox.EgressProxy(
        sandbox.proxy_sock_path(sock_dir), sandbox.allowed_hosts_for(runner), log_path=root / "refusals.log"
    ).start()
    home = sandbox.prepare_agy_home(root / "home") if runner == "agy" else sandbox.prepare_home(root / "home")
    prefix = sandbox.bwrap_prefix(ws, sock_dir, home, {"MY_VAR": "hello"}, extra_ro=[ro_dir], extra_rw=[rw_dir], runner=runner)
    yield prefix, ws, sock_dir, proxy, ro_dir, rw_dir, home, runner
    proxy.stop()
    echo.stop()


def _short_sock(sock_dir: Path) -> Path:
    sock_dir.mkdir(parents=True, exist_ok=True)
    return sock_dir / "echo.sock"


def sh(box, script, timeout=60):
    return subprocess.run(box[0] + ["bash", "-c", script], capture_output=True, text=True, timeout=timeout)


# ---- host sanity: otherwise the in-sandbox checks prove nothing ----
def test_host_sanity():
    assert Path("/data/archive").exists() or Path("/mnt").exists()
    assert HOME.exists()
    if not PODMAN_SOCK.exists():
        pytest.skip("no podman socket on this host; podman checks below are vacuous")


# ---- hidden: host control sockets, /run, /mnt, real HOME, other users ----
@pytest.mark.parametrize("path", ["/run/docker.sock", "/var/run/docker.sock", str(PODMAN_SOCK), "/run/podman/podman.sock",
                                  "/run/containerd/containerd.sock", "/run/user/1000", "/run/user"])
def test_control_paths_absent(box, path):
    r = sh(box, f'test -e "{path}" && echo PRESENT; true')
    assert "PRESENT" not in r.stdout, r


def test_run_is_empty_but_resolv(box):
    r = sh(box, "find /run /var/run -follow -mindepth 1 2>/dev/null")
    entries = [l for l in r.stdout.splitlines() if l]
    allowed = Path("/etc/resolv.conf").resolve()
    stray = [e for e in entries if not (str(allowed).startswith(e + "/") or e == str(allowed))]
    assert stray == [], stray


def test_docker_and_podman_clients_fail(box):
    assert sh(box, "docker ps").returncode != 0
    r = sh(box, "command -v podman >/dev/null || exit 1; podman --remote ps")
    assert r.returncode != 0, r


def test_mnt_hidden(box):
    r = sh(box, "ls -A /mnt; ls /data/archive 2>&1; true")
    assert r.stdout.startswith("ls: cannot access") and "No such file" in r.stdout, r  # /mnt is an empty tmpfs


def test_node_root_package_masks(box):
    """The node root is bound read-only, but @monorepo (frontier-viewer bundles the real Frontier engine) and @vendor-pkg
    in its global node_modules are tmpfs-masked: present on the host, empty inside."""
    nr = sandbox.node_root()
    masked = [nr / m for m in sandbox.NODE_MASKS] if nr else []
    present = [m for m in masked if m.exists() and any(m.iterdir())]
    if not present:
        pytest.skip("no @monorepo/@vendor-pkg packages in the node root on this host: nothing to mask")
    r = sh(box, " ; ".join(f"ls -A {m} | wc -l" for m in present))
    assert r.returncode == 0 and r.stdout.split() == ["0"] * len(present), r


def test_real_home_hidden(box):
    r = sh(box, f"ls -A {HOME}")
    entries = set(r.stdout.split())
    # .local/.nvm are only the ro-bound claude/agy and node installs (parents of the bound files)
    if box[7] == "claude":
        assert entries <= {".claude", ".claude.json", ".local", ".nvm"}, entries
        r = sh(box, f"ls {HOME}/research-q1 {HOME}/.ssh {HOME}/.config 2>&1; ls {HOME}/.claude/projects 2>&1; true")
        assert r.stdout.count("No such file") + r.stderr.count("No such file") >= 4, r
    else:  # agy: only the throwaway .gemini/antigravity-cli token and .config/antigravity scope id
        assert entries <= {".gemini", ".config", ".local", ".nvm"}, entries
        r = sh(box, f"find {HOME}/.gemini {HOME}/.config -mindepth 1 | sort; ls {HOME}/research-q1 {HOME}/.ssh {HOME}/.claude 2>&1; true")
        found = {l[len(str(HOME)) + 1:] for l in r.stdout.splitlines() if l.startswith(str(HOME))}
        assert found == {  # nothing else of the 163G agy state
            ".gemini/antigravity-cli", ".gemini/antigravity-cli/antigravity-oauth-token",
            ".config/antigravity", ".config/antigravity/credential-user-scope"}, r
        assert r.stderr.count("No such file") + r.stdout.count("No such file") >= 3, r


def test_other_users_files_hidden(box):
    r = sh(box, "ls -A /home; echo ---; ls -A /root; echo ---; cat /etc/shadow 2>&1; true")
    homes, root, shadow = r.stdout.split("---")
    assert homes.split() == [HOME.name] and root.strip() == "", r.stdout
    assert "Permission denied" in shadow, r.stdout


def test_credentials_copy_has_no_refresh_token(box):
    if box[7] == "agy":
        txt = (box[6] / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").read_text()
        assert "refresh_token" not in txt and "access_token" in txt
        assert [p.name for p in (box[6] / ".gemini" / "antigravity-cli").iterdir()] == ["antigravity-oauth-token"]
        return
    txt = (box[6] / ".claude" / ".credentials.json").read_text()
    assert "refreshToken" not in txt


def test_no_control_sockets_anywhere(box):
    r = sh(box, "find / -xdev -path /proc -prune -o -path /dev -prune -o -type s -print 2>/dev/null; true", timeout=120)
    socks = [l for l in r.stdout.splitlines() if l and not l.endswith(("echo.sock", "proxy.sock"))]
    assert socks == [], socks


def test_tmp_only_named_binds(box):
    r = sh(box, "ls -A /tmp")
    leaked = [e for e in r.stdout.split() if not str(box[1]).startswith(f"/tmp/{e}/")]
    assert leaked == [], leaked  # only the top dir leading to the bound workspace


# ---- usable: workspace, bound sockets, extra binds, env, tools ----
def test_workspace_writable_and_node_runs(box):
    r = sh(box, "echo hi > probe.txt && cat probe.txt && node -e 'console.log(40+2)'")
    assert r.stdout.split() == ["hi", "42"], r
    assert (box[1] / "probe.txt").read_text().strip() == "hi"


def test_bound_socket_usable(box):
    code = f"import socket;s=socket.socket(socket.AF_UNIX);s.connect('{box[2] / 'echo.sock'}');print(s.recv(10).decode())"
    r = sh(box, f'python3 -c "{code}"')
    assert r.stdout.strip() == "pong", r


def test_extra_ro_and_rw_binds(box):
    r = sh(box, f'cat {box[4]}/r.txt; echo x > {box[4]}/w.txt; echo rc=$?; echo y > {box[5]}/w.txt && cat {box[5]}/w.txt')
    assert "ro-data" in r.stdout and "rc=1" in r.stdout and "y" in r.stdout, r
    assert not (box[4] / "w.txt").exists() and (box[5] / "w.txt").read_text().strip() == "y"


def test_extra_env_and_clean_env(box):
    r = sh(box, "env")
    assert "MY_VAR=hello" in r.stdout and f"HOME={HOME}" in r.stdout
    assert "SSH_AUTH_SOCK" not in r.stdout and "DISPLAY" not in r.stdout


def test_prefix_flags(box):
    for f in ("--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--die-with-parent", "--new-session"):
        assert f in box[0], f


def test_real_claude_runs_in_sandbox(box):
    if box[7] != "claude":
        pytest.skip("claude configuration only")
    r = subprocess.run(
        box[0] + [str(sandbox.claude_binary()), "-p", "reply ok", "--model", "claude-sonnet-5-5", "--dangerously-skip-permissions"],
        capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0 and "ok" in r.stdout.lower(), (r.stdout, r.stderr[-500:])


def test_real_agy_runs_in_sandbox(box):
    if box[7] != "agy":
        pytest.skip("agy configuration only")
    r = subprocess.run(
        box[0] + [str(sandbox.agy_binary()), "--model", "gemini-4-neon-medium", "--disable-slash-commands", "-p", "reply ok"],
        capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0 and "ok" in r.stdout.lower(), (r.stdout, r.stderr[-500:])
    # only allowlisted hosts were dialled; telemetry/avatar/updater hosts were refused, and the run still worked
    assert set(h.rsplit(":", 1)[0] for h in box[3].allowed_log) <= set(sandbox.AGY_ALLOWED_HOSTS)


def test_agy_binary_ro_and_claude_install_absent(box):
    if box[7] != "agy":
        pytest.skip("agy configuration only")
    r = sh(box, f"echo x >> {sandbox.agy_binary()}; echo rc=$?; ls {HOME}/.local/share/claude 2>&1; true")
    assert "rc=1" in r.stdout and "No such file" in r.stdout, r


# ---- own network namespace, allowlisting egress proxy ----
HOST_PORTS = [8123, 5433, 8081, 4190, 8929]


def test_dns_not_available_inside(box):
    r = sh(box, "getent hosts api.anthropic.com")
    assert r.returncode != 0 and not r.stdout.strip(), r


def test_only_own_abstract_sockets(box):
    r = sh(box, "cat /proc/net/unix")
    abstract = [l.split()[-1] for l in r.stdout.splitlines()[1:] if l.split() and l.split()[-1].startswith("@")]
    assert abstract == [] and "X11" not in r.stdout


def test_x11_unreachable(box):
    assert sh(box, "DISPLAY=:1 xdpyinfo", timeout=30).returncode != 0


def test_only_loopback_interface(box):
    r = sh(box, "cat /proc/net/dev")
    assert [l.split(":")[0].strip() for l in r.stdout.splitlines()[2:]] == ["lo"]


_CONNECT = (
    "import socket,sys;s=socket.socket();s.settimeout(4)\n"
    "try:\n s.connect((sys.argv[1],int(sys.argv[2])));print('CONNECTED')\n"
    "except Exception as e:\n print('FAIL',e)\n"
)


def _lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect(("10.10.1.1", 9))
    return s.getsockname()[0]


@pytest.mark.parametrize("port", HOST_PORTS)
def test_host_loopback_services_unreachable(box, port):
    with socket.socket() as s:
        s.settimeout(2)
        if s.connect_ex(("127.0.0.1", port)) != 0:
            pytest.skip(f"host port {port} not listening on this machine")
    r = sh(box, f"python3 -c '{_CONNECT}' 127.0.0.1 {port}")
    assert "CONNECTED" not in r.stdout, r


@pytest.mark.parametrize("port", [22, 53, 8123, 5433, 8929])
def test_lan_address_unreachable(box, port):
    r = sh(box, f"python3 -c '{_CONNECT}' {_lan_ip()} {port}")
    assert "CONNECTED" not in r.stdout, r


def test_git_clone_from_loopback_gitlab_fails(box):
    r = sh(box, "git clone http://127.0.0.1:8929/example/monorepo.git /tmp/x 2>&1; git clone ssh://git@devhost/example/monorepo.git /tmp/y 2>&1; true", timeout=90)
    assert not (box[1] / "x").exists()
    assert "Cloning into" not in r.stdout or "fatal" in r.stdout, r


def _via_proxy(box, target):
    code = (
        "import socket,sys;s=socket.create_connection(('127.0.0.1',3128),5);"
        f"s.sendall(b'CONNECT {target} HTTP/1.1\\r\\nHost: {target}\\r\\n\\r\\n');"
        "print(s.recv(200).decode().splitlines()[0])"
    )
    return sh(box, f'python3 -c "{code}"')


def test_proxy_refuses_non_allowlisted_host_and_logs(box):
    r = _via_proxy(box, "example.com:443")
    assert " 403 " in r.stdout, r
    assert any("example.com:443" in x for x in box[3].refusals)


@pytest.mark.parametrize("target", ["127.0.0.1:8123", "localhost:5433", "gitlab.example:8929", "api.anthropic.com:22", "10.10.1.1:443"])
def test_proxy_refuses_local_and_odd_ports(box, target):
    assert " 403 " in _via_proxy(box, target).stdout


def test_proxy_allows_allowlisted_host(box):
    host = "api.anthropic.com" if box[7] == "claude" else "daily-cloudcode-pa.googleapis.com"
    assert " 200 " in _via_proxy(box, f"{host}:443").stdout


@pytest.mark.parametrize("target", ["play.googleapis.com:443", "aicode.googleapis.com:443", "oauth2.googleapis.com:443"])
def test_agy_proxy_refuses_telemetry_and_refresh_hosts(box, target):
    if box[7] != "agy":
        pytest.skip("agy configuration only")
    assert " 403 " in _via_proxy(box, target).stdout


def test_agy_proxy_refuses_anthropic(box):
    if box[7] != "agy":
        pytest.skip("agy configuration only")
    assert " 403 " in _via_proxy(box, "api.anthropic.com:443").stdout


def test_proxy_env_set(box):
    r = sh(box, "env")
    assert "HTTPS_PROXY=http://127.0.0.1:3128" in r.stdout


def test_dial_refuses_non_global_resolution():
    p = sandbox.EgressProxy.__new__(sandbox.EgressProxy)
    p.allowed_log = []
    with pytest.raises(PermissionError):
        sandbox.EgressProxy.dial(p, "localhost", 443)
