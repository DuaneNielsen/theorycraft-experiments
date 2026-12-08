# Stage 2 v2 pre-registration (Q4-T30-PREREG)

Written 2026-12-08 on `drive/q4-lit-discovery`, committed BEFORE any Q4-T28 smoke session runs and before the wave. Nothing below is chosen
after seeing a Stage 2 v2 result. If a later run needs a change, it is made in a new dated section at the bottom, never by editing this text.

Why a v2: the first Stage 2 wave does not measure the theories (results/stage2_failure_analysis.md: tool defects 1-5 and a 10-task subset
too small to separate arms, defect 6). This run uses the Q4-T25 fixed tools, the Luna model set (`Q4_MECH_MODELS=v2`) and a 20-task subset.
Ruling Duane Q4-ASK-RERUN-TASKS = twenty-tasks (2026-12-08).

## 1. Design

- **Launch:** `th117.py --arms SONNET,SONNET+TH-111,SONNET+TH-112,SONNET+TH-114,SONNET+TH-115 --samples 3 --wave stage2-v2 --max-usd 50`,
  through `researchq --detach`, with the 20-task subset below.
- **Arms:** SONNET (control: claude-sonnet-5-5, lean harness, no tool) and four treatments, each SONNET plus exactly one tool:
  TH-111 snowball, TH-112 cocite-ppr, TH-114 fulltext-rag, TH-115 rerank. TH-113 (lineage) is not in this wave.
- **N = 3** samples per arm per task: 20 tasks x 5 arms x 3 = **300 sessions**. SONNET is run interleaved with the treatments (same
  wave, same job order: arms interleave per task, per `run_all`), not borrowed from an earlier run. The earlier th117_run.json control is
  not used.
- **Cap:** `--max-usd 50`, including the estimated Luna cost and the Q4-T28 smoke. If the cap stops the run, the stopped sessions are
  reported as skipped; the analysis then covers the tasks complete for all five arms (see 6) and says so.
- **Start conditions:** Q4-T28 gates passed, Q4-T29 audit says GO, Q4-T26 tool canary passed its gate. A NO-GO stops the wave.

## 2. The 20-task list and the rule that picked it

The rule is fixed, a pure function of tasks.jsonl and the salts, and uses nothing about agent performance. It extends the th117-subset-v1
rule (th117.py docstring) per type (deep, wide):

1. Eligible: all Wide tasks; Deep tasks with `is_none` false (Deep: 18 eligible of 20, Wide: 20).
2. One pick per domain: the task with the smallest `sha256("th117-v1:" + task_id)`. Domains ranked by `sha256("th117-v1:domain:" + type + ":" + domain)`.
   Each type has 8 domains.
3. **Keep the original 10:** the picks of the first 5 ranked domains per type (the th117-subset-v1 tasks, unchanged and in the same order).
4. Add the picks of ranked domains 6-8 (3 tasks per type).
5. Fill the last 2 slots per type from the remaining eligible tasks, smallest `sha256("th117-v1:fill:" + task_id)`.

Result (10 Deep, then 10 Wide; the 10 added by this extension are marked +):

| task | type | domain |
|---|---|---|
| arb-deep-004 | deep | AI for Science & Society |
| arb-deep-007 | deep | Computer Vision |
| arb-deep-012 | deep | Machine Learning |
| arb-deep-019 | deep | Theory & Algorithms |
| arb-deep-014 | deep | Multimodal & Cross-modal |
| arb-deep-015 + | deep | NLP & Language Models |
| arb-deep-018 + | deep | Robotics & AI Systems |
| arb-deep-001 + | deep | AI Safety & Trustworthy AI |
| arb-deep-006 + | deep | Computer Vision (fill) |
| arb-deep-002 + | deep | AI Safety & Trustworthy AI (fill) |
| arb-wide-007 | wide | Computer Vision |
| arb-wide-005 | wide | AI for Science & Society |
| arb-wide-017 | wide | Robotics & AI Systems |
| arb-wide-001 | wide | AI Safety & Trustworthy AI |
| arb-wide-008 | wide | Machine Learning |
| arb-wide-018 + | wide | Theory & Algorithms |
| arb-wide-016 + | wide | NLP & Language Models |
| arb-wide-011 + | wide | Multimodal & Cross-modal |
| arb-wide-020 + | wide | Theory & Algorithms (fill) |
| arb-wide-012 + | wide | Multimodal & Cross-modal (fill) |

Ids, in run order: `arb-deep-004 arb-deep-007 arb-deep-012 arb-deep-019 arb-deep-014 arb-deep-015 arb-deep-018 arb-deep-001 arb-deep-006 arb-deep-002
arb-wide-007 arb-wide-005 arb-wide-017 arb-wide-001 arb-wide-008 arb-wide-018 arb-wide-016 arb-wide-011 arb-wide-020 arb-wide-012`.

Known and accepted: the original 10 are kept by ruling, so Deep tasks arb-deep-004, -014 and -019, which no Sonnet arm solved in the first wave,
stay in. They were not dropped for being hard. The list was computed by a read-only script from th117.py's `select_subset` helpers; the
th117.py subset file is written from this list by the launch step (the subset rule's code change belongs to the launch, not this document).

## 3. Primary metric

- **Composite** = 0.5 x Deep Acc@1 + 0.5 x Wide IoU (lit_discovery_eval). With 10 Deep and 10 Wide tasks, the mean over all 20 per-task
  scores equals the composite difference.
- **Per-task paired difference:** for each arm A and task t, d(t) = mean over the 3 samples of A's per-task score minus the same mean for the
  interleaved SONNET control. Estimate = mean of d over the 20 tasks.
- **Interval:** bootstrap over tasks (resample the 20 d values with replacement), **10,000 resamples, seed 20261207**, percentile **CI90**
  (5th and 95th percentiles). Reported for all, Deep-only and Wide-only; the **all** row is the primary.
- **Bootstrap verdict:** GAIN if CI90 lower bound > 0, HARM if upper bound < 0, else NOISE.
- **Theorycraft official verdict:** `score_runs` on `lit_discovery_eval`, model claude-sonnet-5-5, wave `stage2-v2`, SONNET as control, CI90
  (paired t when each treatment run carries its `paired_control_run_id`, otherwise Welch; results-db stats.rs). This verdict, not the
  bootstrap, updates a theory's status (section 8). The bootstrap is the paired view and is reported beside it; where the two disagree, both
  are shown and the status follows Theorycraft.
- Four treatment comparisons, no multiplicity correction; this is stated beside every verdict.

## 4. delta_min

**delta_min = 0.05 composite.** It is the smallest effect worth acting on: one extra Deep task solved in every sample (10 Deep tasks, so 0.1 Deep
Acc@1, so 0.05 composite). It is not a power claim; the first wave's Sonnet spread (sample composites 0.045 to 0.264) shows the 0.05 level sits
inside run-to-run noise at small N, so a result near it will usually land in NOISE and be reported as such.

Practical call on the bootstrap CI90 of the all-task paired difference (a classification reported next to the status, not a status itself):

- **ACCEPT:** CI90 lower bound > 0 and the estimate >= delta_min. The tool helps by a margin worth shipping.
- **REJECT:** CI90 upper bound < delta_min (the data rule out a useful effect; includes HARM, upper bound < 0).
- **INCONCLUSIVE:** anything else. Said as "not resolved at this N", never as "no effect".

## 5. Secondary metrics (reported, not decisive)

- Deep solve rate (Acc@1 per arm, per task, sessions solved of 3), and Wide recall and IoU, separately.
- **None-answer rate:** share of sessions that submit `--none` (Deep), per arm.
- **Gold in tool output vs gold submitted:** per session, whether any gold paper appears in a tool result (analyst side, from the transcripts
  and `.mechanism/` traces) and whether it was submitted. Separates "the tool did not surface it" (tool failure) from "the agent did not pick
  it" (agent failure). Gold-in-output and not-submitted is the number the first wave's failure analysis used.
- Cost per session and wall time per session, per arm (Claude spend, Luna estimated USD, wall seconds), and cost per task solved.
- Mechanism fidelity (`mechanism.structural_ok`) per arm. Per-protocol re-score restricted to tool-executed sessions, as a sensitivity row only.

## 6. Exclusion rules

- A session is excluded **only for a harness failure proven by the gate checker** (stage2v2_gates.py, Q4-T28): no submission written because the
  runner or CLI crashed, an outage marker, a leak marker, a workspace overwritten by another run, a tool that crashed from infrastructure (not
  from the agent's use of it), or a canary or smoke session wrongly counted in the wave. The gate checker's output for the session is the
  evidence; a prose claim is not.
- **Never** excluded for a low score, a wrong answer, a none answer, a tool the agent did not use, a tool the agent misused, hitting the
  wall limit, or a tool returning poor results. Those stay in (intention to treat).
- Every exclusion is listed in the results file with its session id, arm, task, sample and the gate that failed. An exclusion drops that
  session only (not the other arms' sessions of the same task); the per-task mean uses the remaining samples of that arm. A task
  with no remaining session in one arm is dropped from that arm's comparison only, and the task count used is stated.
- Exclusions at registration: **none** (the wave has not run). The list is filled in the results file.
- A run stopped by the spend cap is reported as incomplete: only tasks complete in all arms are analysed, and the wave is not called a result
  for any arm with fewer than 15 complete tasks.

## 7. Tool failure vs agent failure

- **Tool failure** (counts against the tool, stays in the data): the tool errored, timed out or printed nothing on a valid call; the tool printed
  wrong output (a paper not judged shown as "no match", a gold paper in its pool absent from what it printed); or the output lost the gold
  paper that the tool's own pool contained. Evidence: the `.mechanism/` trace and tool result in the transcript.
- **Agent failure** (counts against the arm's net effect, stays in the data): the agent never called the tool; called it with unusable input
  (too few anchors); discarded its output; the gold paper was in the printed output and the agent did not submit it; or submitted papers the tool
  never saw (`structural_ok` false).
- **Harness failure** (excluded, section 6): neither of the above; the run itself did not measure anything.
- A session can be a tool failure and an agent failure on different calls. Both are tallied per arm; neither is an exclusion.

## 8. Decision rule for theory status

Applies per treatment arm, on the Theorycraft official verdict (section 3), wave `stage2-v2`:

| Theorycraft verdict | status |
|---|---|
| SIGNIFICANT_GAIN | **confirmed** |
| SIGNIFICANT_HARM | **rejected** |
| NOISE | **inconclusive** (status unchanged; not "no effect") |
| NEEDS_RUNS | **inconclusive**; the wave did not produce enough runs |

- Only SIGNIFICANT_GAIN confirms and only SIGNIFICANT_HARM rejects (the current rule, Q4_FAIR_DESIGN.md section 6). The delta_min classification
  (section 4) and the secondary metrics do not change a status.
- **MGR README item 5:** I could not find a document or item of that name in this checkout (searched the repo and the efficient-mcp READMEs and
  LOG.md). It is not adopted here. If the owner confirms an item 5 that changes the confirm/reject rule (for example, requiring the estimate to
  reach delta_min before confirming), that goes in a dated amendment at the bottom, written before the wave's results are scored, and the
  status table above reads as the rule until then.
- Statuses are updated only after the full wave is scored. Nothing is scored in Theorycraft, and no tool parameter changes, on partial results or
  from a smoke (no peeking). A tool that fails the Q4-T26 canary or Q4-T28 gates is fixed before the wave, not during it.

## 9. Pre-launch checks restated

The gate checker's report for the full wave is included in th11x_stage2v2_run.md. A failed gate is reported there, not hidden, and the
result is labelled accordingly.

## Amendment 2026-12-08 (before the wave): cap, one tool per arm, tool output (Q4-SMOKE-REVIEW-REVIEW-FIX-1)

Written after the Q4-T28 smoke review (findings Q4SR3-01..03, -08) and before any wave session runs. Sections 1-9 above are unchanged
except where this section says so.

- **Cap (section 1), ruling Duane Q4-ASK-WAVE-BUDGET = cap-90:** the full 300-session wave runs as registered with the spend cap raised from
  $50 to **$90 in total, the $2.71 Q4-T28 smoke included**. Launch with `--max-usd 90`; th117.py starts the spend guard at the smoke's
  `spent_usd` (results/stage2v2_smoke_run.json, `--prior-usd` overrides), so the wave stops before measured + estimated spend passes $90.
  Session cost estimates for the tool arms now come from their own smoke measurement (results/stage2v2_smoke_run.json), not SONNET x1.5.
- **Exactly one tool per arm (sections 1, 6, 7; Q4SR3-03):** a tool arm's workspace holds only its own mechanism module plus the shared
  llm/embed/trace modules, and lit_search.py registers only the `.protocol.json` mechanism; the control has none. The gate checker adds a
  `foreign_tool` gate: 0 sessions in any arm may call another arm's mechanism subcommand. A session that does so is reported by that gate; it
  is not an exclusion (section 6 is unchanged), and the gate failing is reported with the result.
- **fulltext-rag partial read (Q4SR3-01, the v1 defect-2 path):** a paper whose excerpts scored below 3/10 is no longer printed as "judged: no
  supporting evidence". The line says how many of its text chunks were read and that the unread text may hold the answer and that it is not
  evidence against the paper. The gate checker reports no_support papers and how many were gold (no gate). Under section 7, a gold paper given
  that line is not by itself a tool failure; the agent dropping it is judged as before.
- **snowball pool (Q4SR3-02):** snowball prints the pool size and how many papers the model scored vs skipped, and the trace keeps the whole
  pool order, so section 7's "a gold paper in its pool absent from what it printed" is measurable for TH-111. The tool canary records the
  gold's rank in the full pool and gates "gold scored by the model when in the pool" at >= 90%.

## Amendment 2026-12-08 (2), before the wave: snowball ties, tool deadlines, launch latency check (Q4-SMOKE-REVIEW-REVIEW-N2-FIX-1)

Written after the second smoke review (findings Q4N2-01, Q4N2-02) and before any wave session runs. Nothing else in
sections 1-9 or the first amendment changes. None of these choices was tuned on the canary tasks; the canary re-run
after them is a check, not a fit.

- **snowball tie order (Q4N2-01; TH-111, section 7):** snowball's pool is ranked by the model's coarse 0-10 scores,
  which tie in long runs; the tie used to fall back to the OpenAlex id (in effect pool order), so the printed top 25 was
  an arbitrary slice of a tie block. **Chosen:** the rerank fix from Q4-T26, applied unchanged: within an equal score,
  papers are ordered by word overlap with the question, then OpenAlex id. The output adds a WARNING when more than half
  of the scored pool ties at the top score (as rerank), and a note when the printed cut falls inside a tie (how many
  equally scored papers are not printed). **Not chosen:** a `--top` argument for snowball (the printed depth stays 25,
  so the arm is unchanged in what an agent sees by default). Scores, hops, widths, the hop-2 frontier and the model
  budget are unchanged. cocite-ppr was checked for the same problem and is not changed: its fused rank includes
  personalised PageRank, which gives every graph node its own rank (no duplicate fused score in any printed row of the
  fcb82ca canary), and a remaining tie breaks on similarity before the id.
- **whole-call deadline (Q4N2-02; sections 6, 7):** fulltext-rag, snowball and cocite-ppr (the tools whose canary calls
  passed 120 s) each run under a **240 s whole-call deadline**: 3 calls, the fulltext-rag prompt's maximum, take at most
  720 s of the 1200 s session, and each is far inside the 600 s Bash limit. Inside it a Luna call starts only when the
  time left covers this call's mean model-call time (at least 30 s), and a running call is killed at the deadline (its
  cost is counted as the mean call cost, an estimate). What the deadline cuts is reported, never given a number:
  fulltext-rag prints such papers as **"not judged (time limit: ...)"** (it also stops new PDF downloads with under
  120 s left and stops waiting for parsing with under 60 s left); snowball and cocite-ppr print how many pool papers
  were not scored for time (they rank below every scored paper by word overlap alone; snowball's hop 2 also stops
  expanding with under 90 s left). rerank (canary max 27 s) has no deadline. Under section 7 a gold paper left "not
  judged (time limit)" is a **tool failure** (a timeout), not an agent failure; the gate checker and write-up report
  the time-limited count per arm.
- **launch latency check (Q4N2-02):** `th117.py` now probes each launched tool arm's tool once before any session
  starts (`latency_check`): one timed call on a fixed public question (the Transformer paper; probe ids 1706.03762,
  1409.0473, 1508.04025, 1810.04805, none of them a benchmark gold) in a scratch workspace, and prints the host load
  average. **Thresholds:** snowball, cocite-ppr and rerank must finish in **120 s** (half their deadline);
  fulltext-rag's 4-paper probe is one round of its 4 parallel judge calls while a 12-paper call is 3 rounds, so it
  must finish in **80 s** (3 x 80 = 240). A probe over its threshold, cut by its own deadline, or erroring refuses the
  launch (exit 5) and no session starts; the probes' Luna spend counts against `--max-usd`. `--latency-check-only`
  runs the check alone. **Not chosen:** a load-average threshold (load is reported, not gated: the probe measures what
  the agent would wait for).


## Amendment 2026-12-08 (3), before the wave: TH-111 (snowball) retired, 4 arms, 240 sessions (Q4-T24-STAGE2-RERUN)

Written before any wave session runs. Sections 1-9 and the two earlier amendments are unchanged except where this section says so.

- **Ruling Duane, Q4-ASK-SNOWBALL-DISCLOSE-R2 (2026-12-08):** "scrap TH-111 unless a better snowball theory follows from our data." None does.
  TH-111 is retired and the snowball arm is dropped from this wave. TH-113 (lineage) was already not in the wave.
- **Arms (replaces the arm list in section 1):** SONNET (interleaved control), SONNET+TH-112 (cocite-ppr), SONNET+TH-114 (fulltext-rag),
  SONNET+TH-115 (rerank). Three treatment comparisons instead of four; the "no multiplicity correction" statement in section 3 stands.
- **Size (replaces "300 sessions"):** 20 tasks x 4 arms x N=3 = **240 sessions**. The task list, rule, N, metrics, delta_min, exclusions and the
  decision rule are unchanged. Launch: `th117.py --arms SONNET,SONNET+TH-112,SONNET+TH-114,SONNET+TH-115 --samples 3 --wave stage2-v2 --max-usd 90`.
  The cap stays $90 including the $2.71 smoke (amendment 1).
- **Snowball canary findings** (Q4N2-01 not resolved by the tie-break) are no longer a launch condition because the arm is not run.
- **Disclosures required in the write-up (not changes to the design):** the Q4-T26 rerank canary scored the gold 13/18 = 72% against its 90% gate
  (FAILS); the fulltext-rag canary of the last targeted re-run is partial (11 of 18 tasks, spend stop; gold >= best distractor 6/11, gate not
  evaluated; Q4N3-01). Both tools run in the wave as they stand, and any result is read with these two facts beside it.
