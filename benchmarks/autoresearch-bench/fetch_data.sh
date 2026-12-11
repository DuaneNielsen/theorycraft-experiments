#!/usr/bin/env bash
# Fetch and decrypt the AutoResearchBench dataset into data/, then rebuild the 40-task slice tasks.jsonl by task id
# and fill the slice's question text back into the derived data files.
#
# Upstream ships the set obfuscated (public-canary XOR scheme) so that it does not end up in training data.
# This repository therefore does NOT include the decrypted file, the task slice built from it, the slice's question
# text in the derived data files (pools, tool-canary sets, QR1 seed queries), nor upstream's code.
# Both come from upstream
# (Apache-2.0):
#   dataset: https://huggingface.co/datasets/Lk123/AutoResearchBench
#   code:    https://github.com/CherYou/AutoResearchBench (decrypt_benchmark.py)
# Please keep the decrypted file out of anything you publish.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA="$HERE/data"
UPSTREAM_REPO="https://github.com/CherYou/AutoResearchBench.git"
UPSTREAM_COMMIT="${UPSTREAM_COMMIT:-da243cbbfec046262eccab72057c3a3494578e3a}"
HF_REV="${HF_REV:-24f68476ffd17f0383db5b536e52ec040ba65777}"
EXPECTED_SHA256="56f15555d14de5b0bd20b1ffd816cb948a97d1172fb2331a9dc490dbd2a06acb"

mkdir -p "$DATA"
if [ ! -d "$DATA/upstream/.git" ]; then
  git clone -q "$UPSTREAM_REPO" "$DATA/upstream"
fi
git -C "$DATA/upstream" checkout -q "$UPSTREAM_COMMIT"
curl -fsSL -o "$DATA/AutoResearchBench.jsonl.obf.json" \
  "https://huggingface.co/datasets/Lk123/AutoResearchBench/resolve/$HF_REV/AutoResearchBench.jsonl.obf.json"
(cd "$DATA/upstream" && python3 decrypt_benchmark.py --input-file "$DATA/AutoResearchBench.jsonl.obf.json" \
  --output-file "$DATA/AutoResearchBench.jsonl" --force)
got="$(sha256sum "$DATA/AutoResearchBench.jsonl" | cut -d' ' -f1)"
if [ "$got" != "$EXPECTED_SHA256" ]; then
  echo "warning: decrypted sha256 $got differs from the one the recorded runs used ($EXPECTED_SHA256)" >&2
fi
echo "decrypted: $DATA/AutoResearchBench.jsonl"
python3 "$HERE/rebuild_slice.py"   # tasks.jsonl from slice_ids.json; exits non-zero if its sha256 differs
python3 "$HERE/rebuild_derived.py" # question text back into data/bakeoff/pools.json, data/tool_canary_sets.json, data/mechbench_seeds.json; exits non-zero if a sha256 differs
