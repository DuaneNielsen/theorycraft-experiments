"""Pinned irctest server_tests subset for the IRCv3 Chat Room Server benchmark.

Loaded as a pytest plugin (`-p pinned_suite`) by `score.py` so both the Oracle
(Ergo) and any SUT binary are evaluated against the exact same deterministic
set of tests with zero dynamic skips inflating pass rate.
"""
from __future__ import annotations

import socket
import time

import pytest

IRCTEST_PINNED_COMMIT = "7d5d761b7b67f9031daf7784e743d630def22a96"
PINNED_TOTAL = 186

# Per-call wall-clock deadline and socket timeout for ClientMock.getMessages so
# unresponsive or buggy SUTs fail fast instead of stalling until pytest-timeout.
GET_MESSAGES_DEADLINE_S = 2.5
GET_MESSAGES_SOCKET_TIMEOUT_S = 0.25

# Core RFC 1459 / RFC 2812 / Modern IRC + core IRCv3 server test modules.
PINNED_MODULES: tuple[str, ...] = (
    # Registration, connection lifecycle, ISUPPORT, framing, UTF-8
    "irctest/server_tests/connection_registration.py",
    "irctest/server_tests/pingpong.py",
    "irctest/server_tests/quit.py",
    "irctest/server_tests/isupport.py",
    "irctest/server_tests/away.py",
    "irctest/server_tests/buffering.py",
    "irctest/server_tests/utf8.py",
    # Channels, messaging, queries, presence
    "irctest/server_tests/channel.py",
    "irctest/server_tests/join.py",
    "irctest/server_tests/part.py",
    "irctest/server_tests/messages.py",
    "irctest/server_tests/topic.py",
    "irctest/server_tests/kick.py",
    "irctest/server_tests/invite.py",
    "irctest/server_tests/names.py",
    "irctest/server_tests/list.py",
    "irctest/server_tests/who.py",
    "irctest/server_tests/whois.py",
    "irctest/server_tests/whowas.py",
    "irctest/server_tests/lusers.py",
    "irctest/server_tests/time.py",
    "irctest/server_tests/monitor.py",
    # Channel modes (+o, +v, +b, +e, +i, +k, +l, +m, +n, +t, +s, MODE query)
    "irctest/server_tests/chmodes/operator.py",
    "irctest/server_tests/chmodes/ban.py",
    "irctest/server_tests/chmodes/key.py",
    "irctest/server_tests/chmodes/limit.py",
    "irctest/server_tests/chmodes/moderated.py",
    "irctest/server_tests/chmodes/no_external.py",
    "irctest/server_tests/chmodes/secret.py",
    "irctest/server_tests/chmodes/modeis.py",
    # Core IRCv3 capabilities
    "irctest/server_tests/cap.py",
    "irctest/server_tests/echo_message.py",
    "irctest/server_tests/message_tags.py",
    "irctest/server_tests/away_notify.py",
    "irctest/server_tests/multi_prefix.py",
    "irctest/server_tests/setname.py",
)

# Markers excluded across the pinned modules (deprecated, strict, implementation-
# specific, services/SASL, or out-of-scope extended caps / ISUPPORT extensions).
EXCLUDED_MARKERS: frozenset[str] = frozenset(
    (
        "deprecated",
        "strict",
        "implementation-specific",
        "Ergo",
        "Sable",
        "services",
        "batch",
        "labeled-response",
        "extended-monitor",
        "account-notify",
        "ELIST",
        "WHOX",
    )
)

# Specific node IDs (relative to vendor/irctest) excluded because they require
# OPER credentials, WHOX extensions, or optional behaviors outside our pinned
# contract. Matches both exact parametrized node IDs and base node IDs
# (nodeid.split("[")[0]).
EXCLUDED_NODEIDS: frozenset[str] = frozenset(
    (
        # Require hardcoded OPER credentials
        "irctest/server_tests/who.py::WhoTestCase::testWhoNickOper",
        "irctest/server_tests/who.py::WhoTestCase::testWhoNickAwayAndOper",
        "irctest/server_tests/whois.py::WhoisTestCase::testWhoisNumerics[oper]",
        "irctest/server_tests/lusers.py::LuserOpersTestCase::testLuserOpers",
        # WHOX extension tests not marked with pytest.mark.WHOX in upstream irctest
        "irctest/server_tests/who.py::WhoTestCase::testWhoxOneChar",
        "irctest/server_tests/who.py::WhoTestCase::testWhoxToken",
        # Optional behaviors not in our pinned contract (also unsupported by Ergo)
        "irctest/server_tests/invite.py::InviteTestCase::testInviteList",
        "irctest/server_tests/names.py::NamesTestCase::testNamesMultipleChannels2812",
    )
)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(session, config, items):
    """Filter collected items to the exact pinned benchmark subset."""
    kept = []
    for item in items:
        marker_names = {m.name for m in item.iter_markers()}
        if marker_names & EXCLUDED_MARKERS:
            continue
        if "skip" in marker_names:
            continue
        # We standardize on CASEMAPPING=ascii; exclude rfc1459 casemapping params
        if "[rfc1459" in item.nodeid:
            continue
        base_nodeid = item.nodeid.split("[", 1)[0]
        if item.nodeid in EXCLUDED_NODEIDS or base_nodeid in EXCLUDED_NODEIDS:
            continue
        kept.append(item)
    items[:] = kept


def pytest_configure(config) -> None:  # type: ignore[no-untyped-def]
    """Bound irctest's unbounded `getMessages` and `joinChannel` loops so buggy SUTs fail fast.

    1. Upstream `ClientMock.getMessages` loops forever on `socket.timeout` when
       `synchronize=True` or `assert_get_one=True` if the SUT drops a reply or
       sends malformed framing. Wrapping it with a 2.5s wall-clock deadline and
       0.25s socket timeout turns indefinite hangs into clean TimeoutErrors.
    2. Upstream `BaseServerTestCase.joinChannel` loops forever calling
       `getMessages()` (`PING synchronize...`) if the SUT fails to send a
       well-formed `JOIN` line. Capping at 5 sync rounds turns an infinite hang
       into a clean AssertionError without altering Oracle behavior.
    """
    from irctest import cases, client_mock
    from irctest.cases import CHANNEL_JOIN_FAIL_NUMERICS, ChannelJoinException
    from irctest.exceptions import ConnectionClosed
    from irctest.irc_utils import message_parser

    def _bounded_get_messages(  # type: ignore[no-untyped-def]
        self, synchronize: bool = True, assert_get_one: bool = False, raw: bool = False
    ):
        __tracebackhide__ = True
        if synchronize:
            token = "synchronize{}".format(time.monotonic())
            self.sendLine("PING {}".format(token))
        else:
            token = None
        got_pong = False
        data = b""
        (self.inbuffer, messages) = ([], self.inbuffer)
        conn = self.conn
        deadline = time.monotonic() + GET_MESSAGES_DEADLINE_S
        prev_timeout = conn.gettimeout()
        try:
            while not got_pong:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"getMessages({self.name!r}) exceeded {GET_MESSAGES_DEADLINE_S}s wall-clock deadline"
                    )
                conn.settimeout(min(remaining, GET_MESSAGES_SOCKET_TIMEOUT_S))
                try:
                    new_data = conn.recv(4096)
                except socket.timeout:
                    if not assert_get_one and not synchronize and data == b"":
                        return []
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"getMessages({self.name!r}) exceeded {GET_MESSAGES_DEADLINE_S}s wall-clock deadline"
                        )
                    if self.show_io:
                        print("{:.3f} {}: waiting…".format(time.time(), self.name))
                    continue
                except ConnectionResetError:
                    raise ConnectionClosed()
                else:
                    if not new_data:
                        raise ConnectionClosed()
                data += new_data
                if not new_data.endswith(b"\r\n"):
                    continue
                if not synchronize:
                    got_pong = True
                try:
                    decoded_data = data.decode()
                except UnicodeDecodeError:
                    print(
                        "{time:.3f}{ssl} S -> {client} - failed to decode: {data!r}".format(
                            time=time.time(),
                            ssl=" (ssl)" if self.ssl else "",
                            client=self.name,
                            data=data,
                        )
                    )
                    raise

                for line in decoded_data.split("\r\n"):
                    if line:
                        self.logReceivedLine(line)
                        message = message_parser.parse_message(line)
                        if message.command == "PONG" and token in message.params:
                            got_pong = True
                        elif (
                            synchronize
                            and message.command == "451"
                            and len(message.params) > 1
                            and message.params[1] == "PING"
                        ):
                            raise ValueError(
                                "Got '451 * PONG'. Did you forget synchronize=False?"
                            )
                        else:
                            if raw:
                                messages.append(line)  # type: ignore[arg-type]
                            else:
                                messages.append(message)
                data = b""
        except ConnectionClosed:
            if messages:
                return messages
            raise
        finally:
            try:
                conn.settimeout(prev_timeout)
            except OSError:
                pass
        return messages

    client_mock.ClientMock.getMessages = _bounded_get_messages  # type: ignore[method-assign]

    def _bounded_join_channel(self, client, channel: str) -> None:  # type: ignore[no-untyped-def]
        self.sendLine(client, f"JOIN {channel}")
        for _ in range(5):
            for msg in self.getMessages(client):
                if (
                    msg.command == "JOIN"
                    and 0 < len(msg.params)
                    and msg.params[0].lower() == channel.lower()
                ):
                    return
                if msg.command in CHANNEL_JOIN_FAIL_NUMERICS:
                    raise ChannelJoinException(msg.command, msg.params)
        raise AssertionError(
            f"joinChannel({channel!r}) timed out after 5 sync rounds: server never sent valid JOIN confirmation"
        )

    cases.BaseServerTestCase.joinChannel = _bounded_join_channel  # type: ignore[method-assign]
