"""Deterministic literature-discovery mechanisms for the Q4 fair re-test (Q4_FAIR_DESIGN.md section 4).

One module per mechanism, each registered as a `lit_search.py` subcommand. A module defines:

  NAME              the subcommand (e.g. "snowball")
  ARM               the run_bench arm it treats (e.g. "th111_snowball")
  THEORY            the Theorycraft theory id (e.g. "TH-111")
  RULE              one-line structural rule, shown by protocol-check
  PROMPT            the single instruction a treatment arm adds to the CONTROL prompt
  KEEP_LEGACY_RULE  True when the arm also keeps its Q4 call-count rule (TH-114 query refinement,
                    TH-115 verify-id audit)
  add_arguments(parser)               declare the subcommand's arguments
  run(args, ctx) -> dict              do the work; return the result recorded in the trace and printed.
                                      Keys: "inputs", "params", "counts", "ranked" (list, printed),
                                      optional "gpu_s" (float) and "display" (str, printed instead of ranked)
  structural_check(traces, workdir) -> list[str]
                                      missing structural steps over this task's traces (empty = ok)

The framework (lit_search.py + trace.py) writes the .mechanism/<NAME>-<n>.json trace, prints the
sentinel line around the output, and logs the call. A theory's builder edits only its own module
and its own test file.

This package is copied into every agent workspace next to lit_search.py, so it must never read
benchmark gold files or the verifier cache.
"""
from __future__ import annotations

import importlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

MODULES = ("snowball", "cocite_ppr", "lineage", "fulltext_rag", "rerank")

# Python with the mechanism dependencies (sentence-transformers, paper-qa, ...). The runner sets it
# for agent runs; lit_search.py re-executes a mechanism subcommand under it.
MECH_PYTHON_ENV = "LIT_SEARCH_MECH_PYTHON"
# OpenAI-compatible base URL of the local llama-server (Qwen3.5-9B) used by fulltext-rag under Q4_MECH_MODELS=v1.
LLM_BASE_ENV = "LIT_SEARCH_LLM_BASE"
LLM_BASE_DEFAULT = "http://127.0.0.1:8095/v1"


# Q4-T23 bake-off: which model set the mechanisms use. "v2" (default) = no local model: GPT-6-Luna
# (codex-vix) does every model step (listwise relevance scoring instead of embeddings / reranker, RCS judge); "v1" =
# the earlier nomic + Qwen3.5-9B llama-server + OpenScholar reranker, kept so earlier runs reproduce.
MODELS_ENV = "Q4_MECH_MODELS"
MODELS_DEFAULT = "v2"


def models_version() -> str:
    v = os.environ.get(MODELS_ENV, "").strip().lower() or MODELS_DEFAULT
    if v not in ("v1", "v2"):
        raise ValueError(f"{MODELS_ENV} must be v1 or v2 (got {v!r})")
    return v


def llm_base_url() -> str:
    return os.environ.get(LLM_BASE_ENV, "").strip() or LLM_BASE_DEFAULT


@dataclass
class MechanismContext:
    """What a mechanism's run() gets besides its CLI args."""

    workdir: Path
    api: ModuleType            # the running lit_search module: resolve_work, _http_get, OPENALEX_API, ...
    question: str = ""         # TASK.json "question" in the workspace ("" when absent)
    task_id: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


_LOADED: dict[str, ModuleType] = {}
# Shared support modules every mechanism may import; a tool arm's workspace gets these plus its ONE mechanism module
# (th117.setup_workspace), so lit_search.py there exposes exactly that arm's subcommand (Q4SR3-03).
SHARED_MODULES = ("__init__", "llm", "embed", "trace")


def module_file(mod_name: str) -> Path:
    return Path(__file__).resolve().parent / f"{mod_name}.py"


def load_all(only: str | None = None) -> dict[str, ModuleType]:
    """Mechanism modules keyed by subcommand NAME, in MODULES order. A module whose file is not in this package copy
    is skipped (a tool arm's workspace holds only its own mechanism). only: keep just that subcommand NAME (the arm's
    .protocol.json mechanism), so a workspace never registers another arm's tool even if its file were present."""
    if not _LOADED:
        for mod_name in MODULES:
            if not module_file(mod_name).exists():
                continue
            mod = importlib.import_module(f"{__name__}.{mod_name}")
            _LOADED[mod.NAME] = mod
    if only:
        return {k: v for k, v in _LOADED.items() if k == only}
    return dict(_LOADED)


def module_name_of(name: str) -> str:
    """The module file stem of a mechanism subcommand NAME (e.g. "cocite-ppr" -> "cocite_ppr")."""
    return get(name).__name__.rsplit(".", 1)[-1]


def all_names() -> tuple[str, ...]:
    """Every mechanism subcommand NAME (module stem with '_' -> '-'), whether or not its file is in this copy."""
    return tuple(m.replace("_", "-") for m in MODULES)


def get(name: str) -> ModuleType:
    mods = load_all()
    if name not in mods:
        raise KeyError(f"unknown mechanism '{name}' (have {', '.join(mods)})")
    return mods[name]


def by_arm() -> dict[str, ModuleType]:
    return {m.ARM: m for m in load_all().values()}


def names() -> list[str]:
    return list(load_all())
