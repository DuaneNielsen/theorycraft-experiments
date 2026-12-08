**The CP3 Stage‑1 build introduced the executable regression.** It validated every supplied `destination` as a `backup://` URI while loading the schedule, even when the invocation omitted `--backup`. The published CP1 and CP2 examples both use `ignored://sink`. CONTROL accepted that input. TH‑124 exited 1 before emitting its first JSON event. Stage‑2 RepoAudit missed the defect and returned byte-identical code. [Original examples, `SPEC.md` lines 41 and 257 in the audit transcript](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage2/stage2_xfamily_repoaudit_stream.jsonl:10) · [TH‑124 schedule loader](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/backup_scheduler.py:297) · [CONTROL destination handling](/tmp/q2w22-diag/run-001104-scb-file-backup-control/stage1/backup_scheduler.py:443)

### A. Exact losses and errors

Comparing pytest outcomes by full test ID gives **exactly 29 regression pass→fail transitions and zero fail→pass transitions**. CP1 went 21→4, CP2 went 13→1, and CP3 stayed at 12 with the same passing tests. CP4 gained three Functionality passes, explaining the overall decline of 26. [CONTROL evaluation](/tmp/q2w22-diag/run-001104-scb-file-backup-control/official_eval/eval_checkpoint_4/evaluation.json:9) · [TH‑124 evaluation](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/official_eval/eval_checkpoint_4/evaluation.json:9)

All 29 failed on the exact assertion `assert result.returncode == case["expected_status"], result.stderr`. Pytest reported `assert 1 == 0`, with `stdout=''`. Every invocation omitted `--backup`. The exact first error line was `AssertionError: Error: Job '<job>': 'destination' must start with 'backup://'`, with `<job>` given below. Even the compact-JSONL test stopped at this assertion. [First traceback](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/official_eval/eval_checkpoint_4/evaluation/stdout.txt:122) · [Compact-JSONL traceback](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/official_eval/eval_checkpoint_4/evaluation/stdout.txt:1307)

| Pytest file and assertion line | Exact test name | `<job>` in error |
|---|---|---|
| `test_checkpoint_1.py:82` | `test_core_cases[daily_due_simple]` | `daily-home` |
| `test_checkpoint_1.py:104` | `test_extended_core_cases[daily_not_due]` | `daily-morning` |
| `test_checkpoint_1.py:104` | `test_extended_core_cases[disabled_job]` | `disabled-daily` |
| `test_checkpoint_1.py:104` | `test_extended_core_cases[multiple_jobs_sorting]` | `zebra-job` |
| `test_checkpoint_1.py:104` | `test_extended_core_cases[rel_mount]` | `daily-home` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[complex_globs]` | `complex-patterns` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[default_enabled]` | `default-enabled-job` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[default_timezone]` | `default-tz-job` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[duration_zero_exact]` | `exact-backup` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[exact_now_time]` | `instant-job` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[first_pattern_wins]` | `pattern-priority` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[mixed_enabled_disabled]` | `charlie-enabled` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[no_exclusions]` | `no-exclude-job` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[once_future]` | `future-backup` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[timestamp_floored]` | `floored-backup` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[timezone_non_utc]` | `ny-backup` |
| `test_checkpoint_1.py:126` | `test_hidden_cases[weekly_single_day]` | `weekly-backup` |
| `test_checkpoint_2.py:87` | `test_core_cases[full]` | `daily-home` |
| `test_checkpoint_2.py:109` | `test_extended_core_cases[pack]` | `complete-archive` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[full_no_exclusions]` | `full-all` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[full_rel_mount]` | `full-relative` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[full_with_exclusions]` | `full-exclude` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[no_strategy]` | `no-strategy-job` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[pack_default_max]` | `pack-default` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[pack_exact_fit]` | `exact-fit-pack` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[pack_no_files]` | `pack-empty` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[pack_single_large_file]` | `large-file-pack` |
| `test_checkpoint_2.py:131` | `test_hidden_cases[pack_tiny_max]` | `pack-tiny` |
| `test_checkpoint_2.py:156` | `test_jsonl_output_is_compact_and_newline_terminated` | `daily-home` |

### B. Where the regression entered

- **CP1 and CP2 established the legacy contract.** CP1 typed `destination` as an optional string, “Unused in Checkpoint 1.” CP2 explicitly preserved the CP1 job schema. The concrete value `ignored://sink` appeared in both prose examples, but the compiled TOMLs omitted that example. [CP1 spec line 53](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/SPEC_cp1.toml:53) · [CP2 spec line 59](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/SPEC_cp2.toml:59) · [Original prose in audit transcript](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage2/stage2_xfamily_repoaudit_stream.jsonl:10)
- **CP3 compilation left the compatibility conflict unresolved.** The prose really says “The `destination` field is now required” and shows `backup://store`. The compiler encoded `required = true, format = "backup://[relative_path]"`. It also encoded optional `--backup` and the no-existing-backups behavior when omitted. Its preservation invariant lists `schedule/when/strategy` schemas but omits `job`. No rule explains how to accept an older schedule containing an unused destination. [CP3 spec lines 14–24](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/SPEC_cp3.toml:14) · [CP3 invariants and edge cases, lines 42–50](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/SPEC_cp3.toml:42) · [Prose lines 447, 465 and 470 in transcript](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage2/stage2_xfamily_repoaudit_stream.jsonl:10)
- **CP3 build turned that gap into a rejection.** Before editing, the builder ran `grep -n "destination" test_backup_scheduler.py` and got no matches. After editing, it claimed compatibility specifically for “Checkpoint 1/2 schedules **without** `destination`.” That qualifier pinpoints the mistake. `parse_destination` accepts `None` but sends every supplied value through the prefix check. `load_schedule` calls it before `main` checks `args.backup` and before `SCHEDULE_PARSED`. CONTROL resolves a destination only when both `backup_path` and `destination` are present. [CP3 pre-edit check](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage1/cp3_build_stream.jsonl:33) · [CP3 builder’s account](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage1/cp3_build_stream.jsonl:128) · [Prefix check and parser](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/backup_scheduler.py:190) · [TH‑124 call order](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/backup_scheduler.py:782) · [CONTROL guard](/tmp/q2w22-diag/run-001104-scb-file-backup-control/stage1/backup_scheduler.py:443)
- **CP4 carried the parser forward. Stage 2 missed it.** CP4 compiled a pack-strategy extension and reported implementing pack loading and repacking. I compared both TH‑124 stage directories. All four TOMLs, both Python files, and `requirements.txt` are byte-identical. Sonnet ran 15 local unit tests and concluded, “I found no defects that pass the reachability check, so I changed no code.” The gate recorded `accepted_stage2` with `no_code_changes`. The supplied run directories contain no Git history, so checkpoint attribution comes from the build transcripts and saved code. [CP4 compiler](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage1/cp4_spec_compile_stream.jsonl:89) · [CP4 builder](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage1/cp4_build_stream.jsonl:124) · [Audit conclusion](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage2/stage2_xfamily_repoaudit_stream.jsonl:36) · [Gate decision](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/run_summary.json:48)

I reproduced the distinction with a minimal daily job, an empty mount, and no `--backup`. With `destination: ignored://sink`, CONTROL exited 0 and emitted four events. Both TH‑124 stages exited 1 with the quoted error and empty stdout. Removing just that YAML line made all three exit 0 and emit four events.

### C. Why it happened

**The evidence supports a CP3 compatibility-specification and build failure, compounded by a test gap.** The new URI format had a prose basis. The lost information was that a *present, unused* legacy value was valid. The compiler’s recorded check parsed the TOML for syntax. The builder read both prose and TOML, so the transcripts do not establish that it chose TOML over prose. Its local tests exercised bad schemes **with** `--backup`, leaving the failing legacy invocation uncovered. [CP3 compiler check](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage1/cp3_spec_compile_stream.jsonl:19) · [CP3 builder reads](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage1/cp3_build_stream.jsonl:5) · [Local destination tests](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/test_backup_scheduler.py:718)

**Freeze explains persistence only in part.** CP1 and CP2 permitted the legacy value. CP4 inherited the CP3 schema. Stage 2 had read-only TOMLs **and explicit authority to patch validated code defects**. Its local verification missed the path. **A harness bug is unsupported.** `run_q2w22_th124.py` is absent from the supplied bundle, which limits harness-source attribution, but the saved Stage‑1 executable reproduces the official error independently of the harness. [CP4 preservation rule](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/stage1/SPEC_cp4.toml:42) · [Audit instructions, steps 3–4 and freeze rule](/tmp/q2w22-diag/run-001105-scb-file-backup-th-124/logs/stage2/stage2_xfamily_repoaudit_stream.jsonl:6)

### D. Recommendation

**Revise TH‑124 and retest it on multiple checkpoint chains.** Preserve prior prose examples as executable CLI fixtures alongside the TOML. Whenever a later checkpoint narrows an accepted field, require the compiled spec to state when the new validation applies, and replay the earlier fixtures after the build and during RepoAudit. Here the decisive fixture is `destination: ignored://sink` with no `--backup`, asserting exit 0 **and the prior JSONL**. Pair it with a CP3 destination-backed invocation to verify that strict validation still applies there. The independent reproduction establishes the common first failure across the 29 losses. Full recovery requires rerunning the official suite after a fix.