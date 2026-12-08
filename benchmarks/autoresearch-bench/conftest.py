"""Tests run on the v1 model set (nomic + Qwen3.5-9B llama-server + OpenScholar reranker) unless a test opts in:
the v2 default needs the embedding service on :8096 and paid Haiku calls, which unit tests must not touch."""
import pytest


@pytest.fixture(autouse=True)
def _v1_models_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("Q4_MECH_MODELS", "v1")
