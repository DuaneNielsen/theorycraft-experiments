#!/usr/bin/env python3
"""Lightweight deterministic static AST code->test Test Impact Analysis (TIA) mapper.

Usage:
    python3 tia_map.py <repo_root> <changed_file1> [<changed_file2> ...]
    python3 tia_map.py <repo_root> src/flask/json/tag.py --json
    python3 tia_map.py <repo_root> src/flask/ctx.py --top-files 10 --top-tests 20

Builds a static Python AST module-import + symbol-reference graph across source
and test files in < 1s (pure Python stdlib, zero third-party deps) and ranks
impacted test files and test cases, including indirect/transitive callers.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import os
import sys
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Generic Python / test identifiers that carry no module-specific signal.
STOP_SYMBOLS: frozenset[str] = frozenset({
    "self", "cls", "args", "kwargs", "key", "keys", "value", "values", "item",
    "items", "name", "data", "obj", "result", "ret", "rv", "res", "out", "err",
    "exc", "msg", "path", "file", "func", "fn", "f", "x", "y", "i", "k", "v",
    "get", "set", "pop", "add", "put", "run", "call", "open", "close", "read",
    "write", "load", "dump", "init", "copy", "clear", "update", "delete",
    "check", "match", "parse", "format", "render", "send", "create", "make",
    "app", "client", "test", "pytest", "assert", "raises", "monkeypatch",
    "tmp_path", "capsys", "caplog", "req_ctx", "app_ctx", "True", "False",
    "None", "dict", "list", "tuple", "set", "str", "int", "float", "bool",
    "bytes", "object", "type", "super", "len", "iter", "next", "isinstance",
    "issubclass", "getattr", "setattr", "hasattr", "delattr", "repr", "print",
    "Exception", "ValueError", "TypeError", "KeyError", "RuntimeError",
    "AttributeError", "AssertionError", "NotImplementedError", "ImportError",
    "OSError", "IndexError", "StopIteration",
})


@dataclass
class ModuleInfo:
    module_name: str
    rel_path: str
    is_test: bool
    imports: set[str] = field(default_factory=set)
    imported_symbols: set[str] = field(default_factory=set)
    defined_classes: set[str] = field(default_factory=set)
    defined_functions: set[str] = field(default_factory=set)
    defined_methods: set[str] = field(default_factory=set)
    defined_constants: set[str] = field(default_factory=set)
    referenced_symbols: set[str] = field(default_factory=set)
    # test_nodeid -> set of referenced symbols in that test function/method
    test_cases: dict[str, set[str]] = field(default_factory=dict)
    # for source modules: symbol_name -> set of symbols referenced inside its definition
    def_body_refs: dict[str, set[str]] = field(default_factory=dict)

    @property
    def all_defined_symbols(self) -> set[str]:
        return (
            self.defined_classes
            | self.defined_functions
            | self.defined_methods
            | self.defined_constants
        )


def _discover_python_files(repo_root: Path) -> tuple[Path, list[Path], list[Path]]:
    """Locate source root, source .py files, and test .py files."""
    src_root = repo_root / "src" if (repo_root / "src").is_dir() else repo_root
    tests_root = repo_root / "tests"

    ignore_dirs = {
        ".git", ".venv", ".grader_venv", "__pycache__", ".pytest_cache",
        "node_modules", "build", "dist", ".tox", ".mypy_cache",
    }

    src_files: list[Path] = []
    test_files: list[Path] = []

    def walk_py(base: Path, out: list[Path], skip_tests: bool = False) -> None:
        if not base.is_dir():
            return
        for root, dirs, files in os.walk(base):
            dirs[:] = [
                d for d in sorted(dirs)
                if d not in ignore_dirs
                and not d.endswith(".egg-info")
                and not (skip_tests and Path(root, d) == tests_root)
            ]
            for fname in sorted(files):
                if fname.endswith(".py"):
                    out.append(Path(root) / fname)

    walk_py(src_root, src_files, skip_tests=(src_root == repo_root))
    if tests_root.is_dir():
        walk_py(tests_root, test_files)

    return src_root, src_files, test_files


def _path_to_module(path: Path, base_root: Path) -> str:
    rel = path.relative_to(base_root)
    parts = list(rel.parts)
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    else:
        parts[-1] = parts[-1][:-3]
    return ".".join(p for p in parts if p)


def _resolve_relative_import(current_mod: str, is_pkg_init: bool, level: int, module: str | None) -> str:
    parts = current_mod.split(".") if current_mod else []
    if is_pkg_init:
        pkg_parts = parts
    else:
        pkg_parts = parts[:-1]
    up = max(0, level - 1)
    if up > 0:
        pkg_parts = pkg_parts[:-up] if up <= len(pkg_parts) else []
    if module:
        pkg_parts = pkg_parts + module.split(".")
    return ".".join(pkg_parts)


def _extract_refs_from_node(node: ast.AST) -> set[str]:
    refs: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            if len(sub.id) >= 3 and sub.id not in STOP_SYMBOLS:
                refs.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            if len(sub.attr) >= 3 and not sub.attr.startswith("__") and sub.attr not in STOP_SYMBOLS:
                refs.add(sub.attr)
    return refs


def _parse_module(path: Path, repo_root: Path, base_root: Path, is_test: bool) -> ModuleInfo | None:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return None

    mod_name = _path_to_module(path, base_root)
    rel_path = path.relative_to(repo_root).as_posix()
    is_pkg_init = path.name == "__init__.py"
    info = ModuleInfo(module_name=mod_name, rel_path=rel_path, is_test=is_test)

    # 1. Extract imports (including inside functions/TYPE_CHECKING blocks)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                info.imports.add(alias.name)
                if alias.asname and alias.asname not in STOP_SYMBOLS:
                    info.imported_symbols.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                base_mod = _resolve_relative_import(mod_name, is_pkg_init, node.level, node.module)
            else:
                base_mod = node.module or ""
            if base_mod:
                info.imports.add(base_mod)
            for alias in node.names:
                if alias.name == "*":
                    continue
                if base_mod:
                    info.imports.add(f"{base_mod}.{alias.name}")
                if len(alias.name) >= 3 and alias.name not in STOP_SYMBOLS:
                    info.imported_symbols.add(alias.name)
                if alias.asname and len(alias.asname) >= 3 and alias.asname not in STOP_SYMBOLS:
                    info.imported_symbols.add(alias.asname)

    # 2. Extract definitions
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if len(node.name) >= 3 and node.name not in STOP_SYMBOLS:
                info.defined_classes.add(node.name)
                if not is_test:
                    info.def_body_refs[node.name] = _extract_refs_from_node(node)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if is_test and item.name.startswith("test_"):
                        nodeid = f"{rel_path}::{node.name}::{item.name}"
                        info.test_cases[nodeid] = _extract_refs_from_node(item)
                    elif (
                        not is_test
                        and len(item.name) >= 3
                        and not (item.name.startswith("__") and item.name.endswith("__"))
                        and item.name not in STOP_SYMBOLS
                    ):
                        info.defined_methods.add(item.name)
                        info.def_body_refs[item.name] = _extract_refs_from_node(item)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if is_test and node.name.startswith("test_"):
                nodeid = f"{rel_path}::{node.name}"
                info.test_cases[nodeid] = _extract_refs_from_node(node)
            elif (
                not is_test
                and len(node.name) >= 3
                and not (node.name.startswith("__") and node.name.endswith("__"))
                and node.name not in STOP_SYMBOLS
            ):
                info.defined_functions.add(node.name)
                info.def_body_refs[node.name] = _extract_refs_from_node(node)
        elif isinstance(node, ast.Assign) and not is_test:
            for target in node.targets:
                if isinstance(target, ast.Name) and len(target.id) >= 3 and target.id not in STOP_SYMBOLS:
                    if not target.id.startswith("_"):
                        info.defined_constants.add(target.id)
        elif isinstance(node, ast.AnnAssign) and not is_test:
            if isinstance(node.target, ast.Name) and len(node.target.id) >= 3 and node.target.id not in STOP_SYMBOLS:
                if not node.target.id.startswith("_"):
                    info.defined_constants.add(node.target.id)

    # 3. Extract all referenced symbols in the module
    info.referenced_symbols = _extract_refs_from_node(tree) | info.imported_symbols
    return info


def analyze_impact(
    repo_root: Path,
    changed_files: list[str],
    top_files: int = 15,
    top_tests: int = 30,
) -> dict[str, Any]:
    t0 = time.monotonic()
    repo_root = repo_root.resolve()
    src_root, src_files, test_files = _discover_python_files(repo_root)

    src_modules: dict[str, ModuleInfo] = {}
    path_to_src_mod: dict[str, str] = {}
    for p in src_files:
        info = _parse_module(p, repo_root, src_root, is_test=False)
        if info:
            src_modules[info.module_name] = info
            path_to_src_mod[info.rel_path] = info.module_name

    test_modules: dict[str, ModuleInfo] = {}
    for p in test_files:
        # Only treat actual test modules (test_*.py or *_test.py) as runnable test files;
        # fixtures in conftest.py are parsed separately if needed.
        if not (p.name.startswith("test_") or p.name.endswith("_test.py")):
            continue
        info = _parse_module(p, repo_root, repo_root, is_test=True)
        if info and info.test_cases:
            test_modules[info.rel_path] = info

    # Resolve changed files -> source module names
    changed_mods: list[str] = []
    unresolved: list[str] = []
    for cf in changed_files:
        cf_path = Path(cf)
        if cf_path.is_absolute():
            try:
                rel = cf_path.resolve().relative_to(repo_root).as_posix()
            except ValueError:
                rel = cf
        else:
            rel = cf_path.as_posix().lstrip("./")
        if rel in path_to_src_mod:
            changed_mods.append(path_to_src_mod[rel])
        elif rel in src_modules:
            changed_mods.append(rel)
        else:
            # Try suffix match
            matches = [m for rp, m in path_to_src_mod.items() if rp.endswith(rel)]
            if matches:
                changed_mods.extend(matches)
            else:
                unresolved.append(cf)

    changed_mods = list(dict.fromkeys(changed_mods))
    changed_set = set(changed_mods)

    # Build source-to-source reverse import graph (importers[target] -> set of importers)
    # and symbol-based source-to-source edges (when a module imports a parent pkg and uses symbols).
    src_importers: dict[str, set[str]] = defaultdict(set)
    for mod_name, info in src_modules.items():
        for imp in info.imports:
            if imp in src_modules and imp != mod_name:
                src_importers[imp].add(mod_name)

    # BFS from changed_mods across source modules to compute shortest hop distance and chains
    mod_dist: dict[str, int] = {m: 0 for m in changed_mods}
    mod_chain: dict[str, list[str]] = {m: [m] for m in changed_mods}
    queue: deque[str] = deque(changed_mods)
    while queue:
        cur = queue.popleft()
        cur_d = mod_dist[cur]
        for nxt in sorted(src_importers.get(cur, ())):
            if nxt not in mod_dist:
                mod_dist[nxt] = cur_d + 1
                mod_chain[nxt] = mod_chain[cur] + [nxt]
                queue.append(nxt)

    # Compute IDF weights for symbols across all test modules
    n_tests = max(1, len(test_modules))
    sym_df: dict[str, int] = defaultdict(int)
    for tinfo in test_modules.values():
        for sym in tinfo.referenced_symbols:
            sym_df[sym] += 1

    def idf(sym: str) -> float:
        df = sym_df.get(sym, 0)
        return math.log((n_tests + 1.0) / (df + 1.0)) + 0.5

    # Collect direct symbols defined in changed modules and 1-hop dependent modules
    direct_symbols: set[str] = set()
    for m in changed_mods:
        if m in src_modules:
            direct_symbols |= src_modules[m].all_defined_symbols

    hop1_mods = [m for m, d in mod_dist.items() if d == 1]
    hop1_symbols: set[str] = set()
    for m in hop1_mods:
        minfo = src_modules.get(m)
        if not minfo:
            continue
        # Only propagate symbols from a 1-hop dependent module whose own definition
        # body actually references a symbol from the changed module(s) (or module-leaf name),
        # preventing large hub modules like flask.sansio.app from leaking unrelated methods.
        changed_leafs = {cm.split(".")[-1] for cm in changed_mods}
        trigger_syms = direct_symbols | changed_leafs
        for sym, body_refs in minfo.def_body_refs.items():
            if body_refs & trigger_syms:
                hop1_symbols.add(sym)
    hop1_symbols -= direct_symbols

    # How many test files import each source module (for hub dampening)
    mod_test_fanout: dict[str, int] = defaultdict(int)
    for tinfo in test_modules.values():
        seen_mods: set[str] = set()
        for imp in tinfo.imports:
            if imp in src_modules:
                seen_mods.add(imp)
        for m in seen_mods:
            mod_test_fanout[m] += 1

    # Score every test file
    ranked_files: list[dict[str, Any]] = []
    ranked_cases: list[dict[str, Any]] = []

    for trel, tinfo in sorted(test_modules.items()):
        score = 0.0
        reasons: list[str] = []
        min_hops: int | None = None

        # A. Direct module imports
        direct_imps = sorted(m for m in tinfo.imports if m in changed_set)
        if direct_imps:
            score += 12.0 * len(direct_imps)
            min_hops = 0
            reasons.append(f"direct import: {', '.join(direct_imps)}")

        # B. Transitive module imports (skipping root hub dilution via fanout dampening)
        best_trans_chain: list[str] | None = None
        best_trans_score = 0.0
        trans_hits: list[tuple[float, int, list[str]]] = []
        for imp in tinfo.imports:
            if imp in mod_dist and imp not in changed_set:
                d = mod_dist[imp]
                fanout = mod_test_fanout.get(imp, 1)
                # Specific intermediate modules (low fanout) get higher weight than root hubs
                w = (5.0 / d) * (1.0 / (1.0 + 0.25 * max(0, fanout - 1)))
                trans_hits.append((w, d, mod_chain[imp]))
                if min_hops is None or d < min_hops:
                    min_hops = d
        if trans_hits:
            trans_hits.sort(key=lambda x: (-x[0], x[1]))
            # Add top 2 distinct transitive paths
            for w, _d, chain in trans_hits[:2]:
                score += w
                if w > best_trans_score:
                    best_trans_score = w
                    best_trans_chain = chain
            if best_trans_chain:
                reasons.append(f"transitive: {' -> '.join(best_trans_chain)}")

        # C. Direct symbol overlap (test file references symbols defined in changed module)
        matched_direct = sorted(
            direct_symbols & tinfo.referenced_symbols,
            key=lambda s: (-idf(s), s),
        )
        if matched_direct:
            sym_score = sum(idf(s) for s in matched_direct[:8])
            score += sym_score * 1.8
            reasons.append(f"direct symbols ({len(matched_direct)}): {', '.join(matched_direct[:5])}")

        # D. 1-hop indirect symbol overlap (test file references symbols of a module that imports changed module)
        matched_hop1 = sorted(
            hop1_symbols & tinfo.referenced_symbols,
            key=lambda s: (-idf(s), s),
        )
        if matched_hop1:
            hop1_score = sum(idf(s) for s in matched_hop1[:6]) * 0.75
            score += hop1_score
            reasons.append(f"1-hop symbols ({len(matched_hop1)}): {', '.join(matched_hop1[:4])}")

        # E. Filename heuristic bonus (e.g. tag.py -> test_json_tag.py, config.py -> test_config.py)
        for m in changed_mods:
            leaf = m.split(".")[-1]
            if len(leaf) >= 3 and leaf in Path(trel).stem.split("_"):
                score += 6.0
                reasons.append(f"module-name match: {leaf}")

        if score > 0.0:
            ranked_files.append({
                "test_file": trel,
                "score": round(score, 2),
                "hops": min_hops if min_hops is not None else -1,
                "test_count": len(tinfo.test_cases),
                "reasons": reasons,
            })

            # Score individual test cases within impacted test files
            for nodeid, case_refs in tinfo.test_cases.items():
                c_direct = sorted(direct_symbols & case_refs, key=lambda s: (-idf(s), s))
                c_hop1 = sorted(hop1_symbols & case_refs, key=lambda s: (-idf(s), s))
                c_score = (
                    sum(idf(s) for s in c_direct[:6]) * 2.0
                    + sum(idf(s) for s in c_hop1[:4]) * 0.8
                    + (2.0 if direct_imps else 0.0)
                )
                if c_score > 0.0:
                    ranked_cases.append({
                        "nodeid": nodeid,
                        "score": round(c_score, 2),
                        "direct_symbols": c_direct[:5],
                        "hop1_symbols": c_hop1[:4],
                    })

    ranked_files.sort(key=lambda x: (-x["score"], x["test_file"]))
    ranked_cases.sort(key=lambda x: (-x["score"], x["nodeid"]))

    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
    top_file_slice = ranked_files[:top_files]
    top_case_slice = ranked_cases[:top_tests]

    return {
        "repo_root": str(repo_root),
        "changed_files": changed_files,
        "changed_modules": changed_mods,
        "unresolved_files": unresolved,
        "impacted_source_modules": [
            {"module": m, "hops": d, "chain": mod_chain[m]}
            for m, d in sorted(mod_dist.items(), key=lambda x: (x[1], x[0]))
        ],
        "impacted_test_files": top_file_slice,
        "impacted_test_cases": top_case_slice,
        "total_test_files_scanned": len(test_modules),
        "total_source_modules_scanned": len(src_modules),
        "elapsed_ms": elapsed_ms,
        "pytest_cmd": "pytest " + " ".join(x["test_file"] for x in top_file_slice[:8]),
    }


def _print_human(report: dict[str, Any]) -> None:
    print(
        f"TIA Map ({report['elapsed_ms']} ms | "
        f"{report['total_source_modules_scanned']} src modules, "
        f"{report['total_test_files_scanned']} test files)"
    )
    print(f"Changed modules: {', '.join(report['changed_modules']) or '(none)'}")
    if report["unresolved_files"]:
        print(f"Unresolved files: {', '.join(report['unresolved_files'])}")

    dep_mods = [m for m in report["impacted_source_modules"] if m["hops"] > 0]
    if dep_mods:
        print("\nImpacted source modules (transitive):")
        for m in dep_mods[:10]:
            print(f"  [hop {m['hops']}] {' -> '.join(m['chain'])}")

    print("\nRanked impacted test files:")
    for idx, item in enumerate(report["impacted_test_files"], 1):
        hop_str = f"hop={item['hops']}" if item["hops"] >= 0 else "sym-only"
        print(
            f"  {idx:2d}. {item['test_file']} "
            f"(score={item['score']:.2f}, {hop_str}, {item['test_count']} tests)"
        )
        for r in item["reasons"]:
            print(f"        - {r}")

    if report["impacted_test_cases"]:
        print("\nTop impacted test cases:")
        for item in report["impacted_test_cases"][:12]:
            syms = item["direct_symbols"] or item["hop1_symbols"]
            print(f"  - {item['nodeid']} (score={item['score']:.2f}, syms={', '.join(syms[:4])})")

    print(f"\nSuggested targeted command:\n  {report['pytest_cmd']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Static AST code->test Test Impact Analysis (TIA) mapper."
    )
    parser.add_argument("repo_root", help="Path to repository root.")
    parser.add_argument("changed_files", nargs="+", help="Changed source file path(s).")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument("--top-files", type=int, default=12, help="Max ranked test files.")
    parser.add_argument("--top-tests", type=int, default=20, help="Max ranked test cases.")
    args = parser.parse_args(argv)

    report = analyze_impact(
        Path(args.repo_root),
        args.changed_files,
        top_files=args.top_files,
        top_tests=args.top_tests,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_human(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
