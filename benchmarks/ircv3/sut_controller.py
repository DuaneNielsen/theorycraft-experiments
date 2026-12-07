"""Custom irctest server controller for the IRCv3 Chat Room Server benchmark.

Supports two modes via environment variables set by `score.py`:
- SUT mode (`IRCV3_ORACLE_MODE` unset or `"0"`): spawns the standalone server
  binary at `IRCV3_SUT_BIN` on an isolated ephemeral localhost port and fresh
  temporary data directory per test, enabling race-free `pytest -n auto`.
- Oracle mode (`IRCV3_ORACLE_MODE=ergo`): spawns `ergo` at `IRCV3_SUT_BIN`
  with the EXACT SAME declared capabilities, optional behaviors, and ISUPPORT
  contract as `SutServerController`.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Optional, Type

from irctest import patma
from irctest.basecontrollers import BaseServerController, DirectoryBasedController
from irctest.controllers.ergo import ErgoController
from irctest.specifications import Capabilities, OptionalBehaviors

# Exact capability, optional-behavior, and ISUPPORT contract shared by both
# SutServerController and ErgoOracleController.
# Note: `userhost-in-names` is also required by `spec.md` and exercised by
# `irctest/server_tests/cap.py` (it is not an enum member of `Capabilities`).
BENCH_CAPABILITIES = frozenset(
    (
        Capabilities.AWAY_NOTIFY,
        Capabilities.ECHO_MESSAGE,
        Capabilities.MESSAGE_TAGS,
        Capabilities.MULTI_PREFIX,
        Capabilities.SERVER_TIME,
        Capabilities.SETNAME,
    )
)

BENCH_OPTIONAL_BEHAVIORS = frozenset(
    (
        OptionalBehaviors.BAN_EXCEPTION_MODE,
        OptionalBehaviors.CAP_REQ_MINUS,
        OptionalBehaviors.INVITE_OVERRIDES_LIMIT,
        OptionalBehaviors.MULTI_JOIN,
        OptionalBehaviors.MULTI_KICK,
        OptionalBehaviors.MULTI_PRIVMSG,
    )
)

BENCH_ISUPPORT = {
    "CASEMAPPING": "ascii",
    "MONITOR": patma.ANYSTR,
    "PREFIX": patma.StrRe(r"\(.*o.*v.*\).*@.*\+.*"),
    "TARGMAX": patma.ANYSTR,
    "UTF8ONLY": None,
}


class SutServerController(BaseServerController, DirectoryBasedController):
    """Spawns a standalone IRCv3 server binary on an ephemeral port per test."""

    software_name = "SUT-IRCv3"
    _port_wait_interval = 0.01
    supports_sts = False
    supported_sasl_mechanisms: set[str] = set()

    capabilities = BENCH_CAPABILITIES
    optional_behaviors = BENCH_OPTIONAL_BEHAVIORS
    isupport = BENCH_ISUPPORT

    def run(
        self,
        hostname: str,
        port: int,
        *,
        password: Optional[str],
        ssl: bool,
        run_services: bool,
        faketime: Optional[str],
        config: Optional[Any] = None,
        websocket_hostname: Optional[str] = None,
        websocket_port: Optional[int] = None,
    ) -> None:
        if ssl:
            raise NotImplementedError("TLS tests are excluded from the pinned IRCv3 benchmark")
        if run_services:
            raise NotImplementedError("Services tests are excluded from the pinned IRCv3 benchmark")

        self.create_config()
        assert self.directory is not None

        bin_path = os.environ.get("IRCV3_SUT_BIN", "")
        if not bin_path or not Path(bin_path).is_file():
            raise RuntimeError(f"IRCV3_SUT_BIN is not a valid executable file: {bin_path!r}")

        self.hostname = hostname
        self.port = port

        env = dict(os.environ)
        env["HOST"] = hostname
        env["PORT"] = str(port)
        env["IRC_HOST"] = hostname
        env["IRC_PORT"] = str(port)
        env["IRC_DATA_DIR"] = str(self.directory)
        env["IRC_SERVER_NAME"] = "My.Little.Server"
        if password is not None:
            env["IRC_PASSWORD"] = password
        else:
            env.pop("IRC_PASSWORD", None)

        cmd = [
            bin_path,
            "--host",
            hostname,
            "--port",
            str(port),
            "--data-dir",
            str(self.directory),
        ]
        if password is not None:
            cmd.extend(["--password", password])

        assert self.proc is None
        self.proc = self.execute(cmd, env=env)


class ErgoOracleController(ErgoController):
    """Ergo reference oracle constrained to the exact same pinned contract."""

    software_name = "Ergo-Oracle"
    capabilities = BENCH_CAPABILITIES
    optional_behaviors = BENCH_OPTIONAL_BEHAVIORS
    isupport = BENCH_ISUPPORT

    def _ergo_bin(self) -> str:
        return os.environ.get("IRCV3_SUT_BIN") or "ergo"

    def run(
        self,
        hostname: str,
        port: int,
        *,
        password: Optional[str],
        ssl: bool,
        run_services: bool,
        faketime: Optional[str],
        config: Optional[Any] = None,
        websocket_hostname: Optional[str] = None,
        websocket_port: Optional[int] = None,
    ) -> None:
        ergo_dir = str(Path(self._ergo_bin()).resolve().parent)
        path_parts = os.environ.get("PATH", "").split(os.pathsep)
        if ergo_dir not in path_parts:
            os.environ["PATH"] = ergo_dir + os.pathsep + os.environ.get("PATH", "")
        super().run(
            hostname,
            port,
            password=password,
            ssl=ssl,
            run_services=run_services,
            faketime=faketime,
            config=config,
            websocket_hostname=websocket_hostname,
            websocket_port=websocket_port,
        )

    def _start(self) -> None:
        args = [self._ergo_bin(), "run", "--conf", str(self._config_path)]
        if not self.debug_mode:
            args.append("--quiet")
        self.proc = self.execute(args)


def get_irctest_controller_class() -> Type[BaseServerController]:
    if os.environ.get("IRCV3_ORACLE_MODE", "").lower() == "ergo":
        return ErgoOracleController
    return SutServerController
