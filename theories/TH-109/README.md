# TH-109: Adversarial Prosecutor / Defense + Semi-Formal Path Certificates

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Adversarial Review & Semi-Formal Code Reasoning / SecPRBench (2026) 
- **Benchmarks it ran on:** `ircv3`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Decouple review into a Prosecutor agent (proposes a step-by-step semi-formal execution trace proving a spec violation) and a Defense agent (attempts to refute reachability or prove spec compliance). Only defects surviving adversarial refutation are patched.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
