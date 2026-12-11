"""Keep the tests hermetic: no sign-in env from the caller's shell and no real token file.

LedgerClient reads a ready token from EMCP_LEDGER_TOKEN, then a token file (EMCP_LEDGER_TOKEN_FILE, else the default
under XDG_CONFIG_HOME / APPDATA / ~/.config). Every test gets an empty temp config dir and HOME, so none reads a real
token file; a test that wants a token writes one there.
"""
import pytest

AUTH_ENV = (
    "EMCP_LEDGER_TOKEN",
    "EMCP_LEDGER_TOKEN_FILE",
    "EMCP_LEDGER_CLIENT_ID",
    "EMCP_LEDGER_CLIENT_SECRET",
    "EMCP_LEDGER_TOKEN_URL",
    "EMCP_LEDGER_SCOPE",
    "EMCP_LEDGER_RESOURCE",
)


@pytest.fixture(autouse=True)
def _no_ledger_sign_in(monkeypatch, tmp_path):
    for name in AUTH_ENV:
        monkeypatch.delenv(name, raising=False)
    cfg = tmp_path / "config-home"
    cfg.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    monkeypatch.setenv("APPDATA", str(cfg))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
