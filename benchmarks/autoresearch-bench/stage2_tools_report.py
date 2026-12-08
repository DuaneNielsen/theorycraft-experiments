"""Stage 2 tool arms (SONNET+TH-111/112/114/115) vs the SONNET CONTROL of the TH-117 run: paired per-task difference
(mean over samples), bootstrap over the 10 tasks (10,000 resamples, CI90), all / deep / wide. Writes
results/th11x_stage2_run.md. Usage: python3 stage2_tools_report.py"""
from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTROL = ROOT / "results" / "th117_run.json"
RUN = ROOT / "results" / "th11x_stage2_run.json"
OUT = ROOT / "results" / "th11x_stage2_run.md"
ARMS = {"SONNET+TH-111": "snowball", "SONNET+TH-112": "co-citation", "SONNET+TH-114": "full-text RAG",
        "SONNET+TH-115": "rerank"}
BOOT_N, SEED = 10_000, 1729


def per_task(scores: dict, arm: str) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for key, v in scores.items():
        if key.rsplit("-s", 1)[0] == arm:
            for t, x in v["per_task_score"].items():
                out.setdefault(t, []).append(float(x))
    return out


def mean(xs): return sum(xs) / len(xs)


def boot(diffs: list[float], rng: random.Random) -> tuple[float, float, float]:
    ms = sorted(mean([rng.choice(diffs) for _ in diffs]) for _ in range(BOOT_N))
    return mean(diffs), ms[int(0.05 * BOOT_N)], ms[int(0.95 * BOOT_N) - 1]


def verdict(lo: float, hi: float) -> str:
    return "GAIN" if lo > 0 else "HARM" if hi < 0 else "NOISE"


def main() -> int:
    ctrl = json.loads(CONTROL.read_text())
    run = json.loads(RUN.read_text())
    base = per_task(ctrl["scores"], "SONNET")
    rows, per_arm = [], {}
    for arm, label in ARMS.items():
        got = per_task(run["scores"], arm)
        tasks = sorted(set(base) & set(got))
        sess = [s for s in run["sessions"] if s["arm"] == arm]
        per_arm[arm] = {"cost": sum(s["cost_usd"] for s in sess), "n": len(sess),
                        "noncompliant": sum(1 for s in sess if s.get("mechanism") and not s["mechanism"]["structural_ok"]),
                        "composite": [run["scores"][f"{arm}-s{i}"]["metrics"]["composite_score"] for i in (1, 2, 3)]}
        for split in ("all", "deep", "wide"):
            ts = [t for t in tasks if split == "all" or f"-{split}-" in t]
            diffs = [mean(got[t]) - mean(base[t]) for t in ts]
            m, lo, hi = boot(diffs, random.Random(SEED))
            rows.append((arm, label, split, m, lo, hi, verdict(lo, hi)))
    ctrl_comp = [ctrl["scores"][f"SONNET-s{i}"]["metrics"]["composite_score"] for i in (1, 2, 3)]
    lines = ["# Stage 2 tool arms vs Sonnet CONTROL (autoresearch-bench-s42, 10-task subset, N=3)", "",
             f"Run: th117.py --arms {','.join(ARMS)} --samples 3 --max-usd 34.4 --wave stage2 (2026-12-07; resumed once "
             f"after an interrupt with --resume). {len(run['sessions'])} sessions, measured spend "
             f"${run['spent_usd']:.2f} (approved cap $35). CONTROL: the SONNET arm of results/th117_run.json "
             "(same subset, same lean harness). Local models as first built: Qwen3.5-9B judge (TH-114), "
             "nomic-embed v1.5, OpenScholar reranker.", "",
             "## Composite per sample", "", "| arm | s1 | s2 | s3 | spend | tool misuse |", "|---|---|---|---|---|---|",
             "| SONNET (CONTROL) | " + " | ".join(f"{x:.3f}" for x in ctrl_comp) + " | - | - |"]
    for arm, a in per_arm.items():
        lines.append(f"| {arm} | " + " | ".join(f"{x:.3f}" for x in a["composite"])
                     + f" | ${a['cost']:.2f} | {a['noncompliant']}/{a['n']} |")
    lines += ["", "## Paired per-task difference vs SONNET (bootstrap over tasks, 10,000 resamples, CI90)", "",
              "| arm | tool | split | mean diff | CI90 | verdict |", "|---|---|---|---|---|---|"]
    for arm, label, split, m, lo, hi, v in rows:
        lines.append(f"| {arm} | {label} | {split} | {m:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {v} |")
    lines += ["", "Tool misuse = sessions that failed the tool's structural check (agent skipped the tool, gave it too few "
              "anchors, or submitted papers the tool never saw). They stay in the analysis (intent to treat)."]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
