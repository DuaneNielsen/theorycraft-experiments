"""Keep the tests hermetic: no sign-in env from the caller's shell and no real keyring lookup.

LedgerClient reads machine credentials from the env and, failing that, from the keyring (`secret get`). A test that
wants either sets or stubs it explicitly.
"""
import pytest

AUTH_ENV = (
    "EMCP_LEDGER_TOKEN",
    "EMCP_LEDGER_CLIENT_ID",
    "EMCP_LEDGER_CLIENT_SECRET",
    "EMCP_LEDGER_TOKEN_URL",
    "EMCP_LEDGER_SCOPE",
    "EMCP_LEDGER_RESOURCE",
)


@pytest.fixture(autouse=True)
def _no_ledger_sign_in(monkeypatch):
    for name in AUTH_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("EMCP_LEDGER_KEYRING", "0")
