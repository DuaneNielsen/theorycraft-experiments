# TH-117: Model power: Opus beats Sonnet at literature discovery

- **Theory ID:** `TH-117`
- **Status:** `testing`
- **Reason:** TH-117 was manually returned to testing when it had no scores in Theorycraft. The Opus retest is on the backlog (Q4-T46).
- **Relevant Benchmarks:** `autoresearch-bench-s42`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench-s42`

## Hypothesis

Opus 5.5, run alone in the same lean single-agent harness, finds more of the right papers than Sonnet 5.5 alone on autoresearch-bench-s42 (paired 10-task subset, N=3; Deep Acc@1, Wide IoU). Arm OPUS vs CONTROL SONNET. Split from the earlier combined TH-117 on Duane's call (2026-12-07); deep research is TH-118.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
