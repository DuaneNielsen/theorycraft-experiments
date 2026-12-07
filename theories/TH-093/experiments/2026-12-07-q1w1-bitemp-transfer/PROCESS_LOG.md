# Q1W1 process log

Process slips and workarounds during wave Q1W1 (bitemp-policy 2x2), recorded so later waves avoid them. No result is affected unless stated.

- **2026-12-07, Frontier compute submit (FBUG #11196).** Compute tasks dropped declared extra outputs. Worked around on Q1W1-SMOKE and Q1W1-WAVE by removing the declared output and binding the closing-report artifacts by hand. Fixed in Frontier 0.1.147; new Q1 tasks use freeform, not compute.
- **2026-12-07, `--samples 4` read as a count.** The runner reads `--samples 4` as samples 1..4, not sample 4. The wave meant to top up degraded CONTROL with s4 ran s1-s4 fresh: 3 extra builds, about $1.30. The extra runs are valid data; analysis used the 4 wave runs as the primary sample and the 3 smokes as a robustness check. Use an explicit range (`--samples 4-4`) for a single sample.
- **2026-12-07, wave commands left unawaited.** The three wave commands were chained in an async loop that was not awaited, so only the first ran. The other two were re-run in one awaited script. No data lost.
- **2026-12-07, duplicate analysis launch.** The coordinator's first launch of the Q1W1-ANALYZE worker returned no agent id and looked failed, so a second worker was launched. Both ran the analysis in parallel. Their numbers agree on every contrast; both commits were kept (b23dd9b: question doc, theory cards, q1w1_2x2_analysis.*; da79d89: analyze_q1w1.py, analysis.json, RESULTS.md). Cost: one extra Sonnet analysis session, no extra builds. Check for a live agent before relaunching a worker.
