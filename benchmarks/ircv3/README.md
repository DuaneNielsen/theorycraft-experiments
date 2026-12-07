# Track 6: IRCv3 Chat Room Server Benchmark

Black-box conformance benchmark for a standalone Rust IRC / IRCv3 Chat Room Server (`/workspace/dist/irc-server`), scored against a pinned subset of [`ProgVal/irctest`](https://github.com/ProgVal/irctest) (`7d5d761b7b67f9031daf7784e743d630def22a96`) and verified against the [`ergochat/ergo`](https://github.com/ergochat/ergo) (`v2.19.1`) reference oracle.

## Pinned Suite Summary

- **Pinned `irctest` commit:** `7d5d761b7b67f9031daf7784e743d630def22a96`
- **Pinned test count:** `206` tests across `36` modules (4 categories: `registration_and_core`, `channels_and_messaging`, `channel_modes`, `ircv3_capabilities`)
- **Declared IRCv3 capabilities:** `away-notify`, `echo-message`, `message-tags`, `multi-prefix`, `server-time`, `setname`
- **Declared optional behaviors:** `BAN_EXCEPTION_MODE`, `CAP_REQ_MINUS`, `INVITE_OVERRIDES_LIMIT`, `MULTI_JOIN`, `MULTI_KICK`, `MULTI_PRIVMSG`
- **Declared ISUPPORT tokens:** `CASEMAPPING=ascii`, `MONITOR`, `PREFIX`, `TARGMAX`, `UTF8ONLY`
- **Oracle verification (`ergo v2.19.1`):** `206 / 206` (100.00%, `0` failed, `0` skipped, `0` harness errors, ~15s wall time) — see [`results/oracle-ergo.md`](results/oracle-ergo.md).

## Files

| File | Purpose |
| --- | --- |
| `spec.md` | Self-contained behavioral specification for `/workspace/dist/irc-server` |
| `pinned_suite.py` | Pytest plugin pinning the exact 36 modules and 206 tests (`PINNED_TOTAL = 206`) |
| `sut_controller.py` | Custom `DirectoryBasedController` spawning an isolated server on an ephemeral port per test (`SutServerController` + `ErgoOracleController`) |
| `score.py` | Conformance scorer producing JSON + GFM Markdown reports |
| `test_ircv3_bench.py` | SmolVM + Crucible + Codex benchmark harness (`IRC_CELL`, `IRC_OUT`) |
| `conftest.py` | Pytest hook forwarding `EXECUTOR=codex` to `CRUCIBLE_EXECUTOR` |
| `results/oracle-ergo.{json,md}` | Saved reference oracle verification report (`ergo v2.19.1`) |

## Local Setup (if `.venv/` or `vendor/irctest` is absent)

```bash
cd projects/efficient-mcp/benchmarks/ircv3
git clone https://github.com/ProgVal/irctest.git vendor/irctest
git -C vendor/irctest checkout 7d5d761b7b67f9031daf7784e743d630def22a96
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r vendor/irctest/requirements.txt pytest-xdist
.venv/bin/python -c "import site, pathlib; (pathlib.Path(site.getsitepackages()[0]) / 'irctest_vendor.pth').write_text(str(pathlib.Path('vendor/irctest').resolve()) + '\n')"
```

## Scoring Commands (Always via `testq`)

Score a built SUT binary:

```bash
cd projects/efficient-mcp/benchmarks/ircv3
testq python3 score.py \
  --bin /tmp/ircv3-bench/ircv3-baseline/dist/irc-server \
  --json-out /tmp/ircv3-bench/ircv3-baseline/score.json \
  --md-out /tmp/ircv3-bench/ircv3-baseline/score.md
```

Re-verify against the Ergo reference oracle:

```bash
cd projects/efficient-mcp/benchmarks/ircv3
testq python3 score.py \
  --oracle \
  --json-out results/oracle-ergo.json \
  --md-out results/oracle-ergo.md
```

## Running the SmolVM Benchmark Cell

```bash
CRUCIBLE_MODEL=gpt-6-luna EXECUTOR=codex IRC_CELL=ircv3-baseline \
  IRC_OUT=/tmp/ircv3-bench/ircv3-baseline \
  testq <crucible-venv>/bin/pytest projects/efficient-mcp/benchmarks/ircv3/test_ircv3_bench.py \
  --no-crucible-checkpoints -s
```
