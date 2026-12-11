# TH-122: Completeness Pass (REQUIREMENTS.md triage, then oracle only on VAGUE/MISSING)

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q1
- **Benchmarks it ran on:** none recorded
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Before coding, the agent tags every requirement it extracts from the spec CLEAR, VAGUE or MISSING in REQUIREMENTS.md and asks the oracle (up to 12 questions) only about VAGUE/MISSING items. Hypothesis: the explicit self-triage aims questions at the real information gaps, matching TH-096 recovery with fewer questions, and is a prototype for a framework completeness-check feature.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
