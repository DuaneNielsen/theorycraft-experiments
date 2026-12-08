"""Shared similarity ranking for the mechanisms that rank candidates against the question, behind one interface.

Two model sets, chosen by the Q4_MECH_MODELS env switch (mechanisms.models_version(): "v2" default, "v1"):

  v1  nomic-ai/nomic-embed-text-v1.5 loaded in-process via sentence-transformers (needs the benchmark venv, GPU).
      Earlier runs used this; it stays selectable so they reproduce.
  v2  no embedder: GPT-6-Luna LISTWISE scoring (mechanisms/llm.py). One codex-vix call scores a batch of up to 60
      candidates 0-10 for the question; larger pools are split into at most 5 calls. similarity() returns score/10 with a
      1e-7-per-position tie-break, so equal scores keep the incoming order. Measured cost is in the mechanism trace.

Imported lazily by the mechanisms that rank by similarity to the question.
"""
from __future__ import annotations

import time
from typing import Any

MODEL_ID = "nomic-ai/nomic-embed-text-v1.5"  # v1
V2_MODEL_ID = "gpt-6-luna listwise"
_MODEL: Any = None
_CACHE: dict[tuple[str, str], float] = {}


def version() -> str:
    from mechanisms import models_version  # noqa: PLC0415

    return models_version()


def model_id() -> str:
    return V2_MODEL_ID if version() == "v2" else MODEL_ID


def model() -> Any:
    """The in-process v1 (nomic) SentenceTransformer."""
    global _MODEL
    if _MODEL is None:
        import torch
        from sentence_transformers import SentenceTransformer

        device = "cuda" if torch.cuda.is_available() else "cpu"
        _MODEL = SentenceTransformer(MODEL_ID, trust_remote_code=True, device=device)
    return _MODEL


def similarity(question: str, docs: list[str], batch_size: int = 32) -> tuple[list[float], float]:
    """Relevance of each doc to question under the active model set, and the seconds spent (GPU-seconds on v1)."""
    if not docs:
        return [], 0.0
    t0 = time.time()
    if version() == "v2":
        from mechanisms import llm  # noqa: PLC0415

        todo = [d for d in dict.fromkeys(docs) if (question, d) not in _CACHE]
        if todo:
            for d, s in zip(todo, llm.listwise_scores(question, todo)):
                _CACHE[(question, d)] = s
        return [_CACHE[(question, d)] / 10.0 - i * 1e-7 for i, d in enumerate(docs)], round(time.time() - t0, 3)
    m = model()
    q = m.encode(["search_query: " + question], normalize_embeddings=True)
    d = m.encode(["search_document: " + (x or "") for x in docs], normalize_embeddings=True, batch_size=batch_size)
    scores = (d @ q[0]).tolist()
    return [float(s) for s in scores], round(time.time() - t0, 3)
