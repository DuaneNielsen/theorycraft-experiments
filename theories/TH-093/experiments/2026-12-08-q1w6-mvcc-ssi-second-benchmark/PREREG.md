# Q1W6 PREREG: do information-not-format and the completeness pass replicate on a second benchmark? (mvcc-ssi, Sonnet and Neon)

Status: PRE-REGISTERED, written before any run, screener included. No result in this file; RESULTS.md is written after the runs. Wave spec: plan://artifact/monorepo/Q1W6-WAVE-SPEC (sha256 400e01e2...0cf5). Smoke policy: plan://artifact/monorepo/Q1W6-SMOKE-POLICY (sha256 320bbb20...c95).

## Question

Does information-not-format and the completeness pass replicate on a second benchmark? On mvcc-ssi (a small Rust MVCC/SSI engine), compare a vague-prose CONTROL, a complete spec built from the same atoms (TH-093 information level), and COMPLETENESS-PASS-V2 (TH-122 v2) with a Gemini oracle, on Sonnet and Neon. Q1W4/Q1W5 produced these results on one benchmark (frontier-spec-ab, Neon only); this wave is the second benchmark and adds a second model family.

## Fixed design

- **Benchmark:** mvcc-ssi (benchmarks/mvcc-ssi, 219 tests, oracle.py reference scores 100%, naive-SI stub 94/219 = 0.429). It has no public/hidden split yet; the split is fixed in prep (see Public/hidden split) before any scored run.
- **Models:** claude-sonnet-5-5 (family claude), gemini-4-neon-medium (family gemini).
- **Newly run arms:** CONTROL (vague prose), TH-093 (complete spec built from the same atoms, information level), TH-122-v2 (completeness pass v2 with a Gemini oracle).
- **Reused arms:** none. No existing Theorycraft runs or labels are used as controls; no run ids are reused. Every arm is built fresh on mvcc-ssi (there are no mvcc-ssi runs in Theorycraft today). The Q1W4/Q1W5 frontier-spec-ab runs are a different benchmark and enter only as extra cells in the pooled meta-analysis, not as controls here.
- **Cells:** 2 (mvcc-ssi x claude, mvcc-ssi x gemini). 3 arms x 2 models x N = 24 scored builds.
- **N per arm per cell:** 4. A clean smoke run counts toward N; a pilot (including the screener) does not.
- **Metric:** hidden s_test (pass fraction over the hidden tests), direction higher is better. delta_min = 0.05. No per-benchmark metrics, no explicit cells beyond the 2 above.
- **Runner and host:** devhost-researchq, the Q1W4 runner and sandbox (lib/sandbox.py, own netns, egress allowlist), adapted from run_ab.py; builds through researchq, analysis through testq. 900 s per build unless prep shows the build needs the 420-900 s window (fixed in the manifest before the first scored run, equal across arms).
- **Budget:** no spend asks and no token gates. A budget-capped timeout is NOT acceptable (allow_budget_timeout = false): a build that hits the wall-clock cap is scored as run, but a build ended by a token or spend cap is an unclean harness and fails the smoke gate.

## Classification rule (README Measurement Standard item 1)

Per cell and per contrast, Welch CI90 on the difference in hidden s_test; ACCEPT if the lower bound L &gt; delta_min (0.05); REJECT if the upper bound U &lt; delta_min; INCONCLUSIVE otherwise. SIGNIFICANT only if the CI excludes 0 and |diff| &gt;= 0.05. Never reject on NOISE. Also reported: medians, IQRs, full score vectors, exact MW-U, Cliff's delta, Jeffreys-smoothed signed surprisal per hidden test, and a DerSimonian-Laird random-effects pool across cells (these two cells plus the earlier frontier-spec-ab cells where the theory was run). Item 2: selection, distillation and early stopping inspect only public tests, never hidden s_test. Item 3: any multi-round arm keeps every round in its own directory and selects argmax on public score.

Contrasts, per model: (1) TH-093 vs CONTROL (information level), (2) TH-122-v2 vs CONTROL (completeness pass), (3) TH-122-v2 vs TH-093 (is the pass worth its cost over just being complete). Primary verdicts are 1 and 2. N = 4 means exact MW-U cannot go below p = 0.0286, so under item 5 an N = 4 ACCEPT counts only with MW-U p &lt; 0.05 as well; resolution below about 5 pp is not available.

## Theory scope (item 5 cells)

- **TH-093** (complete information beats formatting): scope left **unscoped**: all benchmarks and all model families. This wave contributes 2 cells (mvcc-ssi x claude, mvcc-ssi x gemini).
- **TH-122** (completeness pass; version under test v2): scope left **unscoped**: all benchmarks and all model families. A prompt change is a new version that starts at testing; v2 evidence is kept apart from v1. This wave contributes 2 cells.
- No theory in this wave claims a restricted cell set. Status stays `testing` unless the item 5 accepted rule is met on the ledger; this wave alone cannot move it past a single benchmark, and any status change goes through a Theorycraft theory log citing run ids.

## Compute-matched baseline (item 4) and how it is satisfied

Baseline named by the wave spec: **TH-120** (BoN-k with public argmax, k matched to tokens; TH-116 BoN-2 for about 2x, TH-120 BoN-3 for about 3x).

TH-122-v2 spent about 2.4x CONTROL's tokens on frontier-spec-ab (964k vs 408k median ledger tokens), so item 4 applies to it (it is over 1.5x and about 2x). Pre-registered requirement and plan:

1. The three arms above are the **base wave**. It does not by itself satisfy item 4 for v2.
2. **Trigger:** if TH-122-v2 ACCEPTs vs CONTROL in a cell (item 1 rule), a **BoN arm over CONTROL in that same cell** is run afterwards as the compute-matched comparison. Primary is TH-120 BoN-3 (k = 3; about 3x CONTROL, the more generous baseline), with TH-116 BoN-2 reported alongside (v2 sits closer to 2x). Design mirrors Q1W5: rounds are independent CONTROL builds from scratch, each in its own directory; winner = argmax over rounds of PUBLIC score, tie-break lowest round index; hidden s_test is read only for the winner; BoN tokens = sum of all rounds. Grouping into triples (and pairs) is fixed in the wave manifest before the BoN builds start. CONTROL runs from the base wave may be reused in rotated slots as in Q1W5, with the reuse caveats restated.
3. **Contrast:** TH-122-v2 vs BoN-3 (primary) and vs BoN-2, hidden s_test, N = 4 triples vs 4, delta_min 0.05. v2 is credited as beating its compute-matched baseline only if it ACCEPTs against BoN-3 and clears BoN-2 (ACCEPT or SIGNIFICANT), per the Q1W5 outcome table. The BoN arm is a new, separately registered extension (its own manifest block, run ids not yet assigned) and is NOT a reused arm.
4. If v2 does not ACCEPT vs CONTROL in a cell, the BoN arm is not run in that cell and v2 is not credited there; the item 4 requirement for acceptance then stays unmet.

**Public-test degeneracy (known property of frontier-spec-ab, carried forward).** On frontier-spec-ab the public s_val was saturated (s_val = 1 in 16 of 16 Q1W4 runs, including every CONTROL run), so public argmax carried no selection signal and BoN-3 collapsed to one random CONTROL draw at 3x cost; only an oracle best-of-3 (not a compliant selector) reached 0.8235. If mvcc-ssi's public split behaves the same, BoN cannot be a meaningful baseline and the comparison would be uninformative. Therefore the **mvcc-ssi public split must be stratified to be informative**, and this is fixed now:

- About 20 to 25 public tests drawn **across every category** (protocol_and_mvcc 15, hermitage_si 14, liveness_nonblocking 12, hermitage_ssi 18, randomized_conflict_free 40, randomized_ssi_dsg 120), proportional with a floor of 2 per category, **including SSI and conflict-free tests**, because the natural split (protocol, SI, liveness) saturates as public: the naive-SI stub passes all of those.
- The split is drawn once, by a seeded stratified sample, and committed before any scored run; hidden tests are all others. No test moves between sets after any result is seen.
- **Informativeness checks, run in prep before scored runs and recorded in the manifest:** oracle.py scores 1.0 public and hidden; the naive-SI stub scores clearly below 1.0 public (it must fail public SSI tests); the 2 screener CONTROL runs must not both be at public 1.0 while hidden is below 1.0. If public is saturated for CONTROL while hidden is not, the split is re-stratified once toward the failing categories (a prep revision, logged, made before any scored run and using only screener data), else the BoN arm is declared uninformative in advance and reported as such rather than interpreted.
- A BoN verdict is only reported as compute-matched evidence if CONTROL public scores show spread (not all equal) across the BoN rounds; otherwise the result is labelled "no selection signal", as in Q1W5, with an oracle-best-of-k diagnostic (not a verdict).

## Prep screener (go/no-go before any scored run)

> **Amended:** the mvcc-ssi screener was NO-GO; the wave moved to frontier-plan-engine under [PREREG-AMEND-1.md](PREREG-AMEND-1.md) (floor rule, public-saturation check, new screener gates, author-cluster threat to validity).

Screener runs are pilots: they do not count toward N and are not scored arms.

1. Run **2 Sonnet CONTROL screener runs** on the degraded prose. **GO only if both score at or below 0.80 hidden.**
2. If either scores above 0.80, degrade the prose **once more** (project-specific choices only: error codes, response shapes, SIREAD retention, range-lock boundaries; not the textbook SSI), and re-screen with 2 fresh Sonnet runs under the same rule.
3. If still above 0.80, **fall back to es2024-regexp** (T1 public, tiers as atom groups). That is a new benchmark: this PREREG is then superseded by a new one written before any es2024-regexp scored run, with the same arms, models, N, delta_min and classification rule.
4. The degraded prose and the complete spec are built from the same atoms (atoms.json, graded from spec.md and oracle.py) and frozen with sha256 before the first scored run. The CONTROL, TH-093 and v2 prompts are frozen with the manifest.

## Smoke rules and gate

- Metric s_test, direction higher; no per-benchmark metrics, no explicit cells.
- Floor and ceiling are auto (derived from the oracle and naive-SI stub: ceiling 1.0, floor 0.429 of hidden; fixed in the manifest at prep).
- A clean smoke run counts toward N. A pilot (incl. the screener) does not.
- **Smoke gate fails the wave if any of:** an unclean harness (sandbox, runner, auth or scorer fault, token/budget-capped timeout); a cell at floor or ceiling (every smoke run in a cell at or at the floor, or at the ceiling, so the cell cannot discriminate); a leak (hidden tests, oracle.py, the complete spec or a Q1 result visible to a CONTROL or non-oracle build, or a build reading outside its sandbox allowlist).
- Infrastructure failures before the agent starts (agy auth, sandbox setup) are rerun under the same sample id and logged in the manifest. A timeout or empty deliverable scores 0 and stays in N.

## Expectations (stated before data)

Screener expectation: degraded CONTROL 0.55 to 0.80 hidden (an estimate, not measured; anchor frontier-spec-ab prose control 0.706 to 0.735, naive-SI floor 0.429, bitemp as the failure case at 0.93 to 0.95). TH-093 near 0.97 to 1.0. v2 between CONTROL and TH-093, at about 2.4x CONTROL tokens. On Sonnet the textbook-SSI prior may inflate CONTROL; that is why the screener gates the wave.

## What each outcome means

- **TH-093 ACCEPT vs CONTROL in both models:** information-not-format replicates on a second benchmark and a second family; TH-093 gains two more cells.
- **v2 ACCEPT vs CONTROL:** trigger the BoN-3 / BoN-2 compute-matched extension in that cell; no v2 credit until it is run.
- **v2 vs TH-093 REJECT or INCONCLUSIVE:** the pass does not beat simply being complete; note cost (v2 dominated by TH-093 on cost in Q1W4).
- **REJECT or INCONCLUSIVE anywhere:** reported with its interval; one cell never rejects a theory (item 5 needs 2 cells at N &gt;= 6).
- **Smoke gate fails:** the wave stops and is reported as failed; no scored result is interpreted.

## Process

No Frontier MCP or CLI calls from the runner. Analysis scripts and tests run through testq; builds through researchq (research.slice, 2 slots). Raw outputs stay on archive-disk evidence paths, not in git. Commit by explicit path, no AI attribution.
