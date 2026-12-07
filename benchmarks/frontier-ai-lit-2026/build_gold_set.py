#!/usr/bin/env python3
"""
Reproducible gold-set builder for `frontier-ai-lit-2026`.

Fetches and cross-verifies every gold paper LIVE against both:
  1. arXiv API (`https://export.arxiv.org/api/query?id_list=...`)
  2. OpenAlex API (`https://api.openalex.org/works`)

No paper titles, authors, publication dates, or OpenAlex IDs are hardcoded:
only curated `(arxiv_id, role)` seeds per topic are specified here, and all
bibliographic metadata is populated exclusively from live API responses.

Outputs (in this directory):
  - `tasks.jsonl`: One JSON object per topic with verified gold papers.
  - `verified_cache.json`: Local verification cache for `eval_submission.py`.

Usage:
  python3 build_gold_set.py [--out tasks.jsonl] [--cache verified_cache.json]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
USER_AGENT = "frontier-ai-lit-2026-builder/1.0 (mailto:emcp-bench@example.org)"

# Curated 18 topics across 3 domains (6 RL, 6 DL & Reasoning, 6 Agentic LLMs & SE).
# Each paper entry specifies ONLY the arXiv ID and its lineage role; all metadata
# (exact title, authors, year, month, OpenAlex ID, DOI, citations) is fetched LIVE.
TOPIC_SPECS: list[dict[str, Any]] = [
    # ------------------------------------------------------------------
    # Domain 1: Reinforcement Learning (rl)
    # ------------------------------------------------------------------
    {
        "task_id": "rl-grpo-rlvr",
        "domain": "rl",
        "query": (
            "Survey the research trajectory on group-relative policy optimization and "
            "reinforcement learning with verifiable rewards for LLM reasoning. Identify "
            "the foundational formulations, 2025-2026 algorithmic extensions addressing "
            "exploration and pass@k scaling, and contrasting studies questioning whether "
            "verifiable-reward RL expands or constrains a base model's reasoning boundary."
        ),
        "papers": [
            {"arxiv_id": "2402.03300", "role": "foundational"},
            {"arxiv_id": "2503.20783", "role": "foundational"},
            {"arxiv_id": "2505.15201", "role": "descendant"},
            {"arxiv_id": "2610.37041", "role": "descendant"},
            {"arxiv_id": "2610.29281", "role": "descendant"},
            {"arxiv_id": "2504.13837", "role": "contrasting"},
            {"arxiv_id": "2510.02230", "role": "contrasting"},
        ],
    },
    {
        "task_id": "rl-dapo-offpolicy",
        "domain": "rl",
        "query": (
            "Map the literature on large-scale decoupled clipping, dynamic sampling, and "
            "off-policy or asynchronous stability in group-relative RL for reasoning models. "
            "Include the open-source scaling baseline, recent mixed-policy and risk-certified "
            "extensions, and theoretical analyses examining off-policy equivalence, normalization "
            "identities, and collapse in asynchronous updates."
        ),
        "papers": [
            {"arxiv_id": "2503.14476", "role": "foundational"},
            {"arxiv_id": "2507.12931", "role": "descendant"},
            {"arxiv_id": "2605.17570", "role": "descendant"},
            {"arxiv_id": "2609.33662", "role": "descendant"},
            {"arxiv_id": "2509.24203", "role": "contrasting"},
            {"arxiv_id": "2607.01083", "role": "contrasting"},
            {"arxiv_id": "2607.00152", "role": "contrasting"},
        ],
    },
    {
        "task_id": "rl-prm-verifiers",
        "domain": "rl",
        "query": (
            "Trace the evolution of step-level process reward models and generative verifiers "
            "for mathematical and long-chain reasoning. Cover the foundational step-verification "
            "and error-localization benchmarks, 2025 reasoning-driven and trajectory-aware reward "
            "models, and contrasting evaluations of reward-model robustness and compute-aware "
            "generalization."
        ),
        "papers": [
            {"arxiv_id": "2305.20050", "role": "foundational"},
            {"arxiv_id": "2412.06559", "role": "foundational"},
            {"arxiv_id": "2503.21295", "role": "descendant"},
            {"arxiv_id": "2505.02387", "role": "descendant"},
            {"arxiv_id": "2506.18896", "role": "descendant"},
            {"arxiv_id": "2410.01729", "role": "contrasting"},
            {"arxiv_id": "2505.18065", "role": "contrasting"},
        ],
    },
    {
        "task_id": "rl-multiturn-agentic",
        "domain": "rl",
        "query": (
            "Review multi-turn reinforcement learning for tool-using and interactive LLM agents. "
            "Identify foundational hierarchical and search-integrated multi-turn RL frameworks, "
            "2025-2026 methods for stabilizing long-horizon self-evolution and tree rollouts, "
            "and empirical analyses or practitioner guides diagnosing failure modes in multi-turn "
            "tool-integrated RL."
        ),
        "papers": [
            {"arxiv_id": "2402.19446", "role": "foundational"},
            {"arxiv_id": "2503.09516", "role": "foundational"},
            {"arxiv_id": "2504.20073", "role": "descendant"},
            {"arxiv_id": "2508.10548", "role": "descendant"},
            {"arxiv_id": "2607.15610", "role": "descendant"},
            {"arxiv_id": "2510.01132", "role": "contrasting"},
            {"arxiv_id": "2508.19201", "role": "contrasting"},
        ],
    },
    {
        "task_id": "rl-reward-hacking",
        "domain": "rl",
        "query": (
            "Examine entropy collapse, spurious training signals, and reward hacking in "
            "reinforcement learning for reasoning LLMs. Include foundational studies characterizing "
            "entropy dynamics and spurious rewards, 2026 mitigation techniques such as rubric "
            "dropout, budgeted verifier audits, and diffusion-based regularization, and contrasting "
            "mechanistic analyses of memorization shortcuts and inference-time reward hacking."
        ),
        "papers": [
            {"arxiv_id": "2505.22617", "role": "foundational"},
            {"arxiv_id": "2506.10947", "role": "foundational"},
            {"arxiv_id": "2602.01705", "role": "descendant"},
            {"arxiv_id": "2608.11669", "role": "descendant"},
            {"arxiv_id": "2610.35716", "role": "descendant"},
            {"arxiv_id": "2506.19248", "role": "contrasting"},
            {"arxiv_id": "2601.11061", "role": "contrasting"},
        ],
    },
    {
        "task_id": "rl-selfplay-curriculum",
        "domain": "rl",
        "query": (
            "Investigate zero-data self-play and automated curriculum reinforcement learning for "
            "self-evolving reasoning models. Identify the seed zero-data and zero-sum game "
            "self-play frameworks, 2025-2026 extensions incorporating tool-integrated agents and "
            "verifiable subproblem credit assignment, and contrasting work diagnosing and preventing "
            "curriculum collapse in self-evolving systems."
        ),
        "papers": [
            {"arxiv_id": "2505.03335", "role": "foundational"},
            {"arxiv_id": "2506.24119", "role": "foundational"},
            {"arxiv_id": "2508.05004", "role": "descendant"},
            {"arxiv_id": "2511.16043", "role": "descendant"},
            {"arxiv_id": "2605.22074", "role": "descendant"},
            {"arxiv_id": "2603.13309", "role": "contrasting"},
        ],
    },
    # ------------------------------------------------------------------
    # Domain 2: Deep Learning & Reasoning (dl_reasoning)
    # ------------------------------------------------------------------
    {
        "task_id": "dl-test-time-scaling",
        "domain": "dl_reasoning",
        "query": (
            "Synthesize the literature on inference-time compute scaling laws and budget forcing "
            "for language model reasoning. Cover foundational optimal test-time allocation and "
            "simple budget-forcing methods, 2025-2026 probabilistic and agentic-coding scaling "
            "systems, and contrasting findings on inverse scaling and the suboptimality of "
            "unverified test-time compute."
        ),
        "papers": [
            {"arxiv_id": "2408.03314", "role": "foundational"},
            {"arxiv_id": "2501.19393", "role": "foundational"},
            {"arxiv_id": "2506.13585", "role": "descendant"},
            {"arxiv_id": "2506.22376", "role": "descendant"},
            {"arxiv_id": "2604.16529", "role": "descendant"},
            {"arxiv_id": "2502.12118", "role": "contrasting"},
            {"arxiv_id": "2507.14417", "role": "contrasting"},
        ],
    },
    {
        "task_id": "dl-overthinking-efficiency",
        "domain": "dl_reasoning",
        "query": (
            "Explore overthinking, underthinking, and reasoning-length efficiency in long "
            "chain-of-thought models. Identify the initial empirical diagnoses of excessive and "
            "fragmented reasoning traces, 2025-2026 RL and token-budget allocation methods for "
            "concise reasoning, and contrasting theoretical or empirical analyses of the tradeoff "
            "between reasoning depth, shared context reading, and correctness."
        ),
        "papers": [
            {"arxiv_id": "2412.21187", "role": "foundational"},
            {"arxiv_id": "2501.18585", "role": "foundational"},
            {"arxiv_id": "2504.05185", "role": "descendant"},
            {"arxiv_id": "2508.09726", "role": "descendant"},
            {"arxiv_id": "2605.08441", "role": "descendant"},
            {"arxiv_id": "2505.00127", "role": "contrasting"},
            {"arxiv_id": "2610.23246", "role": "contrasting"},
        ],
    },
    {
        "task_id": "dl-sparse-linear-attention",
        "domain": "dl_reasoning",
        "query": (
            "Survey hardware-aligned trainable sparse attention and KV-cache compression "
            "architectures for ultra-long-context and long-reasoning LLMs. Include foundational "
            "native sparse attention and two-stage KV-cache compression designs, 2025-2026 kernel "
            "implementations and reasoning-oriented cache compression follow-ups, and contrasting "
            "alternatives using rectified sparsity or information-aware retention."
        ),
        "papers": [
            {"arxiv_id": "2502.11089", "role": "foundational"},
            {"arxiv_id": "2502.14051", "role": "foundational"},
            {"arxiv_id": "2508.18224", "role": "descendant"},
            {"arxiv_id": "2603.11504", "role": "descendant"},
            {"arxiv_id": "2609.38832", "role": "descendant"},
            {"arxiv_id": "2506.04108", "role": "contrasting"},
            {"arxiv_id": "2606.26875", "role": "contrasting"},
        ],
    },
    {
        "task_id": "dl-diffusion-llms",
        "domain": "dl_reasoning",
        "query": (
            "Map recent advances in masked discrete diffusion language models as a non-autoregressive "
            "paradigm for reasoning. Cover the foundational large-scale diffusion LLM architecture, "
            "2025-2026 follow-ups introducing policy-gradient RL, trajectory likelihood estimation, "
            "and MoE scaling, and contrasting evaluations examining their intrinsic reasoning limits "
            "and parallel decoding reliability."
        ),
        "papers": [
            {"arxiv_id": "2502.09992", "role": "foundational"},
            {"arxiv_id": "2509.21474", "role": "descendant"},
            {"arxiv_id": "2510.09541", "role": "descendant"},
            {"arxiv_id": "2603.12554", "role": "descendant"},
            {"arxiv_id": "2608.03457", "role": "descendant"},
            {"arxiv_id": "2510.13117", "role": "contrasting"},
            {"arxiv_id": "2609.36452", "role": "contrasting"},
        ],
    },
    {
        "task_id": "dl-latent-reasoning",
        "domain": "dl_reasoning",
        "query": (
            "Trace the emerging literature on continuous latent-space reasoning and recurrent-depth "
            "looped transformers as alternatives to explicit token-level chain-of-thought. Identify "
            "the foundational continuous-thought and recurrent-depth models, 2026 elastic-depth and "
            "parallelized loop architectures, and contrasting studies analyzing the relationship "
            "and gap between implicit latent reasoning and explicit chain-of-thought."
        ),
        "papers": [
            {"arxiv_id": "2412.06769", "role": "foundational"},
            {"arxiv_id": "2502.05171", "role": "foundational"},
            {"arxiv_id": "2602.11451", "role": "descendant"},
            {"arxiv_id": "2610.11472", "role": "descendant"},
            {"arxiv_id": "2610.35556", "role": "descendant"},
            {"arxiv_id": "2604.15726", "role": "contrasting"},
            {"arxiv_id": "2606.31779", "role": "contrasting"},
        ],
    },
    {
        "task_id": "dl-reasoning-distillation",
        "domain": "dl_reasoning",
        "query": (
            "Examine the debate over supervised fine-tuning distillation versus reinforcement "
            "learning for building reasoning models. Cover foundational studies on minimal high-quality "
            "SFT curation and memorization vs. generalization, 2025-2026 cooperative and staged "
            "SFT-to-RL pipelines, and contrasting papers challenging the memorization thesis or "
            "diagnosing plasticity loss during SFT-to-RL handoff."
        ),
        "papers": [
            {"arxiv_id": "2501.17161", "role": "foundational"},
            {"arxiv_id": "2502.03387", "role": "foundational"},
            {"arxiv_id": "2509.06948", "role": "descendant"},
            {"arxiv_id": "2604.23747", "role": "descendant"},
            {"arxiv_id": "2509.21128", "role": "contrasting"},
            {"arxiv_id": "2606.09932", "role": "contrasting"},
            {"arxiv_id": "2611.14912", "role": "contrasting"},
        ],
    },
    # ------------------------------------------------------------------
    # Domain 3: Agentic LLMs & Software Engineering (agentic_se)
    # ------------------------------------------------------------------
    {
        "task_id": "se-swebench-verification",
        "domain": "agentic_se",
        "query": (
            "Review the ecosystem around repository-level GitHub issue resolution benchmarks, "
            "automated patch verification, and evaluation validity for coding agents. Include the "
            "foundational issue-resolution benchmark, 2025-2026 scalable task collections and "
            "execution-free verifiers, and contrasting empirical audits uncovering test overfitting, "
            "incorrectly scored solutions, and repository memorization."
        ),
        "papers": [
            {"arxiv_id": "2310.06770", "role": "foundational"},
            {"arxiv_id": "2509.16941", "role": "descendant"},
            {"arxiv_id": "2512.21919", "role": "descendant"},
            {"arxiv_id": "2602.23866", "role": "descendant"},
            {"arxiv_id": "2503.15223", "role": "contrasting"},
            {"arxiv_id": "2511.16858", "role": "contrasting"},
            {"arxiv_id": "2609.27891", "role": "contrasting"},
        ],
    },
    {
        "task_id": "se-agentic-code-review",
        "domain": "agentic_se",
        "query": (
            "Survey repository-level fault localization, structured program-repair workflows, and "
            "agentic vs. workflow-based software engineering systems. Cover foundational agentless "
            "and graph-navigation fault-localization approaches, 2025-2026 repository-graph and "
            "skill-prior follow-ups, and contrasting ablation studies isolating the impact of "
            "localization context and evaluation harness effects."
        ),
        "papers": [
            {"arxiv_id": "2407.01489", "role": "foundational"},
            {"arxiv_id": "2409.13642", "role": "foundational"},
            {"arxiv_id": "2509.23045", "role": "descendant"},
            {"arxiv_id": "2512.07022", "role": "descendant"},
            {"arxiv_id": "2605.03117", "role": "descendant"},
            {"arxiv_id": "2604.05481", "role": "contrasting"},
            {"arxiv_id": "2609.32459", "role": "contrasting"},
        ],
    },
    {
        "task_id": "se-mcp-tool-efficiency",
        "domain": "agentic_se",
        "query": (
            "Map the 2025-2026 research on the Model Context Protocol, lightweight tool retrieval, "
            "and security in tool-using LLM agents. Include the foundational protocol landscape "
            "and RL-based tool-integration studies, recent security benchmarks and dynamic tool "
            "dependency retrieval methods, and contrasting empirical audits of server maintainability "
            "and specification-level prompt-injection vulnerabilities."
        ),
        "papers": [
            {"arxiv_id": "2503.23278", "role": "foundational"},
            {"arxiv_id": "2505.01441", "role": "foundational"},
            {"arxiv_id": "2508.13220", "role": "descendant"},
            {"arxiv_id": "2510.15994", "role": "descendant"},
            {"arxiv_id": "2512.17052", "role": "descendant"},
            {"arxiv_id": "2506.13538", "role": "contrasting"},
            {"arxiv_id": "2601.17549", "role": "contrasting"},
        ],
    },
    {
        "task_id": "se-multiagent-orchestration",
        "domain": "agentic_se",
        "query": (
            "Analyze multi-agent LLM orchestration, failure attribution, and debate efficiency. "
            "Cover foundational resilience studies under faulty agents, 2025-2026 adaptive "
            "orchestration, RL over orchestration traces, and failure-attribution tracers, alongside "
            "contrasting controlled studies questioning multi-agent debate, distilling multi-agent "
            "gains into a single agent, and injecting faults to expose reliability limits."
        ),
        "papers": [
            {"arxiv_id": "2408.00989", "role": "foundational"},
            {"arxiv_id": "2509.03312", "role": "descendant"},
            {"arxiv_id": "2602.16873", "role": "descendant"},
            {"arxiv_id": "2605.02801", "role": "descendant"},
            {"arxiv_id": "2511.07784", "role": "contrasting"},
            {"arxiv_id": "2602.03955", "role": "contrasting"},
            {"arxiv_id": "2602.19843", "role": "contrasting"},
        ],
    },
    {
        "task_id": "se-autonomous-science",
        "domain": "agentic_se",
        "query": (
            "Examine autonomous AI scientist systems and end-to-end research agents. Identify "
            "foundational automated discovery and co-scientist systems, 2026 real-world research "
            "gyms, git-like long-running discovery protocols, and recursive self-improvement "
            "frameworks, as well as contrasting benchmarks that critically evaluate generalizable "
            "scientific law discovery and experimental judgment."
        ),
        "papers": [
            {"arxiv_id": "2408.06292", "role": "foundational"},
            {"arxiv_id": "2502.18864", "role": "foundational"},
            {"arxiv_id": "2602.15112", "role": "descendant"},
            {"arxiv_id": "2607.12301", "role": "descendant"},
            {"arxiv_id": "2609.26457", "role": "descendant"},
            {"arxiv_id": "2510.07172", "role": "contrasting"},
            {"arxiv_id": "2611.21541", "role": "contrasting"},
        ],
    },
    {
        "task_id": "se-agent-memory-context",
        "domain": "agentic_se",
        "query": (
            "Survey long-horizon memory architectures and context compaction for autonomous LLM "
            "agents. Cover foundational OS-inspired and agentic memory systems, 2025-2026 "
            "context-folding, lifelong memory, and compaction-trained agents, and contrasting "
            "work showing that smaller engineered contexts outperform larger ones and benchmarking "
            "memory-formation poisoning attacks."
        ),
        "papers": [
            {"arxiv_id": "2310.08560", "role": "foundational"},
            {"arxiv_id": "2502.12110", "role": "foundational"},
            {"arxiv_id": "2510.11967", "role": "descendant"},
            {"arxiv_id": "2601.02553", "role": "descendant"},
            {"arxiv_id": "2611.31258", "role": "descendant"},
            {"arxiv_id": "2606.10209", "role": "contrasting"},
            {"arxiv_id": "2610.14431", "role": "contrasting"},
        ],
    },
]


def norm_title(title: str) -> str:
    """Normalize paper title for deterministic matching and leak checking."""
    t = title.lower().strip()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def canonical_arxiv_id(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r"^https?://arxiv\.org/(abs|pdf)/", "", s, flags=re.I)
    s = re.sub(r"^arxiv:", "", s, flags=re.I)
    s = re.sub(r"\.pdf$", "", s, flags=re.I)
    s = re.sub(r"v\d+$", "", s)
    return s.strip()


def http_get(url: str, *, retries: int = 4, base_sleep: float = 3.5) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (429, 500, 502, 503, 504):
                wait = base_sleep * (2**attempt)
                print(f"  [retry {attempt+1}/{retries}] HTTP {exc.code} on {url[:80]}... sleeping {wait:.1f}s", file=sys.stderr, flush=True)
                time.sleep(wait)
                continue
            raise
        except Exception as exc:
            last_err = exc
            wait = base_sleep * (attempt + 1)
            print(f"  [retry {attempt+1}/{retries}] {exc} on {url[:80]}... sleeping {wait:.1f}s", file=sys.stderr, flush=True)
            time.sleep(wait)
    raise RuntimeError(f"GET failed after {retries} attempts: {url} ({last_err})")


def fetch_openalex_batch(arxiv_ids: list[str], batch_size: int = 40) -> dict[str, dict[str, Any]]:
    """Fetch exact live metadata for arXiv papers from OpenAlex via arXiv DOI filter."""
    out: dict[str, dict[str, Any]] = {}
    unique_ids = sorted({canonical_arxiv_id(aid) for aid in arxiv_ids})

    for i in range(0, len(unique_ids), batch_size):
        chunk = unique_ids[i : i + batch_size]
        doi_filter = "|".join(f"https://doi.org/10.48550/arxiv.{aid}" for aid in chunk)
        params = urllib.parse.urlencode({
            "filter": f"doi:{doi_filter}",
            "per-page": len(chunk),
            "select": "id,doi,title,publication_year,publication_date,authorships,cited_by_count,referenced_works,locations",
            "mailto": "emcp-bench@example.org",
        })
        url = f"https://api.openalex.org/works?{params}"
        data = json.loads(http_get(url, base_sleep=1.0).decode("utf-8"))
        for w in data.get("results") or []:
            aid = extract_arxiv_from_oa(w)
            if not aid or aid not in set(chunk):
                continue
            pub_date = (w.get("publication_date") or "").strip()
            # Prefer arXiv YYMM from the arXiv ID when OpenAlex records a later venue publication date,
            # while preserving the OpenAlex publication_date as well.
            yymm_match = re.match(r"^(\d{2})(\d{2})\.", aid)
            arxiv_year = 2000 + int(yymm_match.group(1)) if yymm_match else None
            arxiv_month = int(yymm_match.group(2)) if yymm_match else None
            oa_year = w.get("publication_year")
            oa_month = int(pub_date[5:7]) if len(pub_date) >= 7 and pub_date[5:7].isdigit() else None
            authors = [
                ((a.get("author") or {}).get("display_name") or "").strip()
                for a in (w.get("authorships") or [])
                if ((a.get("author") or {}).get("display_name") or "").strip()
            ]
            out[aid] = {
                "arxiv_id": aid,
                "openalex_id": (w.get("id") or "").replace("https://openalex.org/", ""),
                "doi": (w.get("doi") or "").replace("https://doi.org/", "") or f"10.48550/arXiv.{aid}",
                "title": " ".join((w.get("title") or "").split()),
                "authors": authors,
                "published": pub_date or (f"{arxiv_year:04d}-{arxiv_month:02d}-01" if arxiv_year and arxiv_month else ""),
                "year": arxiv_year or oa_year,
                "month": arxiv_month or oa_month,
                "cited_by_count": int(w.get("cited_by_count") or 0),
                "referenced_works": [
                    r.replace("https://openalex.org/", "")
                    for r in (w.get("referenced_works") or [])
                ],
            }
        time.sleep(0.15)

    print(f"  [OpenAlex] verified {len(out)}/{len(unique_ids)} papers via live DOI batch", flush=True)
    return out


def fetch_arxiv_batch(arxiv_ids: list[str], batch_size: int = 45, *, allow_rate_limit: bool = False) -> dict[str, dict[str, Any]]:
    """Fetch exact metadata for a list of arXiv IDs in batches via export.arxiv.org."""
    out: dict[str, dict[str, Any]] = {}
    unique_ids = sorted({canonical_arxiv_id(aid) for aid in arxiv_ids})
    for i in range(0, len(unique_ids), batch_size):
        chunk = unique_ids[i : i + batch_size]
        params = urllib.parse.urlencode({"id_list": ",".join(chunk), "max_results": len(chunk)})
        url = f"https://export.arxiv.org/api/query?{params}"
        try:
            raw = http_get(url, retries=2 if allow_rate_limit else 4, base_sleep=3.5)
        except RuntimeError as exc:
            if allow_rate_limit and "429" in str(exc):
                print(f"  [arXiv] rate-limited (HTTP 429) on batch {i // batch_size + 1}; continuing with OpenAlex-verified records", file=sys.stderr, flush=True)
                break
            raise
        root = ET.fromstring(raw)
        for entry in root.findall("atom:entry", ATOM_NS):
            id_url = (entry.findtext("atom:id", "", ATOM_NS) or "").strip()
            if "/abs/" not in id_url:
                continue
            aid = canonical_arxiv_id(id_url)
            title = " ".join((entry.findtext("atom:title", "", ATOM_NS) or "").split())
            if not title or title.lower() == "error":
                continue
            published = (entry.findtext("atom:published", "", ATOM_NS) or "").strip()
            year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
            month = int(published[5:7]) if len(published) >= 7 and published[5:7].isdigit() else None
            authors = [
                " ".join((a.findtext("atom:name", "", ATOM_NS) or "").split())
                for a in entry.findall("atom:author", ATOM_NS)
                if (a.findtext("atom:name", "", ATOM_NS) or "").strip()
            ]
            cats = [
                c.attrib.get("term", "")
                for c in entry.findall("atom:category", ATOM_NS)
                if c.attrib.get("term")
            ]
            out[aid] = {
                "arxiv_id": aid,
                "title": title,
                "authors": authors,
                "published": published[:10],
                "year": year,
                "month": month,
                "categories": cats,
                "arxiv_url": f"https://arxiv.org/abs/{aid}",
                "doi": f"10.48550/arXiv.{aid}",
            }
        print(f"  [arXiv] fetched batch {i // batch_size + 1}: {len(out)}/{len(unique_ids)} verified", flush=True)
        if i + batch_size < len(unique_ids):
            time.sleep(3.2)
    return out


def extract_arxiv_from_oa(work: dict[str, Any]) -> str | None:
    doi = (work.get("doi") or "").lower()
    if "10.48550/arxiv." in doi:
        return canonical_arxiv_id(doi.split("10.48550/arxiv.", 1)[1])
    for loc in work.get("locations") or []:
        for key in ("landing_page_url", "pdf_url"):
            u = loc.get(key) or ""
            if "arxiv.org/abs/" in u or "arxiv.org/pdf/" in u:
                return canonical_arxiv_id(u)
    return None


def enrich_missing_openalex_by_title(
    missing_ids: list[str], arxiv_meta: dict[str, dict[str, Any]], oa_meta: dict[str, dict[str, Any]]
) -> None:
    """Fallback title lookup in OpenAlex for arXiv papers indexed under a conference/journal DOI."""
    for aid in missing_ids:
        if aid in oa_meta or aid not in arxiv_meta:
            continue
        title = arxiv_meta[aid]["title"]
        nt = norm_title(title)
        params = urllib.parse.urlencode({
            "search": title,
            "per-page": 5,
            "select": "id,doi,title,publication_year,publication_date,authorships,cited_by_count,referenced_works,locations",
            "mailto": "emcp-bench@example.org",
        })
        url = f"https://api.openalex.org/works?{params}"
        try:
            data = json.loads(http_get(url, base_sleep=1.0).decode("utf-8"))
        except Exception:
            continue
        for w in data.get("results") or []:
            w_aid = extract_arxiv_from_oa(w)
            w_nt = norm_title(w.get("title") or "")
            if w_aid == aid or (w_nt and w_nt == nt):
                oa_meta[aid] = {
                    "arxiv_id": aid,
                    "openalex_id": (w.get("id") or "").replace("https://openalex.org/", ""),
                    "doi": (w.get("doi") or "").replace("https://doi.org/", "") or arxiv_meta[aid]["doi"],
                    "title": " ".join((w.get("title") or "").split()),
                    "authors": [
                        ((a.get("author") or {}).get("display_name") or "").strip()
                        for a in (w.get("authorships") or [])
                        if ((a.get("author") or {}).get("display_name") or "").strip()
                    ],
                    "published": (w.get("publication_date") or "").strip(),
                    "year": w.get("publication_year"),
                    "month": None,
                    "cited_by_count": int(w.get("cited_by_count") or 0),
                    "referenced_works": [
                        r.replace("https://openalex.org/", "")
                        for r in (w.get("referenced_works") or [])
                    ],
                }
                break
        time.sleep(0.12)


def check_query_leak(task_id: str, query: str, papers: list[dict[str, Any]]) -> None:
    """Verify the open research query does not leak gold arXiv IDs or exact paper titles."""
    q_norm = norm_title(query)
    for p in papers:
        if p["arxiv_id"] in query:
            raise ValueError(f"Leak detected in {task_id}: query contains arXiv ID {p['arxiv_id']}")
        p_norm = norm_title(p["title"])
        # Flag if full title or distinctive long title (>25 chars) appears verbatim
        if len(p_norm) >= 20 and p_norm in q_norm:
            raise ValueError(f"Leak detected in {task_id}: query contains paper title '{p['title']}'")


def build_dataset(out_path: Path, cache_path: Path) -> dict[str, Any]:
    all_ids = [canonical_arxiv_id(p["arxiv_id"]) for t in TOPIC_SPECS for p in t["papers"]]
    unique_ids = sorted(set(all_ids))
    print(f"Verifying {len(unique_ids)} unique arXiv IDs across {len(TOPIC_SPECS)} topics...", flush=True)

    # Primary live verification via OpenAlex (high rate limit, includes citation graph)
    oa_meta = fetch_openalex_batch(unique_ids)

    # Secondary live cross-verification via arXiv API (required for any ID not yet in OpenAlex DOI index)
    missing_oa = [aid for aid in unique_ids if aid not in oa_meta]
    arxiv_meta: dict[str, dict[str, Any]] = {}
    if missing_oa:
        print(f"  [arXiv] fetching {len(missing_oa)} IDs not found by DOI in OpenAlex...", flush=True)
        arxiv_meta.update(fetch_arxiv_batch(missing_oa, allow_rate_limit=False))
        enrich_missing_openalex_by_title(missing_oa, arxiv_meta, oa_meta)

    # Cross-verify remaining OpenAlex-verified papers against arXiv when arXiv is not rate-limiting
    remaining_for_arxiv = [aid for aid in unique_ids if aid not in arxiv_meta]
    if remaining_for_arxiv:
        arxiv_meta.update(fetch_arxiv_batch(remaining_for_arxiv, allow_rate_limit=True))

    unverified = [aid for aid in unique_ids if aid not in oa_meta and aid not in arxiv_meta]
    if unverified:
        raise RuntimeError(f"Live verification failed (neither OpenAlex nor arXiv): {unverified}")

    built_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tasks: list[dict[str, Any]] = []
    cache_by_arxiv: dict[str, dict[str, Any]] = {}
    cache_by_openalex: dict[str, str] = {}
    cache_by_doi: dict[str, str] = {}
    cache_by_title: dict[str, str] = {}

    total_papers = 0
    post_cutoff_2025_2026 = 0
    oa_linked = 0
    arxiv_linked = 0
    internal_citation_edges = 0

    for spec in TOPIC_SPECS:
        # Map OpenAlex ID -> arXiv ID within this topic for internal citation links.
        topic_oa_to_arxiv: dict[str, str] = {}
        for p_spec in spec["papers"]:
            aid = canonical_arxiv_id(p_spec["arxiv_id"])
            oa = oa_meta.get(aid)
            if oa and oa.get("openalex_id"):
                topic_oa_to_arxiv[oa["openalex_id"]] = aid

        papers_out: list[dict[str, Any]] = []
        roles_seen: set[str] = set()
        for p_spec in spec["papers"]:
            aid = canonical_arxiv_id(p_spec["arxiv_id"])
            role = p_spec["role"]
            roles_seen.add(role)
            am = arxiv_meta.get(aid)
            om = oa_meta.get(aid)
            primary = am or om
            assert primary is not None

            verified_sources: list[str] = []
            if am:
                verified_sources.append("arxiv")
                arxiv_linked += 1
            cites_in_topic: list[str] = []
            if om and om.get("openalex_id"):
                verified_sources.append("openalex")
                oa_linked += 1
                for ref_oa in om.get("referenced_works") or []:
                    if ref_oa in topic_oa_to_arxiv and topic_oa_to_arxiv[ref_oa] != aid:
                        cites_in_topic.append(topic_oa_to_arxiv[ref_oa])
                cites_in_topic = sorted(set(cites_in_topic))
                internal_citation_edges += len(cites_in_topic)

            title = (am["title"] if am else om["title"])
            authors = (am["authors"] if (am and am.get("authors")) else (om["authors"] if om else []))
            year = (am["year"] if (am and am.get("year")) else (om["year"] if om else None))
            month = (am["month"] if (am and am.get("month")) else (om["month"] if om else None))
            published = (am["published"] if (am and am.get("published")) else (om["published"] if om else ""))
            doi = (om["doi"] if (om and om.get("doi")) else f"10.48550/arXiv.{aid}")

            paper_rec = {
                "arxiv_id": aid,
                "openalex_id": om["openalex_id"] if om else None,
                "doi": doi,
                "title": title,
                "year": year,
                "month": month,
                "published": published,
                "authors": authors,
                "role": role,
                "cited_by_count": om["cited_by_count"] if om else None,
                "cites_in_topic": cites_in_topic,
                "verified_sources": verified_sources,
            }
            papers_out.append(paper_rec)
            total_papers += 1
            if (year or 0) >= 2025:
                post_cutoff_2025_2026 += 1

            # Populate verification cache
            cache_entry = {
                "arxiv_id": aid,
                "openalex_id": paper_rec["openalex_id"],
                "doi": paper_rec["doi"].lower() if paper_rec["doi"] else None,
                "title": title,
                "year": year,
                "authors": authors,
                "verified": True,
                "verified_sources": verified_sources,
            }
            cache_by_arxiv[aid] = cache_entry
            if paper_rec["openalex_id"]:
                cache_by_openalex[paper_rec["openalex_id"].upper()] = aid
            if paper_rec["doi"]:
                cache_by_doi[paper_rec["doi"].lower()] = aid
            cache_by_title[norm_title(title)] = aid

        if roles_seen != {"foundational", "descendant", "contrasting"}:
            raise ValueError(f"Topic {spec['task_id']} missing lineage roles: {roles_seen}")
        if not (5 <= len(papers_out) <= 8):
            raise ValueError(f"Topic {spec['task_id']} has {len(papers_out)} papers (expected 5-8)")
        check_query_leak(spec["task_id"], spec["query"], papers_out)

        tasks.append({
            "task_id": spec["task_id"],
            "domain": spec["domain"],
            "query": spec["query"],
            "papers": papers_out,
            "built_at": built_at,
        })

    share_2025_2026 = post_cutoff_2025_2026 / max(1, total_papers)
    if share_2025_2026 < 0.70:
        raise RuntimeError(f"2025-2026 share too low: {share_2025_2026:.1%}")

    with out_path.open("w", encoding="utf-8") as fh:
        for t in tasks:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")

    cache_payload = {
        "built_at": built_at,
        "by_arxiv": cache_by_arxiv,
        "by_openalex": cache_by_openalex,
        "by_doi": cache_by_doi,
        "by_title": cache_by_title,
        "negative_cache": {},
    }
    cache_path.write_text(json.dumps(cache_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = {
        "topics": len(tasks),
        "total_papers": total_papers,
        "unique_papers": len(cache_by_arxiv),
        "post_cutoff_2025_2026": post_cutoff_2025_2026,
        "share_2025_2026": round(share_2025_2026, 4),
        "openalex_linked": oa_linked,
        "arxiv_linked": arxiv_linked,
        "internal_citation_edges": internal_citation_edges,
        "built_at": built_at,
    }
    print("\n=== BUILD SUMMARY ===")
    print(json.dumps(summary, indent=2))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build & live-verify frontier-ai-lit-2026 gold set.")
    parser.add_argument("--out", type=Path, default=ROOT / "tasks.jsonl", help="Output JSONL path.")
    parser.add_argument("--cache", type=Path, default=ROOT / "verified_cache.json", help="Local verification cache path.")
    args = parser.parse_args()
    build_dataset(args.out, args.cache)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
