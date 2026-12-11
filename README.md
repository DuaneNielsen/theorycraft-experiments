# theorycraft-experiments

The code behind the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger: every theory tested, the benchmarks it was tested on, the wave runners that produced the recorded runs, and the scorers that score them.

## Layout

```text
theories/<theory id>/     one folder per ledger theory: README.md, CARD.md (protocol card with the exact prompt), and the theory's own wave runs
benchmarks/<bench id>/    one folder per published benchmark: task, harness, scorer glue, ABOUT.md, and its single-benchmark wave runs
scorers/                  the ledger's scorer plugins (Node, JSON over stdio)
lib/                      shared helpers (ledger client, sandbox, agent CLI, theory prompt catalog), kept once
lib/experiments/          wave runners that span several benchmarks
```

Every wave directory lives in exactly one place. A wave that ran one theory sits in that theory's folder; a wave on one benchmark sits in that benchmark's folder; the rest are in `lib/experiments/`. Each theory README and benchmark ABOUT lists every wave that ran it, wherever it lives.

## How runs cite code

A Theorycraft run cites its code as `{repo, commit, path}`: `repo` is `DuaneNielsen/theorycraft-experiments`, `commit` the commit of this repository the run used, and `path` the directory (or file) of the wave runner, theory or benchmark. History up to the scorer import was extracted from the private research repository with every path moved to the layout above, so a run's commit here corresponds to the research commit it ran at.

## Theories

62 theories; 15 have their own code, the other 47 are prompt-only (their arm is a prompt run by shared wave runners).

| theory | name | kind | paper | benchmarks it ran on |
|---|---|---|---|---|
| [TH-047](theories/TH-047/) | Executable-Proof Milestone Gate | prompt |  | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-048](theories/TH-048/) | Kernel-First Vertical-Slice Staged Milestones | prompt |  | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-049](theories/TH-049/) | Cross-Model Source-Blind Verifier | prompt |  | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, scb-file_backup |
| [TH-051](theories/TH-051/) | Stateful Metamorphic & Property-Based Spec Gate | prompt |  | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-052](theories/TH-052/) | Parallel-Distill-Refine (PDR) | prompt | [paper](https://arxiv.org/abs/2604.16529) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-053](theories/TH-053/) | Fresh Context Resets per Vertical Slice | prompt | [paper](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | fcs-207, frontier-spec-ab |
| [TH-055](theories/TH-055/) | LLM-Auto-Generated AGENTS.md | prompt | [paper](https://arxiv.org/abs/2602.11988) | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-056](theories/TH-056/) | CoverUp Coverage-Guided Iterative Hardening | prompt | [paper](https://arxiv.org/abs/2403.16218) | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-057](theories/TH-057/) | Meta ACH / MutGen Mutation-Guided Hardening | prompt | [paper](https://arxiv.org/abs/2501.12862) | fb-fastapi, fb-pytest, frontier-spec-ab, ircv3, scb-file_backup |
| [TH-059](theories/TH-059/) | Chain-of-Verification (CoVe) for Code | prompt | [paper](https://arxiv.org/abs/2309.11495) | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-060](theories/TH-060/) | AlphaCodium Flow Engineering | prompt | [paper](https://arxiv.org/abs/2401.08500) | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-061](theories/TH-061/) | Harper Reed Upfront prompt_plan.md Workflow | prompt |  | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-062](theories/TH-062/) | LDB: Step-by-Step Runtime Trace Debugging | prompt | [paper](https://arxiv.org/abs/2402.16906) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, promql, scb-file_backup |
| [TH-064](theories/TH-064/) | TDD-Agent Dual-Track Co-Evolution | prompt |  | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-065](theories/TH-065/) | MapCoder 4-Stage Pipeline | prompt | [paper](https://arxiv.org/abs/2405.11403) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, frontier-spec-ab, ircv3, lossy-dna, scb-dag_execution, scb-file_backup |
| [TH-066](theories/TH-066/) | MetaGPT / Role-Based SOP Handoff | prompt | [paper](https://arxiv.org/abs/2308.00352) | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-067](theories/TH-067/) | Minimal Human-Written AGENTS.md | prompt | [paper](https://arxiv.org/abs/2602.11988) | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-070](theories/TH-070/) | SatisFix: Mitigating Specification Satisficing | prompt | [paper](https://arxiv.org/abs/2611.16289) | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-072](theories/TH-072/) | AgentCoder: Blind Spec-Only Test Designer + Programmer Fix | prompt | [paper](https://arxiv.org/abs/2312.13010) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, frontier-spec-ab, promql, scb-file_backup |
| [TH-073](theories/TH-073/) | Property-Generated Solver (PGS): Separate PBT Agent + Shrunk Counterexamples | prompt |  | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-074](theories/TH-074/) | ContractEval / PACT: Precondition & Negative-Input Contract Enforcement | prompt |  | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, scb-file_backup |
| [TH-075](theories/TH-075/) | Self-Debugging: Static Line-by-Line Code Walkthrough | prompt | [paper](https://arxiv.org/abs/2304.05128) | fb-fastapi, fb-pytest, scb-file_backup |
| [TH-077](theories/TH-077/) | TraceCoder: 2-Round Trace-Driven Causal Analysis + Lesson Log | prompt |  | fb-fastapi, fb-pytest, promql, scb-file_backup |
| [TH-078](theories/TH-078/) | CodeX-Verify: 4 Orthogonal Specialist Verification Lenses | prompt | [paper](https://arxiv.org/abs/2511.16708) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, scb-file_backup |
| [TH-079](theories/TH-079/) | TRAILS: Spec-Only Category-Partitioning Conformance Testing | prompt |  | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, promql, scb-file_backup |
| [TH-080](theories/TH-080/) | PSM: Model-Based Protocol/Behavioral State-Machine Testing | prompt |  | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, scb-file_backup |
| [TH-081](theories/TH-081/) | Reflexion: 2-Round Verbal Episodic Self-Reflection Memory | prompt | [paper](https://arxiv.org/abs/2303.11366) | fb-fastapi, fb-pytest, fcs-207, frontier-spec-ab, scb-file_backup |
| [TH-082](theories/TH-082/) | Stacked Champions: ContractEval + LDB Runtime Trace Debugging | prompt | [paper](https://arxiv.org/abs/2402.16906) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fb-pytest, fcs-189, fcs-207, scb-file_backup |
| [TH-090](theories/TH-090/) | Clean-Slate Distilled Restart | prompt | [paper](https://arxiv.org/abs/2505.06120) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover |
| [TH-091](theories/TH-091/) | Targeted Test Impact Analysis (TDAD) | prompt | [paper](https://arxiv.org/abs/2603.17973) | tdad-tia |
| [TH-092](theories/TH-092/) | Gherkin BDD Spec | prompt |  | frontier-spec-ab, minimail-spec-ab |
| [TH-093](theories/TH-093/) | Typed Schema + Invariants TOML | code |  | bitemp-policy, frontier-plan-engine, frontier-spec-ab, minimail-spec-ab |
| [TH-094](theories/TH-094/) | Visible Unit Tests Only | prompt |  | frontier-spec-ab, minimail-spec-ab |
| [TH-095](theories/TH-095/) | Black-Box Simulator | prompt |  | frontier-spec-ab, minimail-spec-ab |
| [TH-096](theories/TH-096/) | Ambig-SWE ask_oracle | prompt |  | frontier-spec-ab, minimail-spec-ab |
| [TH-097](theories/TH-097/) | Hardened Clean-Slate + Public argmin | code | [paper](https://arxiv.org/abs/2505.06120) | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fcs-189, fcs-207, lossy-dna, scb-file_backup |
| [TH-098](theories/TH-098/) | Profile- & Bottleneck-Guided Iterative Search | prompt |  | fcs-207, frontier-spec-ab, lossy-dna |
| [TH-100](theories/TH-100/) | Constrained Dual-Objective Decomposition (Exact-Core + Marginal-Budget Allocator) | prompt |  | lossy-dna |
| [TH-101](theories/TH-101/) | Agent-Self-Compiled Typed TOML (Prose -> SPEC.toml -> Clean Build) | code |  | frontier-spec-ab, scb-file_backup |
| [TH-103](theories/TH-103/) | Budgeted Structured ask_oracle (Upfront Ambiguity Triage, Q=3) | prompt |  | frontier-spec-ab |
| [TH-104](theories/TH-104/) | Readable Rehearsal Simulation Code (.sim.js) | code |  | frontier-spec-ab |
| [TH-105](theories/TH-105/) | BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter | prompt | [paper](https://arxiv.org/abs/2501.15134) | fb-fastapi, ircv3, scb-file_backup |
| [TH-106](theories/TH-106/) | RepoAudit: Demand-Driven Call-Graph Path Auditing | prompt | [paper](https://arxiv.org/abs/2501.18160) | fb-fastapi, fcs-189, frontier-spec-ab, ircv3, lossy-dna, promql, scb-dag_execution, scb-file_backup, smt-uflra |
| [TH-107](theories/TH-107/) | SWE-Review: Closed-Loop Repo-Exploring PR Review | prompt | [paper](https://arxiv.org/abs/2607.06065) | frontier-spec-ab, ircv3 |
| [TH-108](theories/TH-108/) | Counterfactual Proof-of-Bug Review Filter | prompt |  | frontier-spec-ab, ircv3 |
| [TH-109](theories/TH-109/) | Adversarial Prosecutor / Defense + Semi-Formal Path Certificates | prompt |  | ircv3 |
| [TH-110](theories/TH-110/) | Agentic Symbolic Execution Review | prompt |  | fb-fastapi, frontier-spec-ab, ircv3, scb-file_backup |
| [TH-111](theories/TH-111/) | 2-Hop Citation Snowballing (GoR) | code | [paper](https://arxiv.org/abs/2605.29234) | autoresearch-bench-s42, frontier-ai-lit-2026, theory-yield-q2, theory-yield-q4 |
| [TH-112](theories/TH-112/) | Bibliographic Coupling + Co-Citation PPR | code | [paper](https://arxiv.org/abs/2601.03260) | autoresearch-bench, autoresearch-bench-s42, frontier-ai-lit-2026, theory-yield-q2, theory-yield-q4 |
| [TH-113](theories/TH-113/) | Academic Genealogy & Lab-Tree Expansion | code | [paper](https://arxiv.org/abs/2605.29234) | autoresearch-bench, autoresearch-bench-s42, frontier-ai-lit-2026, theory-yield-q2, theory-yield-q4 |
| [TH-114](theories/TH-114/) | Multi-Phase Full-Text RAG + Query Refinement (PaperQA2) | code | [paper](https://arxiv.org/abs/2409.13740) | autoresearch-bench-s42, frontier-ai-lit-2026, theory-yield-q2, theory-yield-q4 |
| [TH-115](theories/TH-115/) | Retrieve-Rerank + Zero-Assumption API Audit (OpenScholar + CiteCheck) | code | [paper](https://arxiv.org/abs/2411.14199) | autoresearch-bench, autoresearch-bench-s42, frontier-ai-lit-2026, theory-yield-q2, theory-yield-q4 |
| [TH-116](theories/TH-116/) | Best-of-2 Independent + Public argmax (Compute-Matched Control) | prompt |  | algotune-burgers, algotune-vanderpol, algotune-vertex-cover, fb-fastapi, fcs-189, fcs-207, frontier-spec-ab, ircv3, lossy-dna, promql, scb-dag_execution, scb-file_backup, smt-uflra |
| [TH-117](theories/TH-117/) | Model power: Opus beats Sonnet at literature discovery | code |  | autoresearch-bench-s42, theory-yield-q2, theory-yield-q4 |
| [TH-118](theories/TH-118/) | Deep research: an orchestrator with parallel research subagents beats a single Sonnet agent | prompt |  | autoresearch-bench-s42, theory-yield-q2, theory-yield-q4 |
| [TH-119](theories/TH-119/) | Stacked Champions: MapCoder Build + RepoAudit Review | prompt | [paper](https://arxiv.org/abs/2501.18160) | fcs-207, frontier-spec-ab, ircv3, lossy-dna, scb-dag_execution, scb-file_backup |
| [TH-120](theories/TH-120/) | Best-of-3 Independent + Public argmax (Compute-Matched Control) | code |  | algotune-burgers, algotune-vanderpol |
| [TH-121](theories/TH-121/) | Regression-Gated RepoAudit (Stage-1 Snapshot + Public-Check Gate) | code | [paper](https://arxiv.org/abs/2501.18160) | frontier-spec-ab, lossy-dna, scb-dag_execution, scb-file_backup |
| [TH-122](theories/TH-122/) | Completeness Pass (REQUIREMENTS.md triage, then oracle only on VAGUE/MISSING) | prompt |  |  |
| [TH-123](theories/TH-123/) | Cross-Family RepoAudit (Claude Sonnet 5.5 Auditing Hydrogen Stage 1) | code | [paper](https://arxiv.org/abs/2501.18160) | scb-dag_execution, scb-file_backup |
| [TH-124](theories/TH-124/) | Monotonic Compiled Spec (TH-101 v2) + Cross-Family Stage-2 Auditor (TH-123) | code |  | scb-dag_execution, scb-file_backup |
| [TH-125](theories/TH-125/) | Monotonic Compiled Spec + Executable Prior-Checkpoint Prose Fixtures + Cross-Family RepoAudit | code |  | scb-dag_execution, scb-file_backup |

## Benchmarks

| benchmark | what | waves |
|---|---|---|
| [smt-uflra](benchmarks/smt-uflra/ABOUT.md) | SMT-LIB2 QF_UFLRA / QF_UFLIA / QF_AUFLIA solver | 1 |
| [mvcc-ssi](benchmarks/mvcc-ssi/ABOUT.md) | MVCC + Serializable Snapshot Isolation KV engine | 1 |
| [bitemp-policy](benchmarks/bitemp-policy/ABOUT.md) | Bitemporal stratified policy-rule engine | 1 |
| [lossy-dna](benchmarks/lossy-dna/ABOUT.md) | Lossy DNA compression | 3 |
| [ircv3](benchmarks/ircv3/ABOUT.md) | IRCv3 chat server | 3 |
| [promql](benchmarks/promql/ABOUT.md) | Prometheus PromQL + TSDB | 1 |
| [scim2](benchmarks/scim2/ABOUT.md) | SCIM 2.0 provisioning server | 0 |
| [swe-refactor](benchmarks/swe-refactor/ABOUT.md) | Java Extract-and-Move-Method refactoring | 0 |
| [tdad-tia](benchmarks/tdad-tia/ABOUT.md) | Test-impact analysis on Flask | 0 |
| [frontier-ai-lit-2026](benchmarks/frontier-ai-lit-2026/ABOUT.md) | Post-cutoff scientific literature discovery | 0 |
| [algotune-burgers](benchmarks/algotune-burgers/ABOUT.md) | AlgoTune `pde_burgers1d`: speed up a 1-D Burgers PDE solver | 4 |
| [algotune-vanderpol](benchmarks/algotune-vanderpol/ABOUT.md) | AlgoTune `ode_stiff_vanderpol`: speed up a stiff Van der Pol ODE solver | 6 |
| [algotune-vertex-cover](benchmarks/algotune-vertex-cover/ABOUT.md) | AlgoTune `vertex_cover`: speed up an exact minimum vertex cover solver | 2 |
| [fcs-189](benchmarks/fcs-189/ABOUT.md) | Frontier-CS algorithmic problem 189 (C++) | 1 |
| [fcs-207](benchmarks/fcs-207/ABOUT.md) | Frontier-CS algorithmic problem 207 (C++) | 3 |
| [scb-dag_execution](benchmarks/scb-dag_execution/ABOUT.md) | SlopCodeBench `dag_execution`: build a multi-checkpoint DAG pipeline executor | 7 |
| [scb-file_backup](benchmarks/scb-file_backup/ABOUT.md) | SlopCodeBench `file_backup`: build a multi-checkpoint scheduled backup tool | 11 |
| [fb-fastapi](benchmarks/fb-fastapi/ABOUT.md) | FeatureBench FastAPI task: implement a feature in FastAPI under held-out fail-to-pass tests | 1 |
| [autoresearch-bench-s42](benchmarks/autoresearch-bench-s42/ABOUT.md) | AutoResearchBench slice (scientific literature discovery) | 0 |
| [autoresearch-bench](benchmarks/autoresearch-bench/ABOUT.md) | AutoResearchBench slice (scientific literature discovery) (superseded id) | 0 |

Not included: `frontier-spec-ab` and `frontier-plan-engine` (built on a private planning-tool format), `minimail-spec-ab` (awaiting a ruling), and benchmarks with no recorded runs. Theory folders say which of their runs used them.

## Scorers

See [`scorers/README.md`](scorers/README.md).

## Data and licences

- The code here is MIT licensed, see [LICENSE](LICENSE).
- Third-party suites and datasets that a benchmark fetches keep their own licences; each benchmark's ABOUT.md says what is fetched and what is included.
- Hidden tests and gold sets are included, so these benchmarks are not contamination-protected.
- Host names and paths are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`). Private hosts, paths and credentials-store names were replaced across all history.
