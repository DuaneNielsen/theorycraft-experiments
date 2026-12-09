# Wave 24 Pre-Registration (`Q2W24`): High-Sensitivity Elimination Sweep on `frontier-spec-ab` & `fcs-207`

- **Wave ID:** `Q2W24` (`monorepo/Q2W24-WAVE`, initiative `Q2-AGENT-WORKFLOW`)
- **Date:** `2026-12-09`
- **Experiment Dir:** `experiments/2026-12-09-q2w24-elimination-sweep`
- **Execution Host:** `ledger-host` (inside `research.slice`, reverse SSH tunnel to `devhost:4190`, rsync back to `devhost` before `lib/archive_run.py --record`, `EMCP_QUESTION=Q2`)
- **Budget Pool:** `gemini-4-hydrogen-medium` (`agy`, `0%` Claude). Authorized by Duane (2026-12-08 22:10 PST) to prioritize eliminating existing `testing`/`inconclusive` Q2 theories on our two highest-sensitivity benchmarks before investing in new theories.

## 1. Research Question & Motivation

Using Theorycraft's live empirical control profiles (`GET /api/v1/controls`), **`frontier-spec-ab`** (`SNR = delta_min / SD = 3.84`, `N_req = 2`, `~94k` tok) and **`fcs-207`** (`SNR = 1.52`, `N_req = 6` at `Nc = 5` → `4` at `Nc = 20`, `~148k` tok) are our #1 and #2 highest-sensitivity benchmarks across the entire suite (one deterministic binary test battery + one continuous optimization problem).

**Question:** Which of our `13` existing Q2 `testing` / `inconclusive` workflow theories survive screening (`CI90` clearing or overlapping `+delta_min`) vs cleanly fail to clear `delta_min` (`REJECT`, `CI90_high < delta_min`) when evaluated against **`N = 20` `CONTROL` baselines** at **`N ≥ 3` runs per theory** on both `frontier-spec-ab` (`jeffreys_net_bits`) and `fcs-207` (`speedup_eval`)?

## 2. Design, Arms & Exact Run Counts (`94` runs total)

- **Benchmarks & Pre-Registered `delta_min`:**
  - `frontier-spec-ab` (`v1`, 34 hidden binary tests, official scorer `jeffreys_net_bits`, **`delta_min = 8.4 bits`**)
  - `fcs-207` (`v1`, algorithmic optimization, official scorer `speedup_eval`, **`delta_min = 0.50`**)
- **Model:** `gemini-4-hydrogen-medium` (`agy`).
- **Control Boost (`N = 20` on both benchmarks, interleaved with treatment runs):**
  - `frontier-spec-ab` `CONTROL`: `6` existing + **`+14` new** (`s7..s20`) = `20`
  - `fcs-207` `CONTROL`: `5` existing + **`+15` new** (`s6..s20`) = `20`
- **All `13` Q2 `testing`/`inconclusive` Workflow Theories (brought to `N ≥ 3` on both benchmarks; `+33` on `frontier-spec-ab` + `+32` on `fcs-207` = `65` theory runs):**
  - `TH-048` (Kernel-First Vertical-Slice): `fs +3`, `fcs +3`
  - `TH-052` (Parallel-Distill-Refine): `fs +3`, `fcs +0` (already `n=5`)
  - `TH-053` (Fresh Context Resets per Vertical Slice): `fs +3`, `fcs +3`
  - `TH-055` (LLM-Auto-Generated `AGENTS.md`): `fs +3`, `fcs +3`
  - `TH-060` (AlphaCodium Flow Engineering): `fs +3`, `fcs +3`
  - `TH-061` (Harper Reed Upfront `prompt_plan.md`): `fs +3`, `fcs +3`
  - `TH-065` (MapCoder 4-Stage Pipeline): `fs +0` (already `n=4`), `fcs +0` (already `n=5`) — *included for reference/pooled check*
  - `TH-066` (MetaGPT 3-Role SOP Handoff): `fs +3`, `fcs +3`
  - `TH-067` (Minimal Human-Written `AGENTS.md`): `fs +3`, `fcs +3`
  - `TH-072` (AgentCoder: Blind Spec-Only Test Designer + Programmer Fix): `fs +3`, `fcs +2` (already `n=1`)
  - `TH-081` (Reflexion: 2-Round Verbal Episodic Self-Reflection): `fs +3`, `fcs +3`
  - `TH-098` (Profile- & Bottleneck-Guided Iterative Search): `fs +3`, `fcs +3`
  - `TH-119` (Stacked Champions: MapCoder Build + RepoAudit Review): `fs +0` (already `n=4`), `fcs +3`
- **Excluded (already settled or out of scope):** `TH-124` (retired, superseded by `TH-125`), `TH-120` (inconclusive compute control), `TH-125` (paused multi-checkpoint SCB), `TH-100` (DNA-specific).
- **Total New Runs:** `29` CONTROL + `65` theory = **`94` runs** (`~19.1M` `agy` tokens, `0%` Claude).

## 3. Metrics & Classification Rule

- **Primary Official Metrics:** `jeffreys_net_bits` on `frontier-spec-ab` (`delta_min = 8.4 bits`); `speedup_eval` on `fcs-207` (`delta_min = 0.50`).
- **Analysis:** Report medians, means, exact Hodges–Lehmann CI90 + exact Mann–Whitney U `p` + Cliff's `δ` (non-parametric primary), Welch CI90 (Theorycraft parity), token ratio vs `CONTROL`, and Theorycraft `rule-advice` cell verdicts.
- **Elimination & Follow-Up Rule:**
  - Any theory whose `CI90_high < delta_min` on BOTH `frontier-spec-ab` and `fcs-207` is a prime elimination candidate (top up from `N=3 → 5` if needed for Theorycraft's `n ≥ 5` powered `REJECT*` threshold to flip status to `rejected`).
  - Any theory clearing `delta_min` on either benchmark is flagged for follow-up against compute-matched `TH-116` (`BoN-2`) / `TH-120` (`BoN-3`).
- **Zero Oracle Leakage:** Agents run in clean isolated workspaces containing ONLY `SPEC.md` (for `frontier-spec-ab`) or `statement.txt` (for `fcs-207`). Hidden tests (`hidden_tests.mjs`, `testdata/`, `chk_207`) are evaluated strictly post-hoc outside the agent workspace, and every agent log is scanned for leak patterns.

## 4. Smoke Rules & Smoke Gate

- **Smoke Design:** 4 sparse runs (`--mode smoke`, `stage="smoke"`) exercising BOTH benchmarks and BOTH `CONTROL` + catalog theory paths:
  - `frontier-spec-ab`: `CONTROL` (`s7`), `TH-052` (`s1`)
  - `fcs-207`: `CONTROL` (`s6`), `TH-098` (`s1`)
- **Explicit Smoke-Gate Policy (`plans/scripts/smoke-gate-lib.mjs`):**
  - `per_benchmark`:
    - `frontier-spec-ab`: `metric: "s_test"`, `direction: "higher"`, `floor: 0`, `ceiling: 1`
    - `fcs-207`: `metric: "score"`, `direction: "higher"`, `floor: 0`, `ceiling: "none"` (unbounded/0..100+ algorithmic score)
  - `cells` (explicit 4 sparse cells): `(frontier-spec-ab, CONTROL)`, `(frontier-spec-ab, TH-052)`, `(fcs-207, CONTROL)`, `(fcs-207, TH-098)` on `gemini-4-hydrogen-medium`.
  - `allow_budget_timeout: false`.
- **Gate Failure Conditions:** `0` timeouts, `0` leaks, valid non-floor/non-ceiling scores per benchmark, all 4 archived to archive-disk via `lib/archive_run.py --record`. Clean smoke runs count toward the 94-run total (leaving 90 remaining runs in `BATCH`, ordered most-decisive first with interleaved `CONTROL`).
