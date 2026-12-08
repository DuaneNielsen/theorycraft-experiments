#!/usr/bin/env bash
# Q1W6 launch (mvcc-ssi). NOT run by the prep agent except the screener. Everything goes through researchq (research.slice,
# 2 slots) or testq; raw results and workspaces stay in $Q1W6_OUT (archived to archive-disk with lib/archive_run.py --record).
#   bash launch_q1w6.sh screener 1|2     # 2 Sonnet CONTROL builds on degraded prose round N, wave q1w6-screener (pilots, not N)
#   bash launch_q1w6.sh smoke            # sample id 1 of each arm x each model; counts toward N if the smoke gate passes
#   bash launch_q1w6.sh batch FROM TO    # samples FROM..TO (explicit ids) of each arm x each model; BATCH uses 2 4 after a clean smoke, 1 4 after a failed one
# --samples is an explicit list of ids, never a count. The control round is read from manifest.json (frozen.control_round),
# set by make_manifest.py after the screener; scored stages refuse to start without it.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${Q1W6_OUT:-/tmp/emcp-q1w6}"
RQ="${RESEARCHQ:-researchq}"
MANIFEST="${Q1W6_MANIFEST:-$HERE/manifest.json}"
RUN="$HERE/run_mvcc.py"
mkdir -p "$OUT"
stage="${1:-}"

round_from_manifest() {
  python3 - "$MANIFEST" <<'PY'
import json, sys
r = (json.load(open(sys.argv[1])).get("frozen") or {}).get("control_round")
print(r or "")
PY
}

case "$stage" in
  screener)
    rnd="${2:?usage: launch_q1w6.sh screener 1|2}"
    "$RQ" --detach python3 "$RUN" --runner claude --model claude-sonnet-5-5 --arms control_prose --control-round "$rnd" \
      --samples 1,2 --stage screener --tag "screener-r$rnd" --wave q1w6-screener --workers 2 --timeout 900 \
      --work-dir "$OUT/work" --out "$OUT/screener_r$rnd.json"
    ;;
  smoke|batch)
    rnd="$(round_from_manifest)"
    [[ -n "$rnd" ]] || { echo "refusing: manifest.json has no frozen.control_round (the screener has not returned GO)" >&2; exit 2; }
    if [[ "$stage" == smoke ]]; then samples=1; else samples="${2:?usage: launch_q1w6.sh batch FROM TO}-${3:?usage: launch_q1w6.sh batch FROM TO}"; fi
    arms="control_prose,th093_complete,completeness_pass_v2"
    "$RQ" --detach python3 "$RUN" --runner claude --model claude-sonnet-5-5 --arms "$arms" --control-round "$rnd" \
      --stage "${stage/batch/scored}" --samples "$samples" --wave q1w6 --workers 1 --timeout 900 --work-dir "$OUT/work-claude" --out "$OUT/results_claude.json"
    "$RQ" --detach python3 "$RUN" --runner agy --model gemini-4-neon-medium --arms "$arms" --control-round "$rnd" \
      --stage "${stage/batch/scored}" --samples "$samples" --wave q1w6 --workers 1 --timeout 900 --work-dir "$OUT/work-agy" --out "$OUT/results_agy.json"
    echo "queued; inspect with: testq status / testq wait <id>"
    ;;
  *)
    echo "usage: $0 screener 1|2 | smoke | batch FROM TO" >&2
    exit 64
    ;;
esac
