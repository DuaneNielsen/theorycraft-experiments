"""Pytest configuration for IRCv3 Chat Room Server benchmark Codex SmolVM runs."""
import os


def pytest_configure(config):
    if os.environ.get("EXECUTOR") == "codex":
        os.environ.setdefault("CRUCIBLE_EXECUTOR", "codex")
