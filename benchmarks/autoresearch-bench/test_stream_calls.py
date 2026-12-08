"""stream_calls: the tool-use (fidelity) count must see every lit_search subcommand inside a compound command.

The fixture is a real Stage 2 v1 session (SONNET+TH-115 s1, arb-deep-014; transcript from
/data/archive/research-evidence/autoresearch-bench-s42/th117-stage2-SONNET-TH-115-s1-claude-sonnet-5-5), trimmed
to its tool calls and results. The old count (Bash calls mentioning lit_search.py) gave 18 for it; the 18 calls
chain 31 subcommands (hand-counted from the commands: 3+5+1+1+1+1+2+2+2+2+1+1+1+1+3+2+1+1).
"""
from __future__ import annotations

from pathlib import Path

import stream_calls as sc

FIX = Path(__file__).resolve().parent / "fixtures" / "stage2_v1_th115_s1_arb-deep-014.jsonl"


def test_compound_commands_count_every_subcommand() -> None:
    cmd = ('python3 lit_search.py get-work 2411.05043; python3 lit_search.py search-arxiv "x y"; '
           "cd /tmp/ws && python3 ./lit_search.py citations 2406.08255 --direction backward | head -c 3000")
    assert sc.lit_search_subcommands(cmd) == ["get-work", "search-arxiv", "citations"]


def test_loop_pipe_timeout_and_submit_forms() -> None:
    assert sc.lit_search_subcommands('for q in "a" "b"; do python3 lit_search.py search-arxiv "$q"; done') == ["search-arxiv"]
    assert sc.lit_search_subcommands("timeout 110 python3 lit_search.py rerank --candidates-from-log 2>&1 | head") == ["rerank"]
    assert sc.lit_search_subcommands("python3 lit_search.py submit --none") == ["submit"]
    assert sc.lit_search_subcommands("cat PROMPT.md TASK.json && ls -la") == []
    assert sc.lit_search_subcommands("python3 'lit_search.py' fulltext-rag --papers a,b") == ["fulltext-rag"]


def test_real_session_counts_all_31_subcommands_not_18_calls() -> None:
    parsed = sc.parse_stream(FIX.read_text(encoding="utf-8"))
    s = sc.summarize(parsed)
    assert s["lit_search_bash_calls"] == 18
    assert s["lit_search_calls"] == 31
    assert s["lit_search_by_subcommand"]["rerank"] == 3
    assert s["lit_search_by_subcommand"]["submit"] == 1
    assert sum(s["lit_search_by_subcommand"].values()) == 31


def test_real_session_backgrounded_and_errors() -> None:
    parsed = sc.parse_stream(FIX.read_text(encoding="utf-8"))
    bg = [c for c in parsed["calls"] if c["backgrounded"]]
    assert len(bg) == 3
    assert sum(c["run_in_background"] for c in bg) == 1  # the explicit run_in_background=true call
    assert sum("moved to the background" in (c["result_text"] or "") for c in bg) == 2  # the 120 s auto-move
    assert len(parsed["results"]) == 1
