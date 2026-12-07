"""Catalog of all 27 general agentic coding theories tested across Waves 4-7 (TH-047..TH-082).

Every prompt in this catalog is 100% domain-generic (zero benchmark-specific
hints) so FeatureBench (pytest, fastapi) and SlopCodeBench (file_backup) run
the exact same versioned protocol in Wave 8.

Theory kinds:
- "build":                 Single build pass wrapped via apply_build_prompt().
- "pre_gen_agents_md":     Pre-build pass generates AGENTS.md from the task
                           spec, followed by the build pass (TH-055).
- "post_build":            Baseline build pass, then verify_prompt pass, and
                           (when fix_prompt is non-empty) a separate fix_prompt
                           pass.
- "two_round_post_build":  Baseline build pass, then Round 1 (verify_prompt /
                           round1_prompt) and Round 2 (fix_prompt /
                           round2_prompt).
- "cross_model_verifier":  Baseline build pass on the builder model, then
                           verify_prompt on the cross-model verifier, then
                           fix_prompt on the builder model (TH-049).
"""

from __future__ import annotations

from typing import Any

VALID_KINDS = frozenset(
    {
        "build",
        "pre_gen_agents_md",
        "post_build",
        "two_round_post_build",
        "cross_model_verifier",
        "clean_slate_restart",
        "spec_format",
        "evolutionary",
    }
)


def _entry(
    *,
    id: str,
    slug: str,
    name: str,
    kind: str,
    paper: str,
    summary: str,
    build_prefix: str = "",
    build_suffix: str = "",
    pre_gen_prompt: str = "",
    verify_prompt: str = "",
    fix_prompt: str = "",
    separate_fix_pass: bool = False,
) -> dict[str, Any]:
    if kind not in VALID_KINDS:
        raise ValueError(f"Invalid theory kind {kind!r} for {id}")
    record: dict[str, Any] = {
        "id": id,
        "slug": slug,
        "name": name,
        "kind": kind,
        "paper": paper,
        "summary": summary,
        "build_prefix": build_prefix.strip(),
        "build_suffix": build_suffix.strip(),
        "pre_gen_prompt": pre_gen_prompt.strip(),
        "verify_prompt": verify_prompt.strip(),
        "fix_prompt": fix_prompt.strip(),
        "separate_fix_pass": separate_fix_pass,
    }
    if kind == "two_round_post_build":
        record["round1_prompt"] = record["verify_prompt"]
        record["round2_prompt"] = record["fix_prompt"]
    return record


THEORIES: dict[str, dict[str, Any]] = {
    # ------------------------------------------------------------------
    # Build-time theories (9: 8 "build" + 1 "pre_gen_agents_md")
    # ------------------------------------------------------------------
    "TH-047": _entry(
        id="TH-047",
        slug="th047-exec-gate",
        name="Executable-Proof Milestone Gate",
        kind="build",
        paper="Wave 1 / Owner Pivot (2026-12-03)",
        summary="Mandates writing and passing a runnable black-box verification script (>= 10 live assertions) before finishing.",
        build_suffix="""
[EXECUTABLE-PROOF GATE REQUIREMENT]
Before you consider the task complete, you MUST write and execute a standalone black-box verification script (`/tmp/emcp_th047_verify.py`) that exercises the real public API, CLI, or runtime behavior end-to-end with at least 10 concrete assertions derived directly from the specification (covering core operations, edge cases, and error paths).
1. Run `/tmp/emcp_th047_verify.py` and verify it exits with code 0 and all assertions pass.
2. If any assertion fails, fix the implementation and re-run until exit code is 0.
3. Remove `/tmp/emcp_th047_verify.py` after it passes so no temporary files remain in the workspace.
""",
    ),
    "TH-048": _entry(
        id="TH-048",
        slug="th048-staged-slices",
        name="Kernel-First Vertical-Slice Staged Milestones",
        kind="build",
        paper="Wave 1 / 4-Model Consensus (2026-12-03)",
        summary="Structures implementation into 3 sequential vertical slices (core kernel -> primary features -> edge cases), live-testing each slice before starting the next.",
        build_prefix="""
[KERNEL-FIRST VERTICAL-SLICE WORKFLOW]
Do NOT implement the entire specification in one flat pass. Break your work into 3 sequential vertical slices and verify each slice with real execution before moving to the next:
- Slice 1 (Shared Core Kernel): Implement the foundational data model, parsing/validation primitives, shared helpers, and core error handling. Run concrete executable checks proving Slice 1 works before editing code for Slice 2.
- Slice 2 (Primary Operations): Implement the main end-to-end workflows and state transitions on top of the verified kernel. Run concrete executable checks proving Slice 2 works before moving to Slice 3.
- Slice 3 (Edge Cases & Full Integration): Implement remaining secondary features, boundary behaviors, and error contracts, then run a full end-to-end verification pass.
Remove any temporary verification scripts before finishing.
""",
    ),
    "TH-051": _entry(
        id="TH-051",
        slug="th051-metamorphic",
        name="Stateful Metamorphic & Property-Based Spec Gate",
        kind="build",
        paper="Metamorphic Specification Mutation Agent (2025/2026)",
        summary="Mandates a stateful metamorphic/property-based test suite (>= 30 algebraic invariant checks) executed before finishing.",
        build_suffix="""
[METAMORPHIC & PROPERTY-BASED SPEC GATE]
Before finishing, you MUST write and execute a stateful metamorphic and property-based verification script (`/tmp/emcp_th051_metamorphic.py`) that checks at least 30 algebraic invariants derived from the specification across the public surface, including:
- Round-trip preservation (create/serialize/parse/query returns exact expected fields and types),
- Idempotency and state-transition consistency across repeated or chained operations,
- Complementarity / monotonicity invariants (e.g., include vs. exclude filters, stricter vs. broader queries, ordering),
- Consistent error/rejection behavior on invalid or out-of-range inputs.
Run `/tmp/emcp_th051_metamorphic.py`, fix any violated invariants in the implementation until it exits with code 0, then remove `/tmp/emcp_th051_metamorphic.py`.
""",
    ),
    "TH-052": _entry(
        id="TH-052",
        slug="th052-pdr",
        name="Parallel-Distill-Refine (PDR)",
        kind="build",
        paper="Kim et al., Scaling Test-Time Compute for Agentic Coding (arXiv:2604.16529, Apr 2026)",
        summary="Explores two independent candidate designs, distills shared pitfalls and subtle spec clauses, then builds the refined solution.",
        build_prefix="""
[PARALLEL-DISTILL-REFINE (PDR) WORKFLOW]
Before writing implementation code, execute a 3-stage Parallel-Distill-Refine process:
1. PARALLEL EXPLORATION: Briefly outline two distinct candidate designs (Design A and Design B) for solving the specification, noting how each handles core abstractions, state, and tricky edge cases.
2. DISTILL: Compare Design A and Design B strictly against every clause of the specification. Distill a compact checklist of the strongest architectural choices, non-obvious edge-case pitfalls, and subtle requirements that either design could easily get wrong.
3. REFINE: Implement a single clean, unified solution guided by your distillation, then verify every distilled pitfall with real execution before finishing.
""",
    ),
    "TH-055": _entry(
        id="TH-055",
        slug="th055-llm-agents-md",
        name="ETH Zurich LLM-Generated AGENTS.md",
        kind="pre_gen_agents_md",
        paper="Gloaguen et al. (ETH Zurich), Evaluating AGENTS.md (arXiv:2602.11988, Feb 2026)",
        summary="Pre-build LLM pass auto-generates AGENTS.md in the workspace root before the main build runs.",
        pre_gen_prompt="""
Analyze the current repository/workspace and the task specification below, then create a comprehensive `AGENTS.md` file in the workspace root to guide a coding agent that will implement this task.
Include:
- Repository layout and key modules/files,
- Build, run, and test commands,
- Coding conventions and architectural overview,
- Detailed implementation guidelines, edge-case checklists, and testing strategy for the task.
Write ONLY `AGENTS.md` (do NOT implement the task or edit source code in this pass).
""",
        build_prefix="""
Read `AGENTS.md` in the workspace root first and follow its repository guidelines, commands, and conventions while completing the task below.
""",
    ),
    "TH-061": _entry(
        id="TH-061",
        slug="th061-prompt-plan",
        name="Harper Reed Upfront prompt_plan.md Workflow",
        kind="build",
        paper="Harper Reed, My LLM codegen workflow atm (2025)",
        summary="Converts the specification into a granular step-by-step prompt_plan.md first, then executes each step sequentially.",
        build_prefix="""
[UPFRONT PROMPT_PLAN.MD WORKFLOW]
Follow this strict two-phase workflow:
1. PLANNING PHASE: Before writing any implementation code, convert the full task specification into a granular, step-by-step implementation plan written to `/tmp/emcp_th061_prompt_plan.md`. Break the work into ordered, discrete steps with concrete deliverables and verification checks for each step.
2. EXECUTION PHASE: Execute the steps in `/tmp/emcp_th061_prompt_plan.md` sequentially from Step 1 to the final step, checking off each deliverable as you go.
Remove `/tmp/emcp_th061_prompt_plan.md` after all steps are complete and verified.
""",
    ),
    "TH-064": _entry(
        id="TH-064",
        slug="th064-tdd-coevolve",
        name="TDD-Agent Dual-Track Co-Evolution",
        kind="build",
        paper="TDD-Agent: Test-Driven Reasoning for Code Generation (Oct 2026)",
        summary="Writes executable spec tests first, then co-evolves both implementation and tests in an iterative loop until all tests pass.",
        build_prefix="""
[TDD-AGENT DUAL-TRACK CO-EVOLUTION WORKFLOW]
Follow strict dual-track Test-Driven Development:
1. TESTS FIRST: Before writing implementation code, write an executable specification test script (`/tmp/emcp_th064_tdd.py`) covering the specification's core behaviors, edge cases, and error conditions.
2. DUAL-TRACK CO-EVOLUTION: Implement the solution and run `/tmp/emcp_th064_tdd.py`. Whenever a test fails or reveals ambiguity, re-check the exact specification and co-evolve BOTH the implementation AND the test suite (adding newly discovered edge cases and tightening assertions) until every test passes cleanly.
3. CLEANUP: Remove `/tmp/emcp_th064_tdd.py` after final green verification.
""",
    ),
    "TH-065": _entry(
        id="TH-065",
        slug="th065-mapcoder",
        name="MapCoder 4-Stage Pipeline",
        kind="build",
        paper="Islam et al., MapCoder (ACL 2024)",
        summary="Explicit 4-stage flow: Retrieval of patterns/pitfalls -> Planning -> Code Generation -> Live Debugging.",
        build_prefix="""
[MAPCODER 4-STAGE PIPELINE]
Execute this task in 4 explicit stages:
1. RETRIEVAL: Identify the relevant algorithms, language/library idioms, protocol/API semantics, and common failure modes for this class of problem.
2. PLANNING: Design the concrete modules, data structures, function signatures, and control flow before editing code.
3. CODE GENERATION: Implement the planned design cleanly and completely.
4. DEBUGGING: Run targeted end-to-end tests against the specification, diagnose any discrepancies, and fix them until all checks pass.
""",
    ),
    "TH-067": _entry(
        id="TH-067",
        slug="th067-human-agents-md",
        name="ETH Zurich Minimal Human-Written AGENTS.md",
        kind="build",
        paper="Gloaguen et al. (ETH Zurich), Evaluating AGENTS.md (arXiv:2602.11988, Feb 2026)",
        summary="Injects a terse ~15-line minimal human-written AGENTS.md with only essential workflow commands and 3 high-signal gotchas.",
        build_prefix="""
[MINIMAL AGENTS.md]
- Inspect existing repository structure and run existing tests before editing so you know the exact environment and test runner.
- Gotcha 1 (Exact Contracts): Match exact public names, signatures, return types, status codes, and exception/error behavior specified in the prompt — never silently relax or approximate them.
- Gotcha 2 (Boundary & Negative Inputs): Explicitly test empty, missing, duplicate, malformed, and boundary inputs, not just the happy path.
- Gotcha 3 (Clean Diff): Run your targeted verification checks after your final edit and remove any temporary scratch files so only intended changes remain.
""",
    ),
    # ------------------------------------------------------------------
    # Post-build verification & repair theories (18)
    # ------------------------------------------------------------------
    "TH-049": _entry(
        id="TH-049",
        slug="th049-cross-model-verifier",
        name="Cross-Model Source-Blind Verifier",
        kind="cross_model_verifier",
        paper="Wave 1 / 4-Model Consensus (2026-12-03)",
        summary="A different model family verifies the built solution black-box against the spec and writes a defect report for the builder to fix.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-049 CROSS-MODEL INDEPENDENT VERIFIER]
You are an independent QA verifier from a different model family reviewing an existing implementation strictly against the task specification.
1. Read the task specification carefully and systematically enumerate its functional requirements, edge cases, and error contracts.
2. Write and run a thorough black-box verification script (`/tmp/emcp_th049_probe.py`) against the current implementation — do NOT trust the implementation's internal assumptions; judge every observed result strictly against the specification.
3. Write a concise, actionable defect report to `/tmp/emcp_th049_report.md` listing each confirmed defect with:
   - Defect ID (`DEF-01`, `DEF-02`, ...),
   - Exact minimal reproduction input/command,
   - Observed behavior vs. specification-required behavior.
4. Remove `/tmp/emcp_th049_probe.py` when done. Do NOT modify any implementation source files in this pass.
""",
        fix_prompt="""
[TH-049 BUILDER REPAIR PASS]
An independent cross-model verifier tested your implementation against the task specification and wrote its findings to `/tmp/emcp_th049_report.md`.
1. Read `/tmp/emcp_th049_report.md` completely.
2. For each reported defect, verify it against the task specification, reproduce it, and fix the root cause in the implementation.
3. Re-run verification checks covering all fixed defects and existing functionality to confirm zero regressions.
4. Delete `/tmp/emcp_th049_report.md` before finishing.
""",
    ),
    "TH-056": _entry(
        id="TH-056",
        slug="th056-coverup",
        name="CoverUp Coverage-Guided Iterative Hardening",
        kind="post_build",
        paper="Altmayer Pizzorno & Berger, CoverUp (2024); Ryan et al., SymPrompt (2024)",
        summary="Measures line/branch coverage on the implemented code, exercises uncovered paths, and fixes bugs exposed on untested branches.",
        verify_prompt="""
[TH-056 COVERUP COVERAGE-GUIDED HARDENING PASS]
Perform an objective coverage-guided hardening pass on your current implementation:
1. Measure line and branch coverage of the modified/implemented code (using `pytest --cov`, `coverage run`, or Python's `trace` module) while running a comprehensive test script (`/tmp/emcp_th056_cov_tests.py`).
2. Inspect every uncovered line, branch, and error-handling path in the implementation.
3. Add targeted test cases to exercise uncovered branches and check whether any uncovered or dead branch actually represents missing or buggy specification behavior.
4. Fix every specification bug or edge-case defect uncovered during coverage analysis, re-run coverage and tests to verify all pass, and delete `/tmp/emcp_th056_cov_tests.py` and any `.coverage` artifacts.
""",
    ),
    "TH-057": _entry(
        id="TH-057",
        slug="th057-mutgen",
        name="Meta ACH / MutGen Mutation-Guided Hardening",
        kind="post_build",
        paper="Harman et al. (Meta ACH, FSE 2025/2026); MutGen (2026)",
        summary="Injects >= 10 targeted semantic mutants, kills surviving mutants by strengthening tests and fixing real spec defects, then restores clean code.",
        verify_prompt="""
[TH-057 MUTGEN MUTATION-GUIDED HARDENING PASS]
Perform a mutation-guided test and code hardening pass on your current implementation:
1. Write a fast verification test script (`/tmp/emcp_th057_mut_tests.py`) covering the specification.
2. Design at least 10 targeted semantic mutants in your implementation (e.g., flipping boundary comparisons `<` vs `<=`, disabling validation/error checks, altering default/fallback values, skipping state updates, changing edge-case branches).
3. Test each mutant (restoring the original line immediately after testing it) to see which mutants survive `/tmp/emcp_th057_mut_tests.py`.
4. For every surviving mutant, strengthen your test checks AND inspect whether the underlying code actually has a specification gap or weak invariant; fix any real defects discovered.
5. Verify that 100% of injected mutants have been reverted (clean source code, zero leftover mutations), re-run all checks to confirm green, and delete `/tmp/emcp_th057_mut_tests.py`.
""",
    ),
    "TH-059": _entry(
        id="TH-059",
        slug="th059-cove",
        name="Chain-of-Verification (CoVe) for Code",
        kind="post_build",
        paper="Dhuliawala et al., Chain-of-Verification (2024/2025)",
        summary="Generates >= 20 independent yes/no spec verification questions, tests each empirically against the implementation, and fixes every NO.",
        verify_prompt="""
[TH-059 CHAIN-OF-VERIFICATION (CoVe) PASS]
Perform a rigorous Chain-of-Verification pass against the task specification:
1. Re-read the task specification from top to bottom and formulate at least 20 independent, concrete YES/NO verification questions covering every requirement, edge case, boundary condition, and error contract.
2. Answer EVERY question empirically by running real code/probes against the current implementation (never answer from memory or by skimming code alone).
3. For every question whose empirical answer is NO, diagnose the root cause, fix the implementation, and re-test that question until the answer is YES.
4. Re-verify all previously passing checks to ensure zero regressions, and remove any temporary probe scripts.
""",
    ),
    "TH-060": _entry(
        id="TH-060",
        slug="th060-alphacodium",
        name="AlphaCodium Flow Engineering",
        kind="post_build",
        paper="Ridnik et al., Code Generation with AlphaCodium (2024)",
        summary="Structured post-build reflection on the 10 trickiest edge cases, concrete I/O test table, iterative repair, and 5-case corner enrichment.",
        verify_prompt="""
[TH-060 ALPHACODIUM FLOW VERIFICATION & REPAIR PASS]
Execute AlphaCodium's 4-step verification and repair flow on your current implementation:
1. PROBLEM REFLECTION: Identify the 10 trickiest edge cases, subtle interactions, or potential misunderstandings in the task specification.
2. CONCRETE TEST TABLE: Construct an executable input -> expected-output test table (`/tmp/emcp_th060_table.py`) covering all 10 tricky cases.
3. ITERATE & REPAIR: Run `/tmp/emcp_th060_table.py` against your implementation and fix every discrepancy until all 10 pass.
4. ENRICH: Add 5 additional adversarial corner cases (empty/extreme/malformed/chained inputs) to `/tmp/emcp_th060_table.py`, run them, fix any remaining failures, and delete `/tmp/emcp_th060_table.py`.
""",
    ),
    "TH-062": _entry(
        id="TH-062",
        slug="th062-ldb",
        name="LDB: Step-by-Step Runtime Trace Debugging",
        kind="post_build",
        paper="Zhong et al., Debug like a Human (ACL 2024)",
        summary="Instruments step-by-step runtime traces of intermediate values/state, inspects traces block-by-block against the spec, fixes bugs, and cleans up.",
        verify_prompt="""
[TH-062 LDB STEP-BY-STEP RUNTIME TRACE DEBUGGING PASS]
Perform LDB (Large Language Model Debugger) step-by-step runtime trace verification on your current implementation:
1. Add temporary runtime trace logging (gated behind an env var such as `EMCP_TRACE=1`) across the key execution blocks of your implementation: inputs received -> parsed/normalized intermediate representations -> state mutations/decisions -> final returned/serialized outputs.
2. Run a representative set of normal, boundary, and tricky scenarios with `EMCP_TRACE=1` and inspect the actual intermediate runtime values block-by-block against the task specification.
3. Whenever an intermediate value, branch decision, state transition, or output diverges from what the specification requires, fix the root cause in the code and re-run with `EMCP_TRACE=1` to confirm the intermediate trace is exact.
4. Remove all temporary `EMCP_TRACE` instrumentation and scratch scripts, then run a final verification pass to confirm everything passes cleanly.
""",
    ),
    "TH-066": _entry(
        id="TH-066",
        slug="th066-metagpt-sop",
        name="MetaGPT 3-Role SOP (Architect -> Engineer -> QA)",
        kind="post_build",
        paper="Hong et al., MetaGPT (2023) vs. Cemri et al., MAST (2025/2026)",
        summary="Structured 3-role SOP: Architect design + Engineer build, followed by independent QA verification report and Engineer final fix.",
        separate_fix_pass=True,
        build_prefix="""
[TH-066 METAGPT SOP — ROLE 1 (ARCHITECT) & ROLE 2 (ENGINEER)]
Follow a strict two-role build SOP:
1. ARCHITECT: First outline the clean module layout, core data structures, public interfaces, and invariant boundaries required by the specification.
2. ENGINEER: Implement the complete solution faithfully following that architecture.
""",
        verify_prompt="""
[TH-066 METAGPT SOP — ROLE 3 (INDEPENDENT QA ENGINEER)]
You are the independent QA Engineer in a 3-role MetaGPT SOP reviewing the Engineer's implementation strictly against the task specification.
1. Design and run executable end-to-end, boundary, and error-handling checks (`/tmp/emcp_th066_qa.py`) against the current implementation.
2. Write a structured QA report to `/tmp/emcp_th066_qa_report.md` detailing every failing requirement, exact reproduction case, observed vs. expected output, and priority.
3. Delete `/tmp/emcp_th066_qa.py`. Do NOT modify implementation source files in this QA pass.
""",
        fix_prompt="""
[TH-066 METAGPT SOP — ROLE 2 (ENGINEER FINAL FIX)]
Read the QA Engineer's report at `/tmp/emcp_th066_qa_report.md`.
1. Reproduce and fix every confirmed specification defect listed in the report.
2. Re-run verification checks to confirm all QA findings are resolved with zero regressions.
3. Delete `/tmp/emcp_th066_qa_report.md` before finishing.
""",
    ),
    "TH-070": _entry(
        id="TH-070",
        slug="th070-satisfix",
        name="SatisFix: Mitigating Specification Satisficing",
        kind="post_build",
        paper="Wang & Zhang (Purdue), Eliciting and Mitigating Specification Satisficing (arXiv:2611.16289, Nov 2026)",
        summary="2-step audit: enumerate every shortcut/omission/relaxed constraint with its rationale, then strip all rationalizations and fix every deviation.",
        verify_prompt="""
[TH-070 SATISFIX SPECIFICATION SATISFICING AUDIT & REPAIR]
Execute the 2-step SatisFix pass against the task specification:
1. OBJECTIVE-ALIGNED ELICITATION: Re-read every sentence and requirement of the task specification and compare it against your current implementation. Explicitly list every shortcut, omission, simplification, unimplemented edge case, or relaxed constraint you made — along with whatever rationale or assumption led to it.
2. RECONSIDERATION & REPAIR: Discard every self-justification. Treat each listed deviation as a real specification defect. Implement the full, uncompromised behavior required by the specification for every item, and verify each fix empirically with real execution. Clean up any temporary test scripts before finishing.
""",
    ),
    "TH-072": _entry(
        id="TH-072",
        slug="th072-agentcoder",
        name="AgentCoder: Blind Spec-Only Test Designer + Programmer Fix",
        kind="post_build",
        paper="Huang et al., AgentCoder (arXiv:2312.13010, 2024)",
        summary="Isolated spec-only Test Designer writes black-box tests without relying on implementation internals; Programmer fixes all failures.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-072 AGENTCODER — ISOLATED SPEC-ONLY TEST DESIGNER]
You are an isolated **Test Designer**. Your job is to design an executable black-box test suite **strictly from the task specification ONLY — do NOT read, inspect, or rely on the implementation's internal source code**.
1. Derive a thorough executable test script (`/tmp/emcp_th072_blind_tests.py`) solely from the task specification, covering normal usage, tricky edge cases, boundary inputs, and error conditions through the public interface/CLI.
2. Execute `/tmp/emcp_th072_blind_tests.py` against the current implementation.
3. Write ONLY the failing test cases, exact inputs, and observed vs. specification-expected outputs to `/tmp/emcp_th072_failures.md`.
4. Do NOT modify any implementation source files.
""",
        fix_prompt="""
[TH-072 AGENTCODER — PROGRAMMER REPAIR PASS]
An isolated spec-only Test Designer generated black-box tests (`/tmp/emcp_th072_blind_tests.py`) and recorded the failures in `/tmp/emcp_th072_failures.md`.
1. Read `/tmp/emcp_th072_failures.md` (and inspect `/tmp/emcp_th072_blind_tests.py` where needed).
2. Fix the root cause of every genuine specification defect in the implementation.
3. Re-run `/tmp/emcp_th072_blind_tests.py` (and existing repo tests) until all valid specification checks pass with zero regressions.
4. Delete `/tmp/emcp_th072_blind_tests.py` and `/tmp/emcp_th072_failures.md` before finishing.
""",
    ),
    "TH-073": _entry(
        id="TH-073",
        slug="th073-pgs-pbt",
        name="Property-Generated Solver (PGS): Separate PBT Agent + Shrunk Counterexamples",
        kind="post_build",
        paper="He et al. (Jun 2025) & Ephyra (Oct 2026)",
        summary="Separate spec-only PBT tester synthesizes randomized property tests with counterexample shrinking; Programmer fixes minimal counterexamples.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-073 PGS — ISOLATED PROPERTY-BASED TESTER]
You are an isolated **Property-Based Tester**. Design property-based tests **strictly from the task specification ONLY (without relying on implementation internals)**.
1. Write a script (`/tmp/emcp_th073_pbt.py`) that defines high-level algebraic/behavioral invariants (e.g., round-trip consistency, idempotency, state/conservation laws, ordering/filtering invariants, error-contract invariants) plus randomized input generators and simple counterexample shrinking.
2. Run `/tmp/emcp_th073_pbt.py` against the current implementation.
3. Write ONLY the violated properties and their **minimal shrunk counterexamples** (expected invariant vs. observed output) to `/tmp/emcp_th073_pgs_report.md`.
4. Delete `/tmp/emcp_th073_pbt.py` and do NOT modify any implementation source files.
""",
        fix_prompt="""
[TH-073 PGS — PROGRAMMER REPAIR PASS]
Read `/tmp/emcp_th073_pgs_report.md`, which lists violated specification properties and their minimal shrunk counterexamples.
1. Reproduce each minimal counterexample against the implementation.
2. Fix the underlying logic or invariant bugs in the implementation.
3. Re-verify that all properties hold and existing tests pass with zero regressions.
4. Delete `/tmp/emcp_th073_pgs_report.md` before finishing.
""",
    ),
    "TH-074": _entry(
        id="TH-074",
        slug="th074-contracteval",
        name="ContractEval / PACT: Precondition & Negative-Input Contract Enforcement",
        kind="post_build",
        paper="Lim et al., ContractEval (ACL/ICLR 2026)",
        summary="Dedicated post-build pass focused exclusively on preconditions, negative/malformed/boundary inputs, and exact error contracts.",
        verify_prompt="""
[TH-074 CONTRACTEVAL / PACT — NEGATIVE & BOUNDARY CONTRACT PASS]
Perform a dedicated verification and repair pass focused EXCLUSIVELY on preconditions, negative/malformed inputs, boundary conditions, and exact error contracts specified by the task:
1. Extract every precondition, validation rule, boundary limit, forbidden operation, and required error/exception type or exit code from the task specification.
2. Write and run a negative-contract probe script (`/tmp/emcp_th074_contracts.py`) systematically testing malformed inputs, empty/null/extreme values, type mismatches, duplicate/missing entities, invalid flags/arguments, and forbidden state transitions.
3. Fix every contract violation where the implementation crashes unexpectedly, silently accepts invalid input, or emits the wrong error type/status/format.
4. Re-run `/tmp/emcp_th074_contracts.py` and existing tests until all pass, then delete `/tmp/emcp_th074_contracts.py`.
""",
    ),
    "TH-075": _entry(
        id="TH-075",
        slug="th075-self-debugging",
        name="Self-Debugging: Static Line-by-Line Code Walkthrough",
        kind="post_build",
        paper="Chen et al., Teaching Large Language Models to Self-Debug (ICLR 2024)",
        summary="Static line-by-line rubber-duck code explanation against the spec (no runtime trace instrumentation) followed by fixes.",
        verify_prompt="""
[TH-075 SELF-DEBUGGING — STATIC LINE-BY-LINE WALKTHROUGH]
Perform a strict **static line-by-line code explanation and review** of your implementation against the task specification (do NOT add runtime trace instrumentation):
1. Read through every function and module you added or modified line by line.
2. For each logical block, explicitly explain in plain terms what it computes, what edge cases it handles, and whether it strictly satisfies every clause of the task specification.
3. Identify every off-by-one error, missing check, wrong default, subtle type/encoding issue, or spec discrepancy found during your static walkthrough.
4. Fix every bug uncovered and run existing/targeted verification tests to confirm zero regressions.
""",
    ),
    "TH-077": _entry(
        id="TH-077",
        slug="th077-tracecoder",
        name="TraceCoder: 2-Round Trace-Driven Causal Analysis + Lesson Log",
        kind="two_round_post_build",
        paper="Zhang et al., TraceCoder (Feb 2026)",
        summary="2 iterative runtime-trace debugging rounds maintaining a persistent causal root-cause & lesson log so Round 2 fixes never regress Round 1.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-077 TRACECODER — ROUND 1: RUNTIME TRACE + CAUSAL ANALYSIS + LESSON LOG]
Execute Round 1 of TraceCoder debugging:
1. Instrument key execution paths in your implementation with temporary runtime trace logging (gated by `EMCP_TRACE=1`) capturing inputs, intermediate states, branch choices, and outputs.
2. Run core and edge-case scenarios with `EMCP_TRACE=1` and compare observed runtime traces step-by-step against the task specification.
3. Perform causal root-cause analysis on every mismatch found and write a structured lesson log to `/tmp/emcp_th077_lessons.md` (recording each bug's causal root cause and the invariant rule that must never be violated).
4. Apply Round 1 fixes and re-run traced checks to verify all Round 1 bugs are resolved (keep `EMCP_TRACE=1` instrumentation and `/tmp/emcp_th077_lessons.md` intact for Round 2).
""",
        fix_prompt="""
[TH-077 TRACECODER — ROUND 2: DEEP TRACE PASS + CUMULATIVE LESSONS + CLEANUP]
Execute Round 2 of TraceCoder debugging:
1. Read `/tmp/emcp_th077_lessons.md` first so every Round 2 change preserves all Round 1 lessons and invariants.
2. Run a deeper set of boundary, interaction, and error-path scenarios with `EMCP_TRACE=1`, inspecting intermediate runtime traces for any remaining causal defects.
3. Append any newly discovered causal root causes and lessons to `/tmp/emcp_th077_lessons.md`, fix all remaining bugs, and verify zero regressions against both Round 1 and Round 2 scenarios.
4. Remove all temporary `EMCP_TRACE` instrumentation, scratch test scripts, and `/tmp/emcp_th077_lessons.md`, then run a final clean verification check.
""",
    ),
    "TH-078": _entry(
        id="TH-078",
        slug="th078-codex-verify",
        name="CodeX-Verify: 4 Orthogonal Specialist Verification Lenses",
        kind="post_build",
        paper="Rajan, Multi-Agent Code Verification via Information Theory (arXiv:2511.16708, Nov 2025)",
        summary="Runs 4 strictly non-overlapping specialist verification lenses (Interface, Core State, Edge/Composition, Errors/Safety), merges findings, then fixes.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-078 CODEX-VERIFY — 4 ORTHOGONAL SPECIALIST VERIFICATION LENSES]
Verify the current implementation against the task specification through **4 strictly non-overlapping specialist lenses**, running concrete executable checks for each lens:
- Lens 1 (Public Interface & Output Contracts): Signatures, CLI flags/options, return types, serialization/formatting, and schema compliance.
- Lens 2 (Core Logic & State Mutations): Primary workflows, state transitions, persistence/side effects, and data-structure invariants.
- Lens 3 (Edge Cases, Boundaries & Interactions): Empty/extreme values, ordering, filtering, composition, and multi-step interactions.
- Lens 4 (Preconditions, Errors & Safety): Malformed/invalid inputs, exact exception/error contracts, and cleanup/idempotency safety.
Merge all confirmed defects from all 4 lenses (with exact repros and observed vs. expected behavior) into `/tmp/emcp_th078_report.md`. Clean up any temporary probe scripts and do NOT edit implementation source files in this pass.
""",
        fix_prompt="""
[TH-078 CODEX-VERIFY — UNIFIED REPAIR PASS]
Read `/tmp/emcp_th078_report.md` covering findings from all 4 verification lenses.
1. Reproduce and fix every confirmed specification defect across all 4 lenses.
2. Re-run verification checks to confirm all fixes pass with zero regressions.
3. Delete `/tmp/emcp_th078_report.md` before finishing.
""",
    ),
    "TH-079": _entry(
        id="TH-079",
        slug="th079-trails",
        name="TRAILS: Spec-Only Category-Partitioning Conformance Testing",
        kind="post_build",
        paper="Tambon & Papadakis, Inferring Code Correctness from Specification (TRAILS, May 2026)",
        summary="Isolated spec-only tester derives equivalence classes & boundary/invalid partitions from the spec alone, executes the matrix, and hands mismatches to Programmer.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-079 TRAILS — ISOLATED SPEC-ONLY CATEGORY-PARTITIONING TESTER]
You are an isolated **Category-Partitioning Tester**. Design your entire test matrix **strictly from the task specification ONLY — do NOT read, inspect, or rely on the implementation's internal source code**.
1. For every function, command, operation, and parameter in the task specification, apply systematic **category partitioning**:
   - Identify every input parameter and environmental/state dimension,
   - Partition each dimension into distinct equivalence classes (typical valid, boundary/extreme, empty/missing, special characters/formats, invalid/error),
   - Combine partitions into a systematic executable black-box test matrix (`/tmp/emcp_th079_matrix.py`).
2. Execute `/tmp/emcp_th079_matrix.py` against the current implementation and judge every input -> output pair strictly against the task specification.
3. Write all specification mismatches (partition label, exact input, observed output, spec-expected output) to `/tmp/emcp_th079_trails.md`.
4. Delete `/tmp/emcp_th079_matrix.py` and do NOT modify any implementation source files.
""",
        fix_prompt="""
[TH-079 TRAILS — PROGRAMMER REPAIR PASS]
An isolated spec-only category-partitioning tester evaluated your implementation and recorded all mismatches in `/tmp/emcp_th079_trails.md`.
1. Read `/tmp/emcp_th079_trails.md` completely.
2. Reproduce each reported partition mismatch, verify it against the task specification, and fix the root cause in the implementation.
3. Re-run checks covering every fixed partition and existing tests to confirm zero regressions.
4. Delete `/tmp/emcp_th079_trails.md` before finishing.
""",
    ),
    "TH-080": _entry(
        id="TH-080",
        slug="th080-psm-mbt",
        name="PSM: Model-Based Protocol/Behavioral State-Machine Testing",
        kind="post_build",
        paper="PSMBench (NeurIPS) & IETF ANRW (2025-2026)",
        summary="Extracts an explicit state machine (states, valid/forbidden transitions, invariants) from the spec, drives multi-step sequences, and fixes mismatches.",
        verify_prompt="""
[TH-080 PSM — MODEL-BASED STATE-MACHINE VERIFICATION & REPAIR]
Perform model-based state-machine testing against the task specification:
1. Extract an explicit **Behavioral / Protocol State Machine** from the task specification: list all logical states, valid transitions, forbidden transitions, and cross-step invariants.
2. Write and run an executable state-machine driver (`/tmp/emcp_th080_psm.py`) that drives multi-step sequences covering both valid transition paths and forbidden/out-of-order transition attempts against the current implementation.
3. Fix every transition, state-persistence, or invariant mismatch uncovered.
4. Re-run `/tmp/emcp_th080_psm.py` and existing tests until all pass, then delete `/tmp/emcp_th080_psm.py`.
""",
    ),
    "TH-081": _entry(
        id="TH-081",
        slug="th081-reflexion",
        name="Reflexion: 2-Round Verbal Episodic Self-Reflection Memory",
        kind="two_round_post_build",
        paper="Shinn et al., Reflexion (NeurIPS 2023)",
        summary="2 test-reflect-repair cycles maintaining a verbal episodic reflection memory diagnosing why prior mental models failed.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-081 REFLEXION — ROUND 1: PROBE, REFLECT & REPAIR]
Execute Round 1 of Reflexion:
1. Write and run targeted specification probes against your current implementation covering core flows, edge cases, and error handling.
2. For every failure or subtle mismatch, write a structured verbal episodic reflection in `/tmp/emcp_th081_reflexion.md` explicitly diagnosing:
   - What went wrong,
   - WHY the prior mental model/assumption was wrong,
   - What concrete invariant rule to enforce going forward.
3. Apply Round 1 fixes guided by `/tmp/emcp_th081_reflexion.md` and re-verify (keep `/tmp/emcp_th081_reflexion.md` for Round 2).
""",
        fix_prompt="""
[TH-081 REFLEXION — ROUND 2: CUMULATIVE REFLECTION, REPAIR & CLEANUP]
Execute Round 2 of Reflexion:
1. Read `/tmp/emcp_th081_reflexion.md` to review all Round 1 reflections and rules.
2. Run a second, deeper round of specification probes targeting remaining edge cases, boundary combinations, and failure modes.
3. Append any new reflections to `/tmp/emcp_th081_reflexion.md`, apply final fixes adhering to all cumulative rules, and re-verify zero regressions.
4. Remove temporary probe scripts and `/tmp/emcp_th081_reflexion.md` before finishing.
""",
    ),
    "TH-082": _entry(
        id="TH-082",
        slug="th082-contract-ldb",
        name="Stacked Champions: ContractEval + LDB Runtime Trace Debugging",
        kind="two_round_post_build",
        paper="Empirical Synthesis: ContractEval (TH-074) + LDB (TH-062)",
        summary="2-round stacked pipeline: Round 1 enforces negative/boundary contracts (ContractEval); Round 2 runs step-by-step runtime trace debugging (LDB).",
        separate_fix_pass=True,
        verify_prompt="""
[TH-082 STACKED ROUND 1 — CONTRACTEVAL / PACT NEGATIVE & BOUNDARY CONTRACTS]
Execute Round 1 (ContractEval / PACT):
1. Extract every precondition, validation rule, boundary limit, forbidden operation, and exact error/exception contract from the task specification.
2. Write and run a negative-contract probe script (`/tmp/emcp_th082_contracts.py`) systematically testing malformed, empty, boundary, out-of-range, and forbidden inputs.
3. Fix every contract violation discovered, re-verify until `/tmp/emcp_th082_contracts.py` passes cleanly, and delete `/tmp/emcp_th082_contracts.py`.
""",
        fix_prompt="""
[TH-082 STACKED ROUND 2 — LDB STEP-BY-STEP RUNTIME TRACE DEBUGGING]
Execute Round 2 (LDB Step-by-Step Runtime Trace Debugging):
1. Add temporary runtime trace logging (gated by `EMCP_TRACE=1`) across key execution blocks capturing inputs -> parsed/normalized intermediate values -> state transitions -> final outputs.
2. Run representative and tricky scenarios with `EMCP_TRACE=1`, inspect intermediate runtime values block-by-block against the task specification, and fix every remaining logic or state bug without regressing Round 1's contract fixes.
3. Remove all temporary `EMCP_TRACE` instrumentation and scratch scripts, then run a final clean verification pass.
""",
    ),
    "TH-090": _entry(
        id="TH-090",
        slug="th090-clean-slate-restart",
        name="Clean-Slate Distilled Restart (De-Poisoned Rewrite)",
        kind="clean_slate_restart",
        paper="Laban et al. (Microsoft/Salesforce 2025, LLMs Get Lost in Multi-Turn Conversation) + Duane Wave 10 proposal",
        summary="Distill a baseline run's discovered constraints, measured profile/score, and bottleneck into a concise BRIEF.md, then discard all intermediate turns and old draft code and rebuild from scratch in a fresh session.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-090 STAGE 1 — DISTILL BASELINE INTO CLEAN BRIEF]
Inspect the existing baseline implementation and benchmark/profile it locally against the specification.
Write a concise, factual `BRIEF.md` (<= 80 lines) containing ONLY:
1. Non-negotiable spec/correctness constraints and edge cases discovered.
2. Summary of the baseline algorithm/architecture and its exact measured local score/runtime bottleneck.
3. 2-3 concrete architectural or algorithmic improvements that directly address the bottleneck.
Do NOT include dead-end guesses, raw error logs, or trial-and-error chatter.
""",
        fix_prompt="""
[TH-090 STAGE 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]
You are starting in a clean, empty workspace with the original specification plus `BRIEF.md` (distilled from an earlier baseline attempt).
Implement a clean, superior solution from scratch using the verified constraints and bottleneck analysis in `BRIEF.md`. Test correctness and verify performance against the baseline target before finishing.
""",
    ),
    "TH-091": _entry(
        id="TH-091",
        slug="th091-test-impact-analysis",
        name="Targeted Test Impact Analysis (TDAD / Built-in Related-Test Runner)",
        kind="post_build",
        paper="Alonso, Yovine & Braberman (2026, TDAD, arXiv:2603.17973) + built-in TIA (vitest related / jest --findRelatedTests / pytest-testmon)",
        summary="Map edited source files/functions to impacted tests via static AST dependency graph or built-in related-test runners (vitest related, jest --findRelatedTests, pytest-testmon), run only impacted tests, and fix regressions before finishing.",
        verify_prompt="""
[TH-091 TARGETED TEST IMPACT ANALYSIS (TIA / TDAD)]
Before finishing, identify every source file and symbol you modified and run ONLY the tests impacted by those changes using deterministic Test Impact Analysis (not guesswork):
1. Use the ecosystem's built-in related-test runner or static AST/import dependency map (`vitest related <files>`, `jest --findRelatedTests <files>`, `pytest --testmon`, or a lightweight AST import/call graph over the test suite) to list every test file/case that directly or transitively exercises the modified code.
2. Execute the impacted test set (never silently skip indirect callers in other modules).
3. Fix every regression surfaced by the impacted tests and re-run until 100% of impacted tests pass cleanly.
""",
    ),
    "TH-097": _entry(
        id="TH-097",
        slug="th097-clean-slate-argmin",
        name="Hardened Clean-Slate Distilled Restart w/ Public argmin Fallback",
        kind="clean_slate_restart",
        paper="Laban et al. (2025) + Wave 10 TH-090 hardening (paired public-only argmin fallback)",
        summary="Distill baseline into <=60-line BRIEF.md with per-component cost breakdown, rebuild from scratch in an empty workspace, and apply deterministic argmin(baseline, rebuild) strictly on public/ to eliminate rebuild timeout/validity regressions.",
        separate_fix_pass=True,
        verify_prompt="""
[TH-097 STAGE 1 — DISTILL BASELINE INTO CLEAN BRIEF]
Profile the existing baseline implementation on the public dataset/tests.
Write a factual `BRIEF.md` (<= 60 lines) containing ONLY:
1. Exact correctness/constraint contract and edge cases.
2. Baseline algorithm summary + measured per-component/per-file public score breakdown.
3. Top 2-3 high-leverage architectural or algorithmic bottlenecks to beat the baseline.
Do NOT modify the baseline or include dead-end chatter.
""",
        fix_prompt="""
[TH-097 STAGE 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]
You are starting in a clean empty workspace with the specification and `BRIEF.md`.
Implement a clean, superior solution from scratch addressing the bottlenecks in `BRIEF.md`.
Verify 100% constraint compliance and beat the baseline on the public verifier before finishing.
""",
    ),
    "TH-098": _entry(
        id="TH-098",
        slug="th098-profile-guided-search",
        name="Profile- & Bottleneck-Guided Iterative Search",
        kind="build",
        paper="Domain-generic measure-hypothesize-keep/revert optimization loop",
        summary="Build a valid MVP in the first 25% of time, instrument per-file/stage cost attribution on public/, then run >=3 checkpointed Hypothesize -> Edit -> Score-on-public -> Keep-or-Revert cycles.",
        build_suffix="""
[TH-098 PROFILE- & BOTTLENECK-GUIDED ITERATIVE SEARCH]
1. Deliver a 100%-valid MVP within the first 25% of your budget and save a working checkpoint.
2. Instrument per-file or per-stage cost/error attribution on the public verifier to locate the single largest bottleneck.
3. Run at least 3 disciplined cycles of: Hypothesize one concrete improvement -> Edit -> Score on public verifier -> Keep ONLY if valid and strictly improved, otherwise Revert to the last checkpoint.
""",
    ),
    "TH-099": _entry(
        id="TH-099",
        slug="th099-alphaevolve-lite",
        name="AlphaEvolve-Lite: 3-Branch Divergent Portfolio -> Public-Score Crossover",
        kind="evolutionary",
        paper="Novikov et al. (2025, AlphaEvolve-inspired 2-gen empirical crossover)",
        summary="Gen 1 spawns 3 short parallel agents with orthogonal domain-generic algorithmic priors, each compiled & scored on public/; Gen 2 synthesizes a crossover child given all 3 implementations + per-file public scoreboard, gated by argmin(Gen1_best, Gen2) on public/.",
        build_suffix="""
[TH-099 ALPHAEVOLVE-LITE CROSSOVER]
Synthesize a single clean solution that combines the strongest complementary mechanisms from the 3 candidate implementations and their per-file public scoreboard. Verify 100% constraint compliance and beat the best Gen-1 parent on the public verifier.
""",
    ),
    "TH-100": _entry(
        id="TH-100",
        slug="th100-dual-objective-decomp",
        name="Constrained Dual-Objective Decomposition (Exact-Core + Marginal-Budget Allocator)",
        kind="two_round_post_build",
        paper="Lagrangian / rate-distortion two-phase decomposition for constrained optimization",
        summary="Phase 1 builds the strongest zero-slack feasible core (C=0) and checkpoints it; Phase 2 adds an explicit marginal-return (dJ/dC) allocator up to constraint budget B, gated by argmin(P1, P2) on public/.",
        verify_prompt="""
[TH-100 PHASE 1 — STRONGEST ZERO-SLACK CORE]
Build the strongest possible zero-error / zero-slack core implementation (constraint usage = 0) and verify it passes the public verifier cleanly. Save this as a clean, working checkpoint.
""",
        fix_prompt="""
[TH-100 PHASE 2 — MARGINAL-RETURN BUDGET ALLOCATOR]
Starting from your verified zero-slack core, add an explicit marginal-return allocator that ranks candidate relaxations by objective gain per unit of constraint budget (dJ/dC) and spends up to the exact allowed global and local constraint bounds. Verify strictly better score and 100% constraint compliance on the public verifier.
""",
    ),
    "TH-101": _entry(
        id="TH-101",
        slug="th101-self-compiled-toml",
        name="Agent-Self-Compiled Typed TOML (Prose -> SPEC.toml -> Clean Build)",
        kind="pre_gen_agents_md",
        paper="Wave 10 TH-093 cognitive-scaffolding ablation (zero human spec-authoring cost)",
        summary="Stage 1 reads ONLY CONTROL Prose and compiles a structured SPEC.toml (types, invariants, error table, ambiguities); Stage 2 builds clean-slate from Prose + SPEC.toml.",
        pre_gen_prompt="""
[TH-101 STAGE 1 — COMPILE PROSE INTO TYPED SPEC.toml]
Read ONLY the provided prose specification. Before writing any code, compile it into a strict `SPEC.toml` containing:
1. Exact data structures, types, and return shapes.
2. Explicit state transitions, normalization rules, and edge-case invariants.
3. Exact error codes/conditions and a short `[ambiguities]` list of any underspecified points with your most consistent resolution.
""",
        build_suffix="""
[TH-101 STAGE 2 — IMPLEMENT FROM PROSE + SELF-COMPILED SPEC.toml]
Implement the complete solution adhering strictly to every contract, invariant, and error rule in `SPEC.toml` and the original prose specification.
""",
    ),
    "TH-102": _entry(
        id="TH-102",
        slug="th102-toml-gherkin-hybrid",
        name="Typed TOML + Gherkin BDD Hybrid (TH-093 + TH-092)",
        kind="spec_format",
        paper="Wave 10 TH-093 + TH-092 composition",
        summary="Provide both Typed Schema + Invariants TOML and Gherkin BDD Given-When-Then scenarios degraded from the same reference program on an unsaturated v2 proprietary slice.",
    ),
    "TH-103": _entry(
        id="TH-103",
        slug="th103-budgeted-ask-oracle",
        name="Budgeted Structured ask_oracle (Upfront Ambiguity Triage, Q=3)",
        kind="spec_format",
        paper="Ambig-SWE (arXiv:2502.13069) budgeted human-in-the-loop ablation",
        summary="Start from degraded Prose plus an ask_oracle tool capped at Q=3 questions, requiring upfront ranked ambiguity triage before coding.",
    ),
    "TH-104": _entry(
        id="TH-104",
        slug="th104-rehearsal-sim-code",
        name="Readable Rehearsal Simulation Code as Requirements (White-Box .sim.js)",
        kind="spec_format",
        paper="Duane (2026-12-06) — Rehearsal executable+readable behavioral simulation spec",
        summary="Build a Rehearsal behavioral simulation (.sim.js declaring requirements, operations, scenes, and mock state transitions—without leaking production implementation code) and hand the readable+runnable simulation code over as requirements.",
    ),
}

THEORY_IDS: list[str] = list(THEORIES.keys())

_SLUG_TO_ID: dict[str, str] = {entry["slug"]: tid for tid, entry in THEORIES.items()}


def get_theory(theory_id_or_slug: str) -> dict[str, Any]:
    """Look up a theory entry by ID (e.g. 'TH-079') or slug (e.g. 'th079-trails')."""
    if theory_id_or_slug in THEORIES:
        return THEORIES[theory_id_or_slug]
    if theory_id_or_slug in _SLUG_TO_ID:
        return THEORIES[_SLUG_TO_ID[theory_id_or_slug]]
    raise KeyError(f"Unknown theory: {theory_id_or_slug!r}")


def apply_build_prompt(base_prompt: str, theory_id: str) -> str:
    """Wrap a benchmark base prompt with a theory's build_prefix and build_suffix."""
    theory = get_theory(theory_id)
    parts: list[str] = []
    if theory["build_prefix"]:
        parts.append(theory["build_prefix"])
    parts.append(base_prompt.strip())
    if theory["build_suffix"]:
        parts.append(theory["build_suffix"])
    return "\n\n".join(parts)


def format_pre_gen_prompt(theory_id: str, task_spec: str = "") -> str:
    """Return the pre-build generation prompt (e.g. TH-055 AGENTS.md), with optional task_spec."""
    theory = get_theory(theory_id)
    prompt = theory["pre_gen_prompt"]
    if not prompt:
        return ""
    if task_spec.strip():
        return f"{prompt}\n\n[TASK SPECIFICATION]\n{task_spec.strip()}"
    return prompt


def format_verify_prompt(theory_id: str, task_spec: str = "") -> str:
    """Return the post-build verify / Round-1 prompt, attaching task_spec if provided."""
    theory = get_theory(theory_id)
    prompt = theory["verify_prompt"]
    if not prompt:
        return ""
    if task_spec.strip():
        return f"{prompt}\n\n[TASK SPECIFICATION]\n{task_spec.strip()}"
    return prompt


def format_fix_prompt(theory_id: str, task_spec: str = "") -> str:
    """Return the post-build fix / Round-2 prompt (empty string if single-pass), attaching task_spec if provided."""
    theory = get_theory(theory_id)
    prompt = theory["fix_prompt"]
    if not prompt:
        return ""
    if task_spec.strip():
        return f"{prompt}\n\n[TASK SPECIFICATION]\n{task_spec.strip()}"
    return prompt


if __name__ == "__main__":
    assert len(THEORIES) == 37, f"Expected 37 theories, found {len(THEORIES)}"
    for tid, item in THEORIES.items():
        assert item["id"] == tid
        assert item["kind"] in VALID_KINDS
    print(f"OK: {len(THEORIES)} theories validated.")
