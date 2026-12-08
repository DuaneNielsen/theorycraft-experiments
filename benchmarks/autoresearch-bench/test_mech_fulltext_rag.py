#!/usr/bin/env python3
"""TH-114 `lit_search.py fulltext-rag` tests (run under the benchmark .venv: needs paper-qa and sentence-transformers).

Offline: three small fixed PDFs are written to a temp cache, the summary LLM is a local stub
OpenAI-compatible server, and the embedding model is the real nomic model from the HF cache.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402
from mechanisms import MechanismContext  # noqa: E402
from mechanisms import fulltext_rag as mech  # noqa: E402
from mechanisms import trace as mt  # noqa: E402

QUESTION = "Which papers use full-text retrieval and evidence summarization to answer scientific questions?"

PAPERS = {
    "2001.00001": [
        "Full-text evidence retrieval for scientific question answering",
        "We split each paper into chunks, embed them, retrieve the top evidence chunks for a question and run "
        "an evidence summarization step that scores each chunk for relevance to the scientific question.",
        "Full-text retrieval beats abstract-only retrieval on scientific question answering benchmarks.",
    ],
    "2001.00002": [
        "Sourdough bread baking at altitude",
        "Hydration, fermentation time and oven temperature determine the crumb of sourdough bread.",
        "Bakers adjust flour and water ratios when baking bread in mountain kitchens.",
    ],
    "2001.00003": [
        "Citation graph visualisation",
        "We draw graphs of citations between papers using force directed layouts and colour nodes by year.",
        "Layout algorithms for large graphs are compared on rendering time.",
    ],
}


def make_pdf(path: Path, pages: list[list[str]]) -> None:
    """A minimal valid text PDF: one page per list of lines."""
    objs: list[bytes] = []
    n = len(pages)
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(("<< /Type /Pages /Kids [" + " ".join(f"{3 + 2 * i} 0 R" for i in range(n)) + f"] /Count {n} >>").encode())
    font_id = 3 + 2 * n
    for i, lines in enumerate(pages):
        objs.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                     f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>").encode())
        text = "BT /F1 11 Tf 40 750 Td 14 TL\n" + "\n".join(
            "(" + ln.replace("\\", "").replace("(", "").replace(")", "") + ") '" for ln in lines) + "\nET"
        objs.append(f"<< /Length {len(text)} >>\nstream\n{text}\nendstream".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def _wrap(text: str, width: int = 90) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + [cur]


class StubLLM(BaseHTTPRequestHandler):
    """OpenAI-compatible chat endpoint: scores 9 for excerpts about evidence summarization, else 1."""

    prompts: list[str] = []

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        prompt = json.dumps(body.get("messages", []))
        StubLLM.prompts.append(prompt)
        relevant = "evidence summarization" in prompt.lower().split("question:")[0]
        content = "Summary of the excerpt.\n" + ("9" if relevant else "1")
        out = {"id": "x", "object": "chat.completion", "created": 0, "model": body.get("model", "m"),
               "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
               "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a: object) -> None:
        pass


@pytest.fixture()
def stub_llm(monkeypatch: pytest.MonkeyPatch):
    StubLLM.prompts = []
    srv = HTTPServer(("127.0.0.1", 0), StubLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("LIT_SEARCH_LLM_BASE", f"http://127.0.0.1:{srv.server_port}/v1")
    yield srv
    srv.shutdown()


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cache = tmp_path / "cache"
    monkeypatch.setattr(ls, "CACHE_DIR", cache)
    pdf_dir = cache / "fulltext-pdfs"
    pdf_dir.mkdir(parents=True)
    for aid, (title, *paras) in PAPERS.items():
        make_pdf(pdf_dir / f"{aid}.pdf", [[title], *[_wrap(p) for p in paras]])
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "TASK.json").write_text(json.dumps({"task_id": "t1", "question": QUESTION}), encoding="utf-8")
    return ws


def _args(papers: str, question_file: str = "TASK.json") -> argparse.Namespace:
    return argparse.Namespace(papers=papers, question_file=question_file)


def _ctx(ws: Path) -> MechanismContext:
    return MechanismContext(workdir=ws, api=ls, question=QUESTION, task_id="t1")


def test_framework_contract() -> None:
    assert mech.NAME == "fulltext-rag"
    assert mech.THEORY == "TH-114"
    assert mech.SUMMARY_LLM == "openai/qwen3.5-9b"
    assert mech.EVIDENCE_K == 10
    p = argparse.ArgumentParser()
    mech.add_arguments(p)
    p.parse_args(["--papers", "a,b,c"])


def test_constraints_split_the_question_and_match_text() -> None:
    cons = mech.constraints("Papers on full-text retrieval; that report recall on scientific questions, and cite sources")
    assert len(cons) >= 3
    hit = mech.matched_constraints(cons, "We evaluate full-text retrieval and report recall on scientific questions.")
    assert any("full-text retrieval" in c for c in hit)
    assert not any("cite sources" in c for c in hit)


def test_structural_check_needs_three_parsed_pdfs_and_ten_scored_calls(tmp_path: Path) -> None:
    def trace(chunks: dict[str, int], scored: int) -> dict:
        return {"result": {"counts": {"chunks_per_paper": chunks, "rcs_scored": scored}}}

    assert mech.structural_check([trace({"a": 3, "b": 2, "c": 5}, 10)], tmp_path) == []
    # sums across the (at most 3) calls of one task
    assert mech.structural_check([trace({"a": 3, "b": 2}, 6), trace({"c": 1}, 4)], tmp_path) == []
    miss = mech.structural_check([trace({"a": 3, "b": 0, "c": 2}, 10)], tmp_path)
    assert len(miss) == 1 and "parsed 2 PDF" in miss[0]
    miss = mech.structural_check([trace({"a": 3, "b": 2, "c": 1}, 9)], tmp_path)
    assert len(miss) == 1 and "9 scored RCS" in miss[0]
    assert len(mech.structural_check([], tmp_path)) == 2


def test_rank_papers_orders_by_max_score_then_chunks_and_puts_unscored_last() -> None:
    def ctx(pid: str, score: int, name: str = "x pages 2-3") -> SimpleNamespace:
        return SimpleNamespace(score=score, context="summary " + pid, text=SimpleNamespace(
            name=name, text="raw " + pid, doc=SimpleNamespace(dockey=pid)))

    ranked = mech.rank_papers(["a", "b", "c", "d"], [ctx("a", 5), ctx("b", 9), ctx("b", 3), ctx("c", 5), ctx("c", 4)], [])
    assert [r["paper"] for r in ranked] == ["b", "c", "a", "d"]
    assert ranked[0]["page"] == "2-3" and ranked[0]["evidence_chunks"] == 2
    assert ranked[-1]["max_rcs_score"] is None and ranked[-1]["rank"] == 4


def test_run_validates_its_arguments(workspace: Path) -> None:
    with pytest.raises(ls.BadRequest, match="at most 12"):
        mech.run(_args(",".join(f"2001.{i:05d}" for i in range(13))), _ctx(workspace))
    with pytest.raises(ls.BadRequest, match="at least one"):
        mech.run(_args(" , "), _ctx(workspace))
    (workspace / "TASK.json").write_text("{}", encoding="utf-8")
    bare = MechanismContext(workdir=workspace, api=ls, question="", task_id="t1")
    with pytest.raises(ls.BadRequest, match="no question"):
        mech.run(_args("2001.00001"), bare)


def test_run_is_limited_to_three_calls_per_task(workspace: Path) -> None:
    for _ in range(3):
        mt.write_trace(mech.NAME, {"result": {}}, workspace)
    with pytest.raises(ls.BadRequest, match="at most 3 times"):
        mech.run(_args("2001.00001"), _ctx(workspace))


def test_offline_extracts_and_ranks_passages_from_fixed_papers(workspace: Path, stub_llm: HTTPServer) -> None:
    papers = ",".join(PAPERS)
    res = mech.run(_args(papers), _ctx(workspace))
    counts = res["counts"]
    assert counts["pdfs_downloaded"] == 3 and counts["pdfs_parsed"] == 3
    assert all(n >= 1 for n in counts["chunks_per_paper"].values())
    assert counts["rcs_calls"] >= 3 and counts["rcs_scored"] == counts["rcs_calls"]
    assert len(StubLLM.prompts) == counts["rcs_calls"]
    ranked = res["ranked"]
    assert [r["rank"] for r in ranked] == [1, 2, 3]
    assert ranked[0]["paper"] == "2001.00001"
    assert ranked[0]["max_rcs_score"] == 9
    assert ranked[0]["snippet"] and ranked[0]["page"]
    assert "2001.00001" in res["display"] and "max RCS 9" in res["display"]
    assert res["params"]["summary_llm"] == "openai/qwen3.5-9b"
    assert res["params"]["evidence_k"] == 10


def test_cli_prints_between_sentinels_and_passes_the_structural_check(
        workspace: Path, stub_llm: HTTPServer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.chdir(workspace)
    rc = ls.run_mechanism(mech, _args(",".join(PAPERS)), workspace)
    cap = capsys.readouterr()
    out = cap.out
    # Flaky in the field (rc 1 with no message): a failed run must say why. run_mechanism returns 1 on any
    # exception, so the stderr tail names the cause (no paper-qa in the interpreter, CUDA OOM under GPU contention...).
    assert rc == 0, f"run_mechanism rc={rc}; stderr tail: {cap.err[-1500:]}"
    lines = out.strip().splitlines()
    assert lines[0] == lines[-1] and lines[0].startswith("MECHANISM_OUTPUT ")
    traces = mt.load_traces(workspace, mech.NAME)
    assert len(traces) == 1
    # 3 papers, 10+ scored RCS calls needs more chunks than this tiny corpus: the check names the gap
    miss = mech.structural_check(traces, workspace)
    scored = traces[0]["result"]["counts"]["rcs_scored"]
    assert (miss == []) == (scored >= 10), miss
    assert all("parsed" not in m for m in miss), (miss, traces[0]["result"]["counts"])


def test_missing_pdf_is_reported_not_fatal(workspace: Path, stub_llm: HTTPServer, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_net(aid: str, cache_dir: Path, api: object) -> Path:
        if (cache_dir / f"{aid}.pdf").exists():
            return cache_dir / f"{aid}.pdf"
        raise OSError("pdf download failed: HTTP 404")

    monkeypatch.setattr(mech, "fetch_pdf", no_net)
    res = mech.run(_args("2001.00001,2001.00002,2999.99999,not-an-id-at-all"), _ctx(workspace))
    assert res["counts"]["pdfs_parsed"] == 2
    assert "2999.99999" in res["counts"]["failed"]
    assert "2999.99999: not judged (PDF failed" in res["display"]
