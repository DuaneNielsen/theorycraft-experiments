"""Nested GPT-6-Luna calls from inside a mechanism (Q4_MECH_MODELS=v2): every model step of the tools. fulltext-rag's
RCS judge, and LISTWISE relevance scoring (one call scores a batch of up to 60 candidates 0-10, reply = JSON
{index: score}) wherever a tool used an embedder or reranker to rank candidates (snowball, cocite-ppr, lineage,
rerank, fulltext-rag chunk retrieval). No local model, no GPU, and no other model as a fallback: a call that fails twice
raises LlmError and the tool reports an error.

Each call is the vixkings-account codex wrapper, with the flags that keep it at about 7 s and a few k tokens (without
them it loads hooks, plugins and MCP servers: ~60 s, 24k tokens), run from an empty scratch dir so it reads no repo
context. The account's managed [otel] telemetry block applies (never overridden here):

  codex-vix exec --skip-git-repo-check --ephemeral -m gpt-6-luna --disable plugins --disable hooks -c 'mcp_servers={}'
      -c model_reasoning_effort="low" -s read-only --json -    (prompt on stdin)

codex reports tokens, not dollars: each call's tokens are summed and an ESTIMATED USD is computed at the list prices
bakeoff_judge.md used ({input 2.5, cached 0.25, output 15.0} per 1M tokens). The pool's summary() goes into the
mechanism trace (result.llm, result.cost_usd = the estimate); th117.py adds it to the session cost for the spend stop.
"""
from __future__ import annotations

import concurrent.futures as cf
import contextlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Sequence

LUNA_MODEL = "gpt-6-luna"
LUNA_BIN_ENV = "LIT_SEARCH_LUNA_BIN"
LUNA_BIN_DEFAULT = "codex-vix"
CALL_TIMEOUT_S = 300
PARALLEL = 4
USD_PER_M = {"input": 2.5, "cached": 0.25, "output": 15.0}  # estimate, as bakeoff_judge.py LUNA_USD_PER_M


def progress(msg: str) -> None:
    """One progress line on the REAL stderr (a tool may have redirected sys.stderr), so a slow call is visibly alive."""
    try:
        print(f"[lit_search] {msg}", file=sys.__stderr__, flush=True)
    except (OSError, ValueError):
        pass


class LlmError(RuntimeError):
    """A Luna call failed twice (or its answer could not be parsed twice). Never answered by another model."""


def usd_estimate(u: dict[str, Any]) -> float:
    inp, cached, out = (int(u.get("input_tokens") or 0), int(u.get("cached_input_tokens") or 0),
                        int(u.get("output_tokens") or 0))
    return ((inp - cached) * USD_PER_M["input"] + cached * USD_PER_M["cached"] + out * USD_PER_M["output"]) / 1e6


def call_luna(prompt: str, cwd: str, timeout: float = CALL_TIMEOUT_S) -> dict[str, Any]:
    """One codex-vix exec call. Returns {"reply", "usage", "cost"}; raises on a process failure or an empty answer."""
    cmd = [os.environ.get(LUNA_BIN_ENV, "").strip() or LUNA_BIN_DEFAULT, "exec", "--skip-git-repo-check", "--ephemeral",
           "-m", LUNA_MODEL, "--disable", "plugins", "--disable", "hooks", "-c", "mcp_servers={}",
           "-c", 'model_reasoning_effort="low"', "-s", "read-only", "--json", "-"]
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=timeout)
    reply, usage = "", {}
    for line in p.stdout.splitlines():
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        it = ev.get("item") or {}
        if ev.get("type") == "item.completed" and it.get("type") == "agent_message":
            reply = it.get("text") or reply
        if ev.get("type") == "turn.completed":
            usage = ev.get("usage") or usage
    if p.returncode != 0 or not reply:
        raise RuntimeError(f"codex-vix exit {p.returncode}: {(p.stderr or p.stdout)[-200:]!r}")
    return {"reply": reply, "usage": usage, "cost": usd_estimate(usage)}


class LunaPool:
    """Runs prompts through Luna in parallel and keeps the running totals (calls, tokens, estimated USD, seconds).
    A call that raises is retried once; failing twice raises LlmError (no other model is ever substituted)."""

    def __init__(self, tool: str = "mechanism", parallel: int = PARALLEL, caller: Callable[..., dict[str, Any]] | None = None):
        self.tool = tool
        self.parallel = parallel
        self.caller = caller or call_luna
        self.cost = 0.0
        self.calls = 0
        self.failed = 0
        self.secs = 0.0
        self.tokens = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
        self._lock = threading.Lock()
        self._cwd = tempfile.mkdtemp(prefix=f"mech-luna-{tool}-")  # empty: codex reads no repo context

    def one(self, prompt: str) -> dict[str, Any]:
        last = ""
        for _ in range(2):
            t0 = time.time()
            try:
                r = self.caller(prompt, self._cwd)
            except Exception as exc:  # noqa: BLE001
                last = repr(exc)[:200]
                with self._lock:
                    self.calls += 1
                    self.failed += 1
                    self.secs += time.time() - t0
                continue
            with self._lock:
                self.calls += 1
                self.secs += time.time() - t0
                self.cost += float(r.get("cost") or 0.0)
                for k in self.tokens:
                    self.tokens[k] += int((r.get("usage") or {}).get(k) or 0)
                n = self.calls
            progress(f"{self.tool}: model call {n} done in {time.time() - t0:.0f}s")
            return r
        raise LlmError(f"{LUNA_MODEL} failed twice: {last}")

    def map(self, prompts: Sequence[str]) -> list[dict[str, Any]]:
        with cf.ThreadPoolExecutor(self.parallel) as ex:
            return list(ex.map(self.one, prompts))

    def summary(self) -> dict[str, Any]:
        return {"model": LUNA_MODEL, "calls": self.calls, "failed": self.failed, "secs": round(self.secs, 2),
                "tokens": dict(self.tokens), "cost_usd": round(self.cost, 6), "cost_is_estimate": True,
                "usd_per_m": USD_PER_M}


# --- process-wide pool: every Haiku call of one mechanism invocation, so lit_search can write the cost to the trace
_SHARED: LunaPool | None = None
LISTWISE_BATCH = 60
LISTWISE_MAX_CALLS = 5
ITEM_CHARS = 420  # title + about 300 characters of abstract


def shared_pool() -> LunaPool:
    global _SHARED
    if _SHARED is None:
        _SHARED = LunaPool("mechanism")
    return _SHARED


def shared_summary() -> dict[str, Any] | None:
    """Summary of this process's Haiku calls, or None when it made none."""
    return _SHARED.summary() if _SHARED is not None and _SHARED.calls else None


def listwise_prompt(question: str, texts: Sequence[str], max_chars: int = ITEM_CHARS, kind: str = "paper") -> str:
    """kind "paper": candidates are title + start of abstract; the question describes ONE paper by details that are
    usually not in a title or abstract, so Luna is asked how LIKELY each is that paper (the earlier "does it satisfy the
    question" wording scored every candidate 0 on the Q4-T26 canary). kind "excerpt": candidates are full-text excerpts."""
    items = "\n".join(f"[{i}] " + " ".join(str(t or "").split())[:max_chars] for i, t in enumerate(texts))
    if kind == "paper":
        return (f"Question: {question}\n\nThe question describes one paper by details that are usually NOT in its title or "
                f"abstract. Below are {len(texts)} numbered candidates (candidate papers: title and start of abstract). For each, "
                f"estimate 0-10 how LIKELY it is to be the paper described, judging topic, method and setting fit; 0 only for an "
                f"unrelated field. Reply with ONLY a JSON object mapping every candidate number to an integer score, for example "
                f"{{\"0\": 3, \"1\": 8}}.\n\n{items}")
    return (f"Question: {question}\n\nThe question describes one paper. Below are {len(texts)} numbered candidates (excerpts "
            f"from the full text of a candidate paper). Score each from 0 to 10 for how likely this excerpt is evidence that its "
            f"paper is the one described: 10 means it states a detail the question asks for, 0 means unrelated. Reply with ONLY a "
            f"JSON object mapping every candidate number to its integer score, for example {{\"0\": 3, \"1\": 8}}.\n\n{items}")


def parse_listwise(reply: str, n: int) -> dict[int, float]:
    """{index: score 0-10} from a listwise reply: the JSON object when it parses, else any "index": score pairs."""
    out: dict[int, float] = {}
    m = re.search(r"\{.*\}", reply or "", re.S)
    if m:
        try:
            for k, v in json.loads(m.group(0)).items():
                out[int(k)] = float(v)
        except (ValueError, TypeError, AttributeError):
            out = {}
    if not out:
        for k, v in re.findall(r"\"?(\d+)\"?\s*:\s*(\d+(?:\.\d+)?)", reply or ""):
            out[int(k)] = float(v)
    return {i: max(0.0, min(10.0, s)) for i, s in out.items() if 0 <= i < n and math.isfinite(s)}


_BUDGET: list[int] = []   # innermost call_budget(n): the most listwise calls the enclosed scoring may make
_UNJUDGED: list[set[str]] = []  # active record_unjudged() sets: texts the budget prefilter kept from the model
BUDGET_ITEMS_PER_CALL = 80
_WORD = re.compile(r"[a-z0-9][a-z0-9\-]+")


@contextlib.contextmanager
def call_budget(n: int):
    """Cap listwise_scores inside the block at n Luna calls (so one tool call stays under a total of 5): a pool larger
    than n * BUDGET_ITEMS_PER_CALL is lexically prefiltered to that many items; the rest are not judged:
    they get their lexical overlap minus 1 (-1 to 0), so they order among themselves below everything Luna scored."""
    _BUDGET.append(max(1, int(n)))
    try:
        yield
    finally:
        _BUDGET.pop()


@contextlib.contextmanager
def record_unjudged():
    """Collect (into the yielded set) every text that listwise_scores inside the block did NOT send to the model
    because of the call_budget prefilter, so a tool can say how much of its pool was scored vs skipped (Q4SR3-02)."""
    skipped: set[str] = set()
    _UNJUDGED.append(skipped)
    try:
        yield skipped
    finally:
        _UNJUDGED.remove(skipped)


def lexical_overlap(question: str, text: str) -> float:
    q = set(_WORD.findall((question or "").lower()))
    return len(q & set(_WORD.findall((text or "").lower()))) / (len(q) or 1)


def soft_listwise_scores(question: str, texts: Sequence[str], pool: LunaPool | None = None,
                         max_chars: int = ITEM_CHARS, kind: str = "paper") -> list[float | None]:
    """0-10 score of each text from ONE Luna call, None where there is no judgement: the reply is parsed and clamped to
    0-10; an unparseable reply is retried once, and a second failure (or a failed call) leaves every item None - never
    a number. Items the reply skips are None too."""
    if not texts:
        return []
    pool = pool or shared_pool()
    prompt = listwise_prompt(question, texts, max_chars, kind)
    for _ in range(2):
        try:
            parsed = parse_listwise(pool.one(prompt)["reply"], len(texts))
        except LlmError:
            return [None] * len(texts)
        if parsed:
            return [parsed.get(i) for i in range(len(texts))]
    return [None] * len(texts)


def listwise_scores(question: str, texts: Sequence[str], pool: LunaPool | None = None,
                    max_chars: int = ITEM_CHARS, kind: str = "paper") -> list[float]:
    """0-10 relevance of each text to the question, by Haiku, in at most LISTWISE_MAX_CALLS parallel calls (batches of
    60, larger when the pool needs it). An unparseable or failed batch scores 0 for its items; ties are the caller's
    to break by incoming order."""
    if not texts:
        return []
    pool = pool or shared_pool()
    calls = min(LISTWISE_MAX_CALLS, _BUDGET[-1]) if _BUDGET else LISTWISE_MAX_CALLS
    scores = [0.0] * len(texts)
    keep = list(range(len(texts)))
    if _BUDGET and len(texts) > calls * BUDGET_ITEMS_PER_CALL:
        lex = [lexical_overlap(question, t) for t in texts]
        scores = [v - 1.0 for v in lex]  # below every Luna score (>= 0), among themselves by lexical overlap
        keep = sorted(sorted(range(len(texts)), key=lambda i: (-lex[i], i))[:calls * BUDGET_ITEMS_PER_CALL])
        kept = set(keep)
        for rec in _UNJUDGED:
            rec.update(str(texts[i]) for i in range(len(texts)) if i not in kept)
    size = max(LISTWISE_BATCH, -(-len(keep) // calls))
    batches = [keep[i:i + size] for i in range(0, len(keep), size)]
    progress(f"scoring {len(keep)} of {len(texts)} candidates in {len(batches)} model call(s)")
    prompts = [listwise_prompt(question, [texts[i] for i in b], max_chars, kind) for b in batches]
    outs = pool.map(prompts)
    for b, prompt, out in zip(batches, prompts, outs):
        parsed = parse_listwise(out["reply"], len(b))
        if not parsed:  # one retry on a reply that is not the JSON object; then an error, never a guess
            parsed = parse_listwise(pool.one(prompt)["reply"], len(b))
            if not parsed:
                raise LlmError(f"{LUNA_MODEL} listwise reply unparseable twice: {out['reply'][:120]!r}")
        for j, s in parsed.items():
            scores[b[j]] = s
    return scores
