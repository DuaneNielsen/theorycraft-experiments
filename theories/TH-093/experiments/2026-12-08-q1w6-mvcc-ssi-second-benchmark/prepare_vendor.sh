#!/usr/bin/env bash
# One-time (idempotent) offline-crates prep for the Q1W6 sandboxed builds: the bwrap sandbox has no network and no
# ~/.cargo, so serde and serde_json are vendored into a directory that is bound read-only into the sandbox and the
# workspace's .cargo/config.toml points cargo at it. Output (outside the repo, never committed):
#   ${Q1W6_VENDOR_ROOT:-$HOME/.cache/q1w6-vendor}/{vendor/, Cargo.lock}
set -euo pipefail
ROOT="${Q1W6_VENDOR_ROOT:-$HOME/.cache/q1w6-vendor}"
if [[ -f "$ROOT/vendor/serde_json/Cargo.toml" && -f "$ROOT/Cargo.lock" ]]; then echo "vendor ready: $ROOT"; exit 0; fi
mkdir -p "$ROOT/probe/src"
cat > "$ROOT/probe/Cargo.toml" <<'EOF'
[package]
name = "mvcc-ssi"
version = "0.1.0"
edition = "2021"

[dependencies]
serde = { version = "1", features = ["derive"] }
serde_json = "1"
EOF
echo 'fn main() {}' > "$ROOT/probe/src/main.rs"
(cd "$ROOT/probe" && cargo vendor --offline "$ROOT/vendor" >/dev/null && cp Cargo.lock "$ROOT/Cargo.lock")
echo "vendored into $ROOT"
