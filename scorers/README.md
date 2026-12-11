# Scorers

The Theorycraft ledger's scorer plugins. Each is a stand-alone Node script: `node <scorer>.mjs --describe` prints its id, direction, unit, the run kinds it applies to and its documentation; given a batch of runs as JSON on stdin it prints their scores as JSON on stdout.

- [`bpb_weighted_eval.mjs`](bpb_weighted_eval.mjs)
- [`hidden_s_test.mjs`](hidden_s_test.mjs)
- [`jeffreys_net_bits.mjs`](jeffreys_net_bits.mjs)
- [`lit_discovery_eval.mjs`](lit_discovery_eval.mjs)
- [`log_gap_score.mjs`](log_gap_score.mjs)
- [`oracle_pass_rate.mjs`](oracle_pass_rate.mjs)
- [`overall_pass_rate.mjs`](overall_pass_rate.mjs)
- [`recall_gold.mjs`](recall_gold.mjs)
- [`speedup_eval.mjs`](speedup_eval.mjs)
- [`theories_extracted.mjs`](theories_extracted.mjs)

They were developed in the Theorycraft service source and have no history in the research repository, so they arrived in one commit.
