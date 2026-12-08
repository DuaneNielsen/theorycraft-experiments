#!/usr/bin/env python3
"""Build the Q1W6 arm specs from atoms.json (scoring ground truth; agents never see atoms.json).

  specs/complete_spec.md     every atom's complete statement (TH-093 information level)
  specs/control_prose_r1.md  the degraded CONTROL prose, round 1 (E and V atoms in their degraded wording, N atoms absent)
  specs/control_prose_r2.md  round 2: project-specific atoms degraded once more (error codes, response shapes,
                             SIREAD retention, range-lock boundaries); used only if both round-1 screener runs score > 0.80
  specs/SHA256SUMS           hashes, copied into manifest.json when the specs are frozen

Both arms use the same layout (headed sections of plain paragraphs, no tables, no examples), so the arms differ in
information only. Usage: python3 build_specs.py [--check]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ATOMS = HERE / "atoms.json"
OUT = HERE / "specs"
TITLE = "# MVCC + Serializable Snapshot Isolation (SSI) KV Engine"


def load_atoms() -> list[dict]:
    return json.loads(ATOMS.read_text(encoding="utf-8"))["atoms"]


def degraded_text(atom: dict, rnd: int) -> str | None:
    """Wording of the atom in CONTROL round rnd (1 or 2); None means the atom is absent."""
    if atom["grade"] == "N":
        return None
    if rnd == 2 and "degraded2" in atom:
        return atom["degraded2"] or None
    return atom["degraded"]


def render(atoms: list[dict], pick) -> str:
    sections: dict[str, list[str]] = {}
    for a in atoms:
        txt = pick(a)
        if txt:
            sections.setdefault(a["section"], []).append(txt)
    parts = [TITLE]
    for i, (name, paras) in enumerate(sections.items(), 1):
        parts.append(f"## {i}. {name}\n\n" + "\n\n".join(paras))
    return "\n\n".join(parts) + "\n"


def build() -> dict[str, str]:
    atoms = load_atoms()
    return {
        "complete_spec.md": render(atoms, lambda a: a["statement"]),
        "control_prose_r1.md": render(atoms, lambda a: degraded_text(a, 1)),
        "control_prose_r2.md": render(atoms, lambda a: degraded_text(a, 2)),
    }


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if the files on disk differ from a fresh build")
    args = ap.parse_args()
    built = build()
    sums = "".join(f"{sha256(t)}  {n}\n" for n, t in sorted(built.items()))
    if args.check:
        bad = [n for n, t in built.items() if not (OUT / n).is_file() or (OUT / n).read_text(encoding="utf-8") != t]
        if not (OUT / "SHA256SUMS").is_file() or (OUT / "SHA256SUMS").read_text() != sums:
            bad.append("SHA256SUMS")
        if bad:
            print("stale: " + ", ".join(bad), file=sys.stderr)
            return 1
        return 0
    OUT.mkdir(exist_ok=True)
    for n, t in built.items():
        (OUT / n).write_text(t, encoding="utf-8")
    (OUT / "SHA256SUMS").write_text(sums, encoding="utf-8")
    print(sums, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
