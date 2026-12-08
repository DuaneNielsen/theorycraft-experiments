# Q4 findings: literature-discovery protocols TH-111..TH-115 (claude-sonnet-5-5)

Synthesis of the Q4-LIT-DISCOVERY initiative (task Q4-T6). Nothing was re-run for this report: every number comes
from committed result files and Theorycraft's `POST /api/v1/benchmarks/<id>/score` (model `claude-sonnet-5-5`),
read at 03d630f09.

## 1. Question and setup

**Question.** Do structured literature-discovery protocols beat plain keyword search over OpenAlex/arXiv when an
agent must find recent (mostly 2025-26) papers? Five registered theories, each a protocol layered on the CONTROL
prompt:

| theory | arm | protocol |
|---|---|---|
| TH-111 | `th111_snowball` | 2-hop forward + backward citation snowballing |
| TH-112 | `th112_cocitation` | bibliographic coupling + co-citation (`related`) |
| TH-113 | `th113_genealogy` | author / lab lineage traversal (`author-works`) |
| TH-114 | `th114_rag_refine` | abstract RAG + iterative query refinement |
| TH-115 | `th115_rerank_audit` | retrieve, rerank, mandatory `verify-id` audit |

**Benchmarks.**

- `frontier-ai-lit-2026`: 18 topics (6 RL, 6 DL/reasoning, 6 agentic SE), 125 gold papers, 88.8% from
  2025-26. Composite = 0.5 recall_gold + 0.3 lineage_coverage + 0.2 verified_precision (0 if hallucination
  > 0.5). Pass = composite >= 0.50.
- `autoresearch-bench` (ARB): a 40-task seed-42 slice (20 Deep single-target + 20 Wide multi-paper). Composite
  = 0.5 Deep Acc@1 + 0.5 Wide IoU.

**Arms and waves.** One agent session per topic/task, `lit_search.py` in the sandbox, keyed OpenAlex with prepaid
credits, 900 s timeout.

- CONTROL: frontier wave `q4`, N=3 (ee1958c65); ARB wave `q4` s2..s4, N=3 (ec0630117).
- Treatments: wave `q4g` (gated), N=4. The gate (e1f543d2c) logs every `lit_search` call. A run whose
  protocol steps cover fewer than 80% of topics fails as `protocol_not_executed`. All five arms ran on frontier
  (1d36070a5). The top 3 by median delta (TH-115, TH-112, TH-113) moved on to ARB (03d630f09).

**Decision rule.** The verdict is Theorycraft's on the official scorer `lit_discovery_eval` (Welch CI90, 4 vs 3).
SIGNIFICANT_GAIN means confirmed and SIGNIFICANT_HARM means rejected. NOISE and NEEDS_RUNS mean inconclusive. Each
benchmark is reported on its own; results are never averaged across benchmarks.

## 2. CONTROL baselines

| benchmark | samples | median | mean | SD (CV) | tokens/run | cost/run | wall s | N |
|---|---|---|---|---|---|---|---|---|
| frontier | 0.8254, 0.7914, 0.7779 | 0.7914 | 0.7982 | 0.0245 (3.1%) | 1.68M | $1.32 | 222, 735, 246 | 3 |
| ARB | 0.2263, 0.1961, 0.2282 | 0.2263 | 0.2169 | 0.0180 (8.3%) | 8.69M | $5.60 | 524, 869, 614 | 3 |

- Frontier CONTROL: recall 0.663, lineage 0.889, verified precision 1.000, hallucination 0.000, pass 17/16/17 of 18.
  Precision and hallucination are saturated, so every difference below comes from recall and lineage.
- ARB CONTROL: Deep Acc@1 0.35/0.30/0.35 (mean 0.333), Wide IoU 0.103/0.092/0.106 (mean 0.100).
- The frontier CONTROL s2 wall time (735 s) is an outlier, so wall times are compared by median.

## 3. Verdicts per theory per benchmark

| theory | frontier verdict | frontier Δ, CI90 | ARB verdict | ARB Δ, CI90 | Theorycraft status |
|---|---|---|---|---|---|
| TH-111 | SIGNIFICANT_HARM | -0.0469 [-0.0842, -0.0095] | NEEDS_RUNS | not run | **rejected** |
| TH-112 | NOISE | -0.0090 [-0.0542, 0.0362] | NOISE | -0.0160 [-0.0637, 0.0316] | inconclusive |
| TH-113 | NOISE | -0.0279 [-0.0638, 0.0081] | NOISE | +0.0210 [-0.0078, 0.0498] | inconclusive |
| TH-114 | NOISE | -0.0266 [-0.0638, 0.0106] | NEEDS_RUNS | not run | inconclusive |
| TH-115 | NOISE | +0.0137 [-0.0295, 0.0569] | NOISE | -0.0251 [-0.0836, 0.0335] | inconclusive |

- No theory is confirmed: no arm reaches SIGNIFICANT_GAIN on either benchmark.
- **TH-111 is rejected on frontier** (CI90 excludes 0) and untested on ARB. `/theories/TH-111/confidence` lists
  frontier-ai-lit-2026 as its only confident benchmark.
- TH-112, TH-113 and TH-115 are NOISE on both benchmarks, and TH-114 is NOISE on frontier. They stay inconclusive,
  not rejected.
- Theorycraft statuses were set on 2026-12-07. Each change has a `verdict` log entry naming the benchmark, wave, N,
  delta and CI90, and lists the counted ledger run ids. Before this task all five were `open`.

### frontier-ai-lit-2026 (wave q4g vs q4 CONTROL)

| arm | samples s1..s4 | median | Δ mean | CI90 | MWU p | N |
|---|---|---|---|---|---|---|
| CONTROL | 0.8254, 0.7914, 0.7779 | 0.7914 | — | — | — | 3 |
| TH-111 | 0.7384, 0.7423, 0.7706, 0.7542 | 0.7483 | -0.0469 | [-0.0842, -0.0095] | 0.057 | 4 |
| TH-112 | 0.8025, 0.8325, 0.7630, 0.7590 | 0.7828 | -0.0090 | [-0.0542, 0.0362] | 0.857 | 4 |
| TH-113 | 0.7733, 0.7614, 0.7857, 0.7611 | 0.7674 | -0.0279 | [-0.0638, 0.0081] | 0.114 | 4 |
| TH-114 | 0.7620, 0.7726, 0.7914, 0.7605 | 0.7673 | -0.0266 | [-0.0638, 0.0106] | 0.154 | 4 |
| TH-115 | 0.8111, 0.8246, 0.8065, 0.8056 | 0.8088 | +0.0137 | [-0.0295, 0.0569] | 0.629 | 4 |

| arm | token ratio | cost ratio | wall s s1..s4 | wall median ratio | pass/18 | N |
|---|---|---|---|---|---|---|
| CONTROL | 1.000 (1.68M/run) | 1.000 ($1.32/run) | 222.1, 735.0, 245.6 | 1.00 (245.6 s) | 17, 16, 17 | 3 |
| TH-111 | 1.362 | 1.534 | 204.7, 205.9, 183.9, 193.6 | 0.81 | 16, 17, 17, 16 | 4 |
| TH-112 | 1.197 | 1.278 | 219.4, 210.1, 203.9, 221.2 | 0.87 | 18, 18, 17, 17 | 4 |
| TH-113 | 1.170 | 1.348 | 215.8, 203.4, 177.4, 209.4 | 0.84 | 17, 17, 18, 16 | 4 |
| TH-114 | 1.103 | 1.289 | 192.5, 202.1, 221.2, 253.1 | 0.86 | 17, 18, 17, 18 | 4 |
| TH-115 | 0.987 | 1.073 | 202.3, 234.5, 226.3, 494.7 | 0.94 | 18, 18, 18, 18 | 4 |

- MWU p is scipy's two-sided p, copied from `results/q4g_analysis.md`. At 4 vs 3 the smallest attainable p is
  0.057, so MWU can never reach p < 0.05 at this N. TH-111's U=0 is the most extreme rank split possible.
- Ratios are arm mean / CONTROL mean. Cost ratios run above token ratios in every arm (1.07-1.53 vs 0.99-1.36):
  the treatments spend relatively more on output and uncached input.
- TH-115-s4's wall time (494.7 s) is an outlier. Its score matches s1..s3.

### autoresearch-bench (wave q4g vs q4 CONTROL s2..s4)

| arm | samples s1..s4 | median | Δ mean | CI90 | MWU p | N |
|---|---|---|---|---|---|---|
| CONTROL | 0.2263, 0.1961, 0.2282 (s2..s4) | 0.2263 | — | — | — | 3 |
| TH-113 | 0.2495, 0.2210, 0.2214, 0.2595 | 0.2355 | +0.0210 | [-0.0078, 0.0498] | 0.629 | 4 |
| TH-112 | 0.2174, 0.2490, 0.1709, 0.1660 | 0.1942 | -0.0160 | [-0.0637, 0.0316] | 0.629 | 4 |
| TH-115 | 0.1838, 0.2313, 0.1230, 0.2291 | 0.2065 | -0.0251 | [-0.0836, 0.0335] | 1.000 | 4 |

| arm | token ratio | cost ratio | wall s s1..s4 | wall median ratio | pass/40 | N |
|---|---|---|---|---|---|---|
| CONTROL | 1.000 (8.69M/run) | 1.000 ($5.60/run) | 523.9, 869.1, 614.2 | 1.00 (614.2 s) | 7, 6, 7 | 3 |
| TH-113 | 1.187 | 1.068 | 635.9, 474.4, 462.5, 488.6 | 0.78 | 8, 7, 7, 8 | 4 |
| TH-112 | 1.005 | 0.981 | 1074.4, 394.3, 390.6, 564.2 | 0.78 | 7, 8, 5, 5 | 4 |
| TH-115 | 0.913 | 0.922 | 491.9, 507.9, 477.0, 403.6 | 0.79 | 5, 7, 3, 7 | 4 |

- MWU p comes from `results/q4g_arb_analysis.md`. TH-115's U=6 is the centre of the 4-vs-3 distribution.
- TH-115-s3 (0.1230, Deep 3/20) is the low outlier. Without it, TH-115 is about level with CONTROL.

### log_gap_score (recorded, NOT the official scorer)

| benchmark | theory | samples | verdict | Δ | CI90 |
|---|---|---|---|---|---|
| frontier | CONTROL | 0.569, 0.7105, 0.7105 | — | — | — |
| frontier | TH-115 | 1, 1, 1, 1 | SIGNIFICANT_GAIN | +0.3367 | [0.1989, 0.4744] |
| frontier | TH-112 | 0.7105, 0.7105, 1, 1 | NOISE | +0.1919 | [-0.0014, 0.3853] |
| frontier | TH-114 | 0.7105, 0.7105, 1, 1 | NOISE | +0.1919 | [-0.0014, 0.3853] |
| frontier | TH-113 | 0.569, 0.7105, 0.7105, 1 | NOISE | +0.0842 | [-0.1335, 0.3018] |
| frontier | TH-111 | 0.569, 0.569, 0.7105, 0.7105 | NOISE | -0.0236 | [-0.1566, 0.1094] |
| ARB | CONTROL | 0.0376, 0.0445, 0.0445 | — | — | — |
| ARB | TH-113 | 0.0445, 0.0445, 0.0516, 0.0516 | NOISE | +0.0059 | [-0.0004, 0.0121] |
| ARB | TH-112 | 0.0309, 0.0309, 0.0445, 0.0516 | NOISE | -0.0027 | [-0.0148, 0.0093] |
| ARB | TH-115 | 0.0181, 0.0309, 0.0445, 0.0445 | NOISE | -0.0077 | [-0.0221, 0.0067] |

- On frontier, log_gap_score depends only on the pass count: 18/18 = 1.0, 17/18 = 0.7105, 16/18 = 0.569.
- TH-115's SIGNIFICANT_GAIN there means it passed 18/18 topics in all 4 samples, compared with 16-17 for CONTROL. It
  does not mean a higher composite, and it does not confirm TH-115 under the decision rule.
- It is still a real observation: TH-115 gave no topic below 0.50 in 72 topic-samples (see section 8).

## 4. What enforcing the protocol changed (gated q4g vs ungated q4)

The ungated wave-q4 treatment runs (a454ef1dd, fb1c94edf) are **invalid in Theorycraft**: their agents mostly did
not run their protocols. They appear here only for this contrast and never as evidence for a verdict.

| arm | ungated median | gated median | gated - ungated | CI90 | MWU p | token change |
|---|---|---|---|---|---|---|
| TH-111 | 0.7870 | 0.7483 | -0.0344 | [-0.0537, -0.0151] | 0.057 | +23.2% |
| TH-112 | 0.8034 | 0.7828 | -0.0119 | [-0.0539, 0.0301] | 0.686 | +18.9% |
| TH-113 | 0.7934 | 0.7674 | -0.0337 | [-0.0602, -0.0072] | 0.029 | +14.2% |
| TH-114 | 0.8143 | 0.7673 | -0.0383 | [-0.0652, -0.0115] | 0.057 | +12.1% |
| TH-115 | 0.7911 | 0.8088 | +0.0157 | [0.0009, 0.0306] | 0.200 | -3.5% |

| arm | protocol calls, ungated (72 topic-samples) | protocol calls, gated (72) |
|---|---|---|
| TH-111 | citations 67 (in 40/72 topics) | citations 590 (8.2/topic) |
| TH-112 | related 0, citations 1 | related 372, citations 353 |
| TH-113 | author-works 0 | author-works 180 (2.5/topic) |
| TH-114 | not measured | search 871 (12.1/topic) |
| TH-115 | verify ~1.1/topic | verify-id 834 (11.6/topic) |

(Source: `results/q4g_analysis.md`, `results/q4_graph_analysis.md`, `results/q4_rag_audit_analysis.md`.)

- Ungated, all five arms were NOISE against CONTROL, with deltas from -0.0125 to +0.0117. They looked like CONTROL
  because they mostly ran CONTROL-style keyword search.
- **Running the graph and refinement protocols hurt.** TH-111, TH-113 and TH-114 each fell about 0.034-0.038 below
  their own ungated runs (CI90 excludes 0), used 12-23% more tokens and lost recall: TH-111 0.646 to 0.597, TH-113
  0.664 to 0.616, TH-114 0.670 to 0.621.
- TH-112's co-citation protocol ran (372 `related` calls) and bought nothing (-0.012, NS).
- **TH-115 is the only arm the protocol helped**: +0.016 against its ungated runs (CI90 [0.0009, 0.0306]) on 3.5%
  fewer tokens. The audit cannot raise precision, which is already 1.0, so the gain is in lineage (+0.037 vs CONTROL)
  and the pass count.
- Lesson for the harness: an ungated protocol prompt measures prompt wording, not the protocol. Every future
  treatment arm needs a compliance gate.

## 5. Per-split and per-topic wins and losses

### frontier: RL vs DL/reasoning vs agentic SE (arm domain mean - CONTROL domain mean)

| arm | RL Δ | DL/reasoning Δ | Agentic SE Δ |
|---|---|---|---|
| CONTROL (mean) | 0.7717 | 0.7714 | 0.8516 |
| TH-111 | -0.0717 | -0.0524 | -0.0165 |
| TH-112 | -0.0081 | -0.0065 | -0.0123 |
| TH-113 | -0.0909 | +0.0209 | -0.0135 |
| TH-114 | -0.0824 | -0.0107 | +0.0132 |
| TH-115 | -0.0133 | +0.0399 | +0.0144 |

- **RL is where the protocols lose.** TH-113 (-0.091), TH-114 (-0.082) and TH-111 (-0.072) lose most there.
  TH-112 (-0.008) and TH-115 (-0.013) are close to CONTROL.
- **DL/reasoning carries TH-115's gain** (+0.040), with TH-113 also slightly positive there (+0.021).
- **Agentic SE is flat for every arm** (-0.017 to +0.014). CONTROL is already at 0.85 there.

### frontier per topic (composite delta vs CONTROL topic mean; from `results/q4g_analysis.md`)

| topic | TH-111 | TH-112 | TH-113 | TH-114 | TH-115 |
|---|---|---|---|---|---|
| rl-grpo-rlvr | +0.0072 | -0.0107 | -0.0535 | -0.0357 | -0.0535 |
| rl-dapo-offpolicy | -0.2916 | -0.0845 | -0.3952 | -0.2666 | -0.1024 |
| rl-prm-verifiers | +0.0202 | +0.1238 | +0.0631 | -0.0155 | +0.0095 |
| rl-multiturn-agentic | -0.0845 | -0.0167 | -0.1381 | -0.0524 | +0.0440 |
| rl-reward-hacking | -0.0119 | -0.0119 | +0.0060 | -0.0298 | -0.0119 |
| rl-selfplay-curriculum | -0.0695 | -0.0486 | -0.0278 | -0.0944 | +0.0347 |
| dl-test-time-scaling | -0.2155 | -0.0691 | -0.0941 | -0.0869 | -0.0084 |
| dl-overthinking-efficiency | -0.0655 | +0.0381 | +0.0452 | +0.0631 | +0.1666 |
| dl-sparse-linear-attention | -0.0417 | -0.0060 | +0.0119 | -0.1702 | -0.0595 |
| dl-diffusion-llms | +0.1048 | +0.0691 | +0.2333 | +0.1298 | +0.0869 |
| dl-latent-reasoning | -0.0595 | -0.0774 | -0.0596 | -0.0238 | -0.0060 |
| dl-reasoning-distillation | -0.0369 | +0.0060 | -0.0119 | +0.0238 | +0.0596 |
| se-swebench-verification | 0 | -0.0893 | -0.0536 | -0.0964 | -0.0357 |
| se-agentic-code-review | -0.0750 | -0.0322 | -0.0215 | +0.1107 | +0.0928 |
| se-mcp-tool-efficiency | -0.0178 | -0.0357 | 0 | 0 | +0.0357 |
| se-multiagent-orchestration | +0.0536 | +0.1071 | +0.0893 | +0.0714 | +0.0357 |
| se-autonomous-science | -0.0179 | +0.0179 | -0.0536 | +0.0179 | -0.0179 |
| se-agent-memory-context | -0.0417 | -0.0417 | -0.0417 | -0.0238 | -0.0238 |
| **wins / losses** | 4 / 13 | 6 / 12 | 6 / 11 | 6 / 11 | 9 / 9 |

- **rl-dapo-offpolicy is the largest loss for every arm** (-0.08 to -0.40), and dl-test-time-scaling is next for
  TH-111 (-0.22). The q4g analysis reads this as the graph protocols anchoring on older, well-cited lineage and
  dropping the 2025-26 descendants. That reading has not been checked paper by paper (see next steps).
- **dl-diffusion-llms gains for every arm** (+0.07 to +0.23). se-multiagent-orchestration gains for every arm too
  (+0.04 to +0.11).

### ARB: Deep vs Wide (arm mean - CONTROL mean; W/L/tie per task, 20 tasks per split)

| theory | Deep Acc@1 Δ | Deep W/L/tie | Wide IoU Δ | Wide W/L/tie | Deep Acc@1 s1..s4 |
|---|---|---|---|---|---|
| CONTROL | 0.3333 (mean) | — | 0.1004 (mean) | — | 0.35, 0.30, 0.35 |
| TH-113 | +0.0417 | 6 / 1 / 13 | +0.0002 | 10 / 9 / 1 | 0.40, 0.35, 0.35, 0.40 |
| TH-112 | -0.0208 | 2 / 5 / 13 | -0.0113 | 10 / 10 / 0 | 0.35, 0.40, 0.25, 0.25 |
| TH-115 | -0.0583 | 1 / 6 / 13 | +0.0082 | 11 / 8 / 1 | 0.25, 0.35, 0.15, 0.35 |

- **The protocols that move ARB move it through Deep.** Wide IoU is flat for all three, within ±0.011 on a base
  of 0.100.
- **TH-113 (genealogy) helps Deep** (6 wins / 1 loss, +0.042 Acc@1, at 1.19x tokens). Lab-lineage traversal suits
  single-target questions.
- **TH-115 (audit) hurts Deep** (1/6, -0.058). An ID audit cannot help when the miss is failing to find the one
  target paper.
- Deep Acc@1 moves in steps of 0.05 (one task), so these split deltas are 1-2 tasks per sample.

### Transfer frontier to ARB (sign agreement only; every row is NOISE on ARB)

| theory | frontier Δ | ARB Δ | direction |
|---|---|---|---|
| TH-115 | +0.0137 | -0.0251 | flipped |
| TH-112 | -0.0090 | -0.0160 | same (small negative) |
| TH-113 | -0.0279 | +0.0209 | flipped |

## 6. Validity record

| run set | outcome | why | fix |
|---|---|---|---|
| CONTROL attempt 1 | invalid | OpenAlex anon budget out | 5f8a1433f +3 |
| CONTROL attempt 2 | invalid | arXiv pacing starvation | a36332681 |
| ARB CONTROL s1 (q4) | invalid | HTTP 400 read as outage | 0028fb4d4 |
| frontier ungated arms (q4) | invalid | protocol not executed | e1f543d2c |
| smoke, gsmoke runs | invalid | harness checks only | — |
| frontier CONTROL q4 s1..s3 | **valid** | 3/3 ok, clean | — |
| ARB CONTROL q4 s2..s4 | **valid** | 3/3 ok, clean | — |
| frontier q4g, 5 arms x 4 | **valid** | 20/20 ok, compliance 1.00 | — |
| ARB q4g, 3 arms x 4 | **valid** | 12/12 ok, compliance 1.00 | — |

"Clean" means 0 outages, 0 leak suspects and 0 timeouts. Attempt 1 is kept as
`results/q4_control_ABORTED_api_budget.json`. Details of the fixes:

- **Attempt 1.** Agents correctly refused to submit papers from memory. 5f8a1433f added a keyed OpenAlex Bearer
  header, a shared on-disk response cache, cross-process arXiv pacing, and an evaluator that no longer scores an API
  refusal as a hallucination. 81c0d6b1d makes outage detection match only real API refusals. 937205c9a and ba9349b29
  add a budget preflight that counts prepaid credits.
- **Attempt 2.** The global pacing let through one arXiv call every 3.1 s across about 15 agents, so searches
  crawled. a36332681 bounds the arXiv slot queue at 8 s (search falls back to OpenAlex, and a full queue reports
  `arxiv_busy`), states the time limit in the prompt and raises the timeout to 900 s on both benchmarks.
- **Ungated treatments.** TH-112 and TH-113 never called `related` or `author-works`, and TH-111 snowballed in
  only 40 of 72 topic-samples. e1f543d2c adds the call log and `protocol-check`, and fails any run below 80%
  compliance.

Other checks:

- **Theorycraft pooling.** The score responses were re-read for this report. `control_values` hold exactly the
  valid CONTROL runs. Every `status=ok` point is a q4 CONTROL run or a q4g run. Frontier carries n_failed=5 per arm:
  the invalid q4 and gsmoke runs, which are not pooled.
- **Leak audit.** The transcript leak audit flagged 0 suspects in every counted run on both benchmarks.
- **Outages.** There were 0 API outages and 0 topic or task errors in counted runs. The OpenAlex preflight passed
  for every wave; the ARB q4g run started with about $13.18 of prepaid credit.
- **Concurrency.** Frontier q4g ran as one process with 5 workers and 3 topic-workers. ARB q4g ran as 3 processes
  with 6 workers each, and ARB CONTROL as 1 process with 6 workers. ARB saw 0 `arxiv_busy` hits under either layout,
  and per-sample wall time was not longer at 3x6. Frontier arms ran 177-253 s per sample apart from one outlier,
  against a CONTROL median of 246 s.
- **Out-of-sandbox writes (did not invalidate).** ARB agents in all three arms wrote scratch files to `/tmp`
  (84 named files). TH-112-s3 created `tools_017/` one level above its workspace.

## 7. Limitations

- **N=4 vs N=3, and CONTROL was not re-run alongside.** The frontier CONTROL comes from wave q4 (ee1958c65), run earlier
  the same evening as q4g (1d36070a5), and the ARB CONTROL comes from its own q4 run. API or index drift between the waves is therefore not separated
  from the treatment effect. TH-115 rising while the other four fell argues against a uniform drift, but does not
  rule out drift.
- **Power.** Theorycraft's CI90 half-widths at this N set the smallest effect that can be resolved:

| benchmark | CONTROL SD | arm SD range | CI90 half-width | smallest resolvable Δ | relative to CONTROL |
|---|---|---|---|---|---|
| frontier | 0.0245 | 0.009-0.035 | 0.036-0.045 | about 0.04 | about 5% |
| ARB | 0.0180 | 0.020-0.051 | 0.029-0.059 | about 0.03-0.06 | about 14-27% |

- Every NOISE verdict above has |Δ| <= 0.028, inside that floor.
- For 80% power at two-sided α=0.10, n per arm is about 12.4 s²/Δ².
  - Frontier (s≈0.025): Δ=0.02 needs about 19 per arm, Δ=0.03 about 9.
  - ARB (s≈0.035): Δ=0.03 needs about 17 per arm, Δ=0.05 about 7.
- MWU at 4 vs 3 cannot go below p=0.057.
- **Saturated metrics.** Precision is 1.0 and hallucination is 0 in CONTROL on frontier. TH-115's stated mechanism
  (eliminating hallucination, raising precision) therefore cannot be tested on this benchmark. Only its side effects
  on recall, lineage and pass count are visible.
- **One model** (claude-sonnet-5-5), one ARB slice (40 tasks, seed 42), and 18 frontier topics.
- **Top-3 transfer only.** TH-111 and TH-114 were not run on ARB.

## 8. Proposed TH-116 (not registered, not run)

**TH-116: Task-shape routing. Search plus audit by default; genealogy only for single-target questions.**

- **Mechanism.** Mandatory graph expansion (citation snowball, lab genealogy, refinement loops) pulls the candidate
  set toward older, well-connected anchors and displaces the recent papers that recall-list tasks reward. On
  single-target questions, the same traversal is the shortest path to the one paper. A verify-id audit is cheap and
  removes no recall. The predicted effect is therefore conditional on task shape:
  - recall-list and wide tasks get keyword search plus the TH-115 audit and no forced expansion;
  - single-target and deep tasks get keyword search, then `author-works` genealogy (TH-113), then the audit.
- **Evidence that motivates it.**
  - On frontier, the gated graph protocols lost 0.034-0.038 against their own ungated runs, and their recall fell by
    about 0.05. TH-115, which adds only the audit, was the one arm that gained (+0.016 vs ungated), passed 18/18
    topics in 72/72 topic-samples and used 0.99x tokens.
  - The losses concentrate in RL (TH-111/113/114 at -0.07 to -0.09), with rl-dapo-offpolicy down 0.08-0.40 for
    every arm.
  - On ARB, TH-113 won Deep 6/1 (+0.042 Acc@1) while TH-115 lost Deep 1/6 (-0.058). Wide was flat for both.
  - The two single-protocol arms flip sign across benchmarks in opposite directions, which a routed arm would
    exploit.
- **Falsifiable prediction.**
  - On ARB the routed arm beats CONTROL on Deep Acc@1 by >= +0.04 with Wide IoU no worse than -0.01.
  - On frontier its composite delta is >= 0 with recall delta >= 0.
  - Falsified if the ARB Deep Acc@1 CI90 upper bound is < 0, or the frontier composite CI90 upper bound is < 0.
  - Power: needs N >= 8 per arm with CONTROL re-run in the same wave. ARB Deep alone needs about 18 per arm for 80%
    power at Δ=0.04.
- **Cost.** The prediction is at most 1.1x CONTROL tokens on ARB. TH-113 alone ran at 1.19x; routing applies
  genealogy to Deep tasks only.

## 9. Next steps

1. **Re-run CONTROL inside the same wave** as any further treatment runs, to separate drift from effect.
2. **Size N to the effect:** at least 9 per arm for Δ=0.03 on frontier, and 17 per arm on ARB.
3. **Audit rl-dapo-offpolicy paper by paper** (gold role and year vs submitted, for TH-111/113/114 vs CONTROL), to
   check the recency-displacement reading before registering TH-116.
4. **Register and run TH-116** only if step 3 supports the mechanism.
5. **Test TH-115's hallucination claim** on a benchmark where CONTROL actually hallucinates. Neither Q4 benchmark
   can show it.
6. TH-114 on ARB is optional. It is NOISE on frontier, and its gated protocol cut recall the same way TH-111's did.
