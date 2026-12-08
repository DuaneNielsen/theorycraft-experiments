# Stage 2 v2 full wave run (Q4-T24-STAGE2-RERUN)

Run 2026-12-08 from /home/user/research-q4 (branch q4/restore-from-monorepo), researchq job 44537, `Q4_MECH_MODELS=v2`, wave `stage2-v2`.
Raw sessions: results/th11x_stage2v2_run.json. Gate checker over the full wave: results/stage2v2_gates_full.{md,json} (its report is reproduced below).
No analysis or theory status is set here (Q4-T27).

## Launch

- Arms: SONNET (interleaved control), SONNET+TH-112, SONNET+TH-114, SONNET+TH-115. **TH-111 (snowball) retired by Duane
  (Q4-ASK-SNOWBALL-DISCLOSE-R2)**, recorded as prereg amendment 3 (commit 0f9e531) before launch. 20 tasks x 4 arms x N=3 = 240 sessions.
- Command: `th117.py --arms SONNET,SONNET+TH-112,SONNET+TH-114,SONNET+TH-115 --samples 3 --wave stage2-v2 --max-usd 90`.
- Pre-launch latency check passed (load 10.2/8.5/8.9): cocite-ppr 32.6 s (limit 120), fulltext-rag 17.1 s (limit 80), rerank 6.3 s (limit 120).

## Result of the run

- Sessions completed: **240 of 240** (60 per arm). No spend stop. No outage marker, no leak marker.
- Spend: **52.03 USD** measured against the 90 USD cap (includes the 2.71 USD smoke); the gate checker's Claude-plus-estimated-Luna total is 49.15 USD.
- 5 sessions hit the 1200 s wall limit and wrote no submission (kept in, intention to treat, prereg section 6): SONNET arb-deep-014 s3 and arb-deep-002 s3,
  SONNET+TH-112 arb-deep-002 s3, SONNET+TH-114 arb-deep-002 s3, SONNET+TH-115 arb-deep-014 s3.
- Theorycraft (:4190): 12 runs (4 arms x 3 samples), wave stage2-v2, all status ok, 20 outcomes each, evidence_path set after archiving to
  /data/archive/research-evidence/autoresearch-bench-s42/. No run is invalid; no session is excluded (no harness failure proven).
- Ledger note: every run has paired_control_run_id empty, so Theorycraft will use Welch rather than the paired t that prereg section 3 prefers.

## Disclosures required by the registration

- **Rerank canary:** the Q4-T26 tool canary scored the gold 13/18 = 72% against its 90% gate: it FAILED. The TH-115 arm ran anyway.
- **Fulltext-rag canary:** the last targeted canary re-run was partial (11 of 18 tasks, stopped by the spend cap; gold >= best distractor 6/11,
  gate not evaluated; Q4N3-01). The TH-114 arm ran as it stood. Read every TH-114 and TH-115 result beside these two facts.
- Snowball: dropped; its canary finding Q4N2-01 (ties) was never resolved.

## Gate checker report (full wave): GATE(S) FAILED

| gate | verdict |
| --- | --- |
| backgrounded | PASS |
| tool_output (>= 90%) | PASS (100% in all three tool arms) |
| fulltext_not_judged (<= 25%) | PASS (16/494 papers, 3.2%) |
| foreign_tool | PASS (0 sessions) |
| api_error (<= 5%) | PASS (SONNET 4.5%, TH-112 2.8%, TH-114 3.3%, TH-115 1.2%) |
| submit (0 sessions without submit) | **FAIL**: 5 sessions, all the 1200 s timeouts listed above |
| spend (<= cap) | PASS |

The failed submit gate is reported, not an exclusion: a wall-limit timeout is never an exclusion under prereg section 6. The full report
(per-session cost and per-task gold-in-output tables) is results/stage2v2_gates_full.md.
