#!/usr/bin/env python3
"""Black-box parallel scorer and independent AST model verifier for SMT-LIB2 QF_UFLRA.

Usage:
    python3 score.py --bin ./dist/smt-uflra [--json-out out.json] [--md-out out.md]
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_SUITE = ROOT / "suite.json"

# ---------------------------------------------------------------------------
# S-Expression Lexer & Parser (SMT-LIB 2.6)
# ---------------------------------------------------------------------------

NUMERAL_RE = re.compile(r"^(0|[1-9][0-9]*)$")
DECIMAL_RE = re.compile(r"^(0|[1-9][0-9]*)\.[0-9]+$")


class ParseError(Exception):
    pass


class ModelEvalError(Exception):
    pass


@dataclass(frozen=True)
class Sym:
    """An SMT-LIB2 symbol (simple or |quoted|, normalized to its inner name)."""
    name: str

    def __repr__(self) -> str:
        return f"Sym({self.name!r})"


@dataclass(frozen=True)
class StrLit:
    value: str


@dataclass(frozen=True)
class UninterpVal:
    sort: str
    elem: str


@dataclass(frozen=True)
class ArrayVal:
    """Extensional almost-constant array value: default + canonical non-default overrides."""
    index_sort: str
    elem_sort: str
    default: "Value"
    overrides: tuple[tuple["Value", "Value"], ...] = ()

    @staticmethod
    def _sort_key(v: "Value") -> tuple[int, Any]:
        if isinstance(v, bool):
            return (0, 1 if v else 0)
        if isinstance(v, Fraction):
            return (1, v)
        if isinstance(v, UninterpVal):
            return (2, (v.sort, v.elem))
        if isinstance(v, ArrayVal):
            return (3, (v.index_sort, v.elem_sort, ArrayVal._sort_key(v.default), tuple((ArrayVal._sort_key(k), ArrayVal._sort_key(val)) for k, val in v.overrides)))
        return (9, repr(v))

    @classmethod
    def make(
        cls,
        index_sort: str,
        elem_sort: str,
        default: "Value",
        mapping: dict["Value", "Value"] | None = None,
    ) -> "ArrayVal":
        items: list[tuple[Value, Value]] = []
        if mapping:
            for k, v in mapping.items():
                if not val_eq(v, default):
                    items.append((k, v))
            items.sort(key=lambda kv: cls._sort_key(kv[0]))
        return cls(index_sort=index_sort, elem_sort=elem_sort, default=default, overrides=tuple(items))

    def select(self, idx: "Value") -> "Value":
        for k, v in self.overrides:
            if val_eq(k, idx):
                return v
        return self.default

    def store(self, idx: "Value", val: "Value") -> "ArrayVal":
        m: dict[Value, Value] = dict(self.overrides)
        if val_eq(val, self.default):
            # Remove override if it equals default
            to_del = [k for k in m if val_eq(k, idx)]
            for k in to_del:
                del m[k]
        else:
            to_del = [k for k in m if val_eq(k, idx)]
            for k in to_del:
                del m[k]
            m[idx] = val
        return ArrayVal.make(self.index_sort, self.elem_sort, self.default, m)


def sort_to_str(expr: SExpr) -> str:
    if isinstance(expr, Sym):
        return expr.name
    if isinstance(expr, list) and expr:
        return "(" + " ".join(sort_to_str(x) for x in expr) + ")"
    raise ModelEvalError(f"Malformed sort expression: {expr!r}")


def parse_array_sort(expr: SExpr) -> tuple[str, str] | None:
    if (
        isinstance(expr, list)
        and len(expr) == 3
        and isinstance(expr[0], Sym)
        and expr[0].name == "Array"
    ):
        return (sort_to_str(expr[1]), sort_to_str(expr[2]))
    return None


def split_array_sort_str(sort_str: str) -> tuple[str, str] | None:
    if not sort_str.startswith("(Array "):
        return None
    parsed = parse_sexprs(sort_str)
    if len(parsed) == 1:
        return parse_array_sort(parsed[0])
    return None


SExpr = Sym | StrLit | list["SExpr"]


def tokenize(text: str) -> list[str | Sym | StrLit]:
    tokens: list[str | Sym | StrLit] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
        elif ch == ";":
            j = text.find("\n", i)
            if j == -1:
                break
            i = j + 1
        elif ch == "(" or ch == ")":
            tokens.append(ch)
            i += 1
        elif ch == "|":
            j = i + 1
            while j < n and text[j] != "|":
                j += 1
            if j >= n:
                raise ParseError("Unterminated quoted symbol |...|")
            tokens.append(Sym(text[i + 1 : j]))
            i = j + 1
        elif ch == '"':
            j = i + 1
            buf: list[str] = []
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                    else:
                        j += 1
                        break
                else:
                    buf.append(text[j])
                    j += 1
            else:
                raise ParseError("Unterminated string literal")
            tokens.append(StrLit("".join(buf)))
            i = j
        else:
            j = i
            while j < n and text[j] not in " \t\r\n();|\"":
                j += 1
            tokens.append(Sym(text[i:j]))
            i = j
    return tokens


def parse_sexprs(text: str) -> list[SExpr]:
    tokens = tokenize(text)
    out: list[SExpr] = []
    stack: list[list[SExpr]] = []
    for tok in tokens:
        if tok == "(":
            stack.append([])
        elif tok == ")":
            if not stack:
                raise ParseError("Unexpected ')'")
            lst = stack.pop()
            if stack:
                stack[-1].append(lst)
            else:
                out.append(lst)
        else:
            assert isinstance(tok, (Sym, StrLit))
            if stack:
                stack[-1].append(tok)
            else:
                out.append(tok)
    if stack:
        raise ParseError("Unclosed '('")
    return out


# ---------------------------------------------------------------------------
# Script Simulator: snapshots active assertions/decls at each (get-model)
# ---------------------------------------------------------------------------

@dataclass
class ScopeSnapshot:
    sorts: set[str]
    decls: dict[str, tuple[list[str], str]]  # name -> (arg_sorts, ret_sort)
    assertions: list[SExpr]


@dataclass
class ExpectedEvent:
    kind: str  # "check-sat" or "get-model"
    verdict: str | None = None  # for check-sat
    snapshot: ScopeSnapshot | None = None  # for get-model


def extract_events(smt2_text: str, expected_verdicts: list[str]) -> list[ExpectedEvent]:
    cmds = parse_sexprs(smt2_text)
    frames: list[tuple[set[str], dict[str, tuple[list[str], str]], list[SExpr]]] = [
        (set(), {}, [])
    ]
    events: list[ExpectedEvent] = []
    v_idx = 0

    def take_snapshot() -> ScopeSnapshot:
        sorts: set[str] = set()
        decls: dict[str, tuple[list[str], str]] = {}
        assertions: list[SExpr] = []
        for f_sorts, f_decls, f_asserts in frames:
            sorts |= f_sorts
            decls.update(f_decls)
            assertions.extend(f_asserts)
        return ScopeSnapshot(sorts=sorts, decls=decls, assertions=assertions)

    for cmd in cmds:
        if not isinstance(cmd, list) or not cmd or not isinstance(cmd[0], Sym):
            continue
        head = cmd[0].name
        if head == "exit":
            break
        elif head == "reset":
            frames = [(set(), {}, [])]
        elif head == "push":
            n = int(cmd[1].name) if len(cmd) > 1 and isinstance(cmd[1], Sym) else 1
            for _ in range(n):
                frames.append((set(), {}, []))
        elif head == "pop":
            n = int(cmd[1].name) if len(cmd) > 1 and isinstance(cmd[1], Sym) else 1
            for _ in range(n):
                if len(frames) > 1:
                    frames.pop()
        elif head == "declare-sort":
            if len(cmd) >= 2 and isinstance(cmd[1], Sym):
                frames[-1][0].add(cmd[1].name)
        elif head == "declare-const":
            if len(cmd) >= 3 and isinstance(cmd[1], Sym):
                frames[-1][1][cmd[1].name] = ([], sort_to_str(cmd[2]))
        elif head == "declare-fun":
            if len(cmd) >= 4 and isinstance(cmd[1], Sym) and isinstance(cmd[2], list):
                arg_sorts = [sort_to_str(a) for a in cmd[2]]
                frames[-1][1][cmd[1].name] = (arg_sorts, sort_to_str(cmd[3]))
        elif head == "assert":
            if len(cmd) >= 2:
                frames[-1][2].append(cmd[1])
        elif head == "check-sat":
            if v_idx >= len(expected_verdicts):
                raise ValueError("More check-sat commands than golden verdicts")
            events.append(ExpectedEvent(kind="check-sat", verdict=expected_verdicts[v_idx]))
            v_idx += 1
        elif head == "get-model":
            events.append(ExpectedEvent(kind="get-model", snapshot=take_snapshot()))

    if v_idx != len(expected_verdicts):
        raise ValueError(f"Expected {len(expected_verdicts)} check-sat commands, found {v_idx}")
    return events


# ---------------------------------------------------------------------------
# Independent Exact-Rational AST Model Verifier
# ---------------------------------------------------------------------------

@dataclass
class FuncDef:
    params: list[tuple[str, str]]  # [(param_name, sort)]
    ret_sort: str
    body: SExpr


Value = bool | Fraction | UninterpVal | ArrayVal


def val_eq(a: Value, b: Value) -> bool:
    """Type-safe SMT equality (prevents Python's True == Fraction(1) pitfall)."""
    if type(a) is not type(b):
        raise ModelEvalError(f"Type mismatch in equality: {type(a).__name__} vs {type(b).__name__}")
    if isinstance(a, ArrayVal) and isinstance(b, ArrayVal):
        if a.index_sort != b.index_sort or a.elem_sort != b.elem_sort:
            raise ModelEvalError(
                f"Array sort mismatch in equality: (Array {a.index_sort} {a.elem_sort}) vs (Array {b.index_sort} {b.elem_sort})"
            )
        if a.index_sort == "Bool":
            return val_eq(a.select(True), b.select(True)) and val_eq(a.select(False), b.select(False))
        if not val_eq(a.default, b.default):
            return False
        if len(a.overrides) != len(b.overrides):
            return False
        for (ka, va), (kb, vb) in zip(a.overrides, b.overrides):
            if not (val_eq(ka, kb) and val_eq(va, vb)):
                return False
        return True
    return a == b


def euclid_div_mod(a: int, b: int) -> tuple[int, int]:
    """SMT-LIB 2.6 Euclidean integer division and modulo (0 <= r < |b|)."""
    if b == 0:
        raise ModelEvalError("Integer division/modulo by zero in model evaluation")
    if b > 0:
        q = a // b
        r = a - b * q
        return q, r
    q = -(a // (-b))
    r = a - b * q
    return q, r


def check_sort_val(val: Value, expected_sort: str | None, ctx: str = "") -> Value:
    """Enforce Int integrality and Array sort conformance."""
    if expected_sort == "Int":
        if not isinstance(val, Fraction) or val.denominator != 1:
            raise ModelEvalError(f"Expected Int value{f' ({ctx})' if ctx else ''}, got {val!r}")
    elif expected_sort == "Bool":
        if not isinstance(val, bool):
            raise ModelEvalError(f"Expected Bool value{f' ({ctx})' if ctx else ''}, got {val!r}")
    elif expected_sort == "Real":
        if not isinstance(val, Fraction):
            raise ModelEvalError(f"Expected Real value{f' ({ctx})' if ctx else ''}, got {val!r}")
    elif expected_sort is not None and expected_sort.startswith("(Array "):
        if not isinstance(val, ArrayVal):
            raise ModelEvalError(f"Expected {expected_sort} value{f' ({ctx})' if ctx else ''}, got {val!r}")
    return val


def parse_model_sexpr(model_expr: SExpr) -> tuple[dict[str, FuncDef], dict[str, str]]:
    """Parse a (get-model) S-expression into (func_defs, universe_elems)."""
    if not isinstance(model_expr, list):
        raise ModelEvalError(f"Model must be a list S-expression, got {model_expr!r}")

    items = model_expr
    if items and isinstance(items[0], Sym) and items[0].name == "model":
        items = items[1:]

    defs: dict[str, FuncDef] = {}
    universe: dict[str, str] = {}  # elem_name -> sort_name

    for item in items:
        if not isinstance(item, list) or not item or not isinstance(item[0], Sym):
            raise ModelEvalError(f"Invalid model entry: {item!r}")
        head = item[0].name
        if head == "define-fun":
            if len(item) != 5:
                raise ModelEvalError(f"Malformed define-fun (arity {len(item)}): {item!r}")
            name_sym, params_expr, ret_expr, body = item[1], item[2], item[3], item[4]
            if not isinstance(name_sym, Sym) or not isinstance(params_expr, list):
                raise ModelEvalError(f"Malformed define-fun header: {item!r}")
            ret_sort = sort_to_str(ret_expr)
            params: list[tuple[str, str]] = []
            for p in params_expr:
                if not isinstance(p, list) or len(p) != 2 or not isinstance(p[0], Sym):
                    raise ModelEvalError(f"Malformed define-fun parameter: {p!r}")
                params.append((p[0].name, sort_to_str(p[1])))
            defs[name_sym.name] = FuncDef(params=params, ret_sort=ret_sort, body=body)
        elif head == "declare-fun":
            # Z3 emits (declare-fun U!val!0 () U) for abstract domain elements
            if len(item) == 4 and isinstance(item[1], Sym) and isinstance(item[2], list) and len(item[2]) == 0 and isinstance(item[3], Sym):
                universe[item[1].name] = item[3].name
        elif head == "forall":
            # Z3 emits cardinality constraints for uninterpreted sorts; ignore
            continue
        elif head == "define-fun-rec":
            raise ModelEvalError("Recursive define-fun-rec not supported in QF_UFLRA/QF_AUFLIA models")
        else:
            # Ignore benign annotations, reject error forms
            if head == "error":
                raise ModelEvalError(f"Solver emitted error in model: {item!r}")
            raise ModelEvalError(f"Unexpected form in model: {head!r}")

    return defs, universe


class ModelEvaluator:
    def __init__(self, snapshot: ScopeSnapshot, defs: dict[str, FuncDef], universe: dict[str, str]) -> None:
        self.snapshot = snapshot
        self.defs = defs
        self.universe = universe

    def _func_to_array(self, param_name: str, index_sort: str, elem_sort: str, body: SExpr, depth: int) -> ArrayVal:
        """Convert a 1-arg ite-table function body into an extensional ArrayVal."""
        # Collect (ite (= param k) v else_branch) chains
        overrides: dict[Value, Value] = {}
        cur = body
        while isinstance(cur, list) and len(cur) == 4 and isinstance(cur[0], Sym) and cur[0].name == "ite":
            cond, then_b, else_b = cur[1], cur[2], cur[3]
            if (
                isinstance(cond, list)
                and len(cond) == 3
                and isinstance(cond[0], Sym)
                and cond[0].name == "="
            ):
                lhs, rhs = cond[1], cond[2]
                if isinstance(lhs, Sym) and lhs.name == param_name:
                    k_expr = rhs
                elif isinstance(rhs, Sym) and rhs.name == param_name:
                    k_expr = lhs
                else:
                    raise ModelEvalError(f"Unsupported as-array ite condition: {cond!r}")
                k_val = self.eval_term(k_expr, {}, expected_sort=index_sort, depth=depth + 1)
                v_val = self.eval_term(then_b, {}, expected_sort=elem_sort, depth=depth + 1)
                # Earlier ite branches take precedence over later ones
                if not any(val_eq(k_val, existing) for existing in overrides):
                    overrides[k_val] = v_val
                cur = else_b
            else:
                raise ModelEvalError(f"Unsupported as-array ite condition: {cond!r}")
        default_val = self.eval_term(cur, {}, expected_sort=elem_sort, depth=depth + 1)
        return ArrayVal.make(index_sort, elem_sort, default_val, overrides)

    def eval_term(
        self,
        expr: SExpr,
        env: dict[str, Value],
        expected_sort: str | None = None,
        depth: int = 0,
    ) -> Value:
        if depth > 200:
            raise ModelEvalError("Evaluation depth exceeded (cyclic model definition?)")

        if isinstance(expr, Sym):
            name = expr.name
            if name in env:
                return env[name]
            if name == "true":
                return True
            if name == "false":
                return False
            if NUMERAL_RE.match(name):
                return Fraction(int(name), 1)
            if DECIMAL_RE.match(name):
                if expected_sort == "Int":
                    raise ModelEvalError(f"Decimal literal {name!r} is not valid for Int sort")
                return Fraction(name)
            if name in self.defs:
                fdef = self.defs[name]
                if fdef.params:
                    raise ModelEvalError(f"Function {name!r} used as 0-ary constant")
                decl_ret = self.snapshot.decls[name][1] if name in self.snapshot.decls else fdef.ret_sort
                val = self.eval_term(fdef.body, {}, expected_sort=decl_ret, depth=depth + 1)
                return check_sort_val(val, decl_ret, ctx=f"constant {name}")
            if name in self.universe:
                return UninterpVal(self.universe[name], name)
            # If we are inside a define-fun returning an uninterpreted sort, allow bare element symbol
            if (
                expected_sort is not None
                and expected_sort not in ("Bool", "Real", "Int")
                and not expected_sort.startswith("(Array ")
            ):
                return UninterpVal(expected_sort, name)
            raise ModelEvalError(f"Unbound or missing symbol in model: {name!r}")

        if isinstance(expr, StrLit):
            raise ModelEvalError(f"Unexpected string literal in term: {expr!r}")

        if not expr:
            raise ModelEvalError("Empty S-expression in term")

        head = expr[0]
        # Handle ((as const (Array I E)) default_val)
        if isinstance(head, list):
            if (
                len(head) == 3
                and isinstance(head[0], Sym)
                and head[0].name == "as"
                and isinstance(head[1], Sym)
                and head[1].name == "const"
            ):
                arr_parts = parse_array_sort(head[2])
                if arr_parts is None or len(expr) != 2:
                    raise ModelEvalError(f"Malformed ((as const ...) v) term: {expr!r}")
                idx_sort, elem_sort = arr_parts
                default_val = self.eval_term(expr[1], env, expected_sort=elem_sort, depth=depth + 1)
                check_sort_val(default_val, elem_sort, ctx="const array default")
                return ArrayVal.make(idx_sort, elem_sort, default_val)
            raise ModelEvalError(f"Non-symbol operator: {head!r}")
        if not isinstance(head, Sym):
            raise ModelEvalError(f"Non-symbol operator: {head!r}")
        op = head.name
        args = expr[1:]

        # (_ as-array fname) emitted by Z3 for array-valued parameters / functions
        if op == "_":
            if len(args) == 2 and isinstance(args[0], Sym) and args[0].name == "as-array" and isinstance(args[1], Sym):
                fname = args[1].name
                if fname not in self.defs:
                    raise ModelEvalError(f"Unknown helper function in (_ as-array {fname})")
                fdef = self.defs[fname]
                if len(fdef.params) != 1:
                    raise ModelEvalError(f"(_ as-array {fname}) requires 1-arg function, got {len(fdef.params)}")
                p_name, idx_sort = fdef.params[0]
                return self._func_to_array(p_name, idx_sort, fdef.ret_sort, fdef.body, depth + 1)
            raise ModelEvalError(f"Unsupported indexed identifier: {expr!r}")

        # (lambda ((x I)) body) for array values
        if op == "lambda":
            if len(args) == 2 and isinstance(args[0], list) and len(args[0]) == 1:
                p = args[0][0]
                if isinstance(p, list) and len(p) == 2 and isinstance(p[0], Sym):
                    p_name = p[0].name
                    idx_sort = sort_to_str(p[1])
                    elem_sort = "Int"
                    if expected_sort is not None:
                        parts = split_array_sort_str(expected_sort)
                        if parts is not None:
                            elem_sort = parts[1]
                    return self._func_to_array(p_name, idx_sort, elem_sort, args[1], depth + 1)
            raise ModelEvalError(f"Malformed lambda term: {expr!r}")

        # (as @elem Sort)
        if op == "as":
            if len(args) == 2 and isinstance(args[0], Sym) and isinstance(args[1], Sym):
                return UninterpVal(args[1].name, args[0].name)
            raise ModelEvalError(f"Malformed (as ...) term: {expr!r}")

        # (let ((x1 t1) ...) body) — parallel binding!
        if op == "let":
            if len(args) != 2 or not isinstance(args[0], list):
                raise ModelEvalError(f"Malformed let: {expr!r}")
            new_bindings: dict[str, Value] = {}
            for b in args[0]:
                if not isinstance(b, list) or len(b) != 2 or not isinstance(b[0], Sym):
                    raise ModelEvalError(f"Malformed let binding: {b!r}")
                new_bindings[b[0].name] = self.eval_term(b[1], env, depth=depth + 1)
            child_env = dict(env)
            child_env.update(new_bindings)
            return self.eval_term(args[1], child_env, expected_sort=expected_sort, depth=depth + 1)

        # Boolean operators
        if op == "not":
            if len(args) != 1:
                raise ModelEvalError("not expects 1 arg")
            v = self.eval_term(args[0], env, expected_sort="Bool", depth=depth + 1)
            if not isinstance(v, bool):
                raise ModelEvalError("not expects Bool")
            return not v

        if op == "and":
            if not args:
                return True
            for a in args:
                v = self.eval_term(a, env, expected_sort="Bool", depth=depth + 1)
                if not isinstance(v, bool):
                    raise ModelEvalError("and expects Bool")
                if not v:
                    return False
            return True

        if op == "or":
            if not args:
                return False
            for a in args:
                v = self.eval_term(a, env, expected_sort="Bool", depth=depth + 1)
                if not isinstance(v, bool):
                    raise ModelEvalError("or expects Bool")
                if v:
                    return True
            return False

        if op == "=>":
            if len(args) < 2:
                raise ModelEvalError("=> expects >= 2 args")
            vals = [self.eval_term(a, env, expected_sort="Bool", depth=depth + 1) for a in args]
            if not all(isinstance(v, bool) for v in vals):
                raise ModelEvalError("=> expects Bool")
            # Right-associative: a => (b => c)
            res = vals[-1]
            for v in reversed(vals[:-1]):
                res = (not v) or res
            return res

        if op == "xor":
            if len(args) < 2:
                raise ModelEvalError("xor expects >= 2 args")
            res = False
            for a in args:
                v = self.eval_term(a, env, expected_sort="Bool", depth=depth + 1)
                if not isinstance(v, bool):
                    raise ModelEvalError("xor expects Bool")
                res = res != v
            return res

        if op == "ite":
            if len(args) != 3:
                raise ModelEvalError("ite expects 3 args")
            cond = self.eval_term(args[0], env, expected_sort="Bool", depth=depth + 1)
            if not isinstance(cond, bool):
                raise ModelEvalError("ite condition must be Bool")
            branch = args[1] if cond else args[2]
            return self.eval_term(branch, env, expected_sort=expected_sort, depth=depth + 1)

        # Polymorphic equality / distinct
        if op == "=":
            if len(args) < 2:
                raise ModelEvalError("= expects >= 2 args")
            vals = [self.eval_term(a, env, depth=depth + 1) for a in args]
            return all(val_eq(vals[i], vals[i + 1]) for i in range(len(vals) - 1))

        if op == "distinct":
            if len(args) < 2:
                raise ModelEvalError("distinct expects >= 2 args")
            vals = [self.eval_term(a, env, depth=depth + 1) for a in args]
            for i in range(len(vals)):
                for j in range(i + 1, len(vals)):
                    if val_eq(vals[i], vals[j]):
                        return False
            return True

        # Exact rational arithmetic
        if op == "+":
            if not args:
                return Fraction(0)
            total = Fraction(0)
            for a in args:
                v = self.eval_term(a, env, expected_sort="Real", depth=depth + 1)
                if not isinstance(v, Fraction):
                    raise ModelEvalError("+ expects Real")
                total += v
            return total

        if op == "-":
            if not args:
                raise ModelEvalError("- expects >= 1 arg")
            vals = [self.eval_term(a, env, expected_sort="Real", depth=depth + 1) for a in args]
            if not all(isinstance(v, Fraction) for v in vals):
                raise ModelEvalError("- expects Real")
            if len(vals) == 1:
                return -vals[0]  # type: ignore[operator]
            res = vals[0]
            for v in vals[1:]:
                res = res - v  # type: ignore[operator]
            return res

        if op == "*":
            if len(args) < 2:
                raise ModelEvalError("* expects >= 2 args")
            prod = Fraction(1)
            for a in args:
                v = self.eval_term(a, env, expected_sort="Real", depth=depth + 1)
                if not isinstance(v, Fraction):
                    raise ModelEvalError("* expects Real")
                prod *= v
            return prod

        if op == "/":
            if len(args) < 2:
                raise ModelEvalError("/ expects >= 2 args")
            vals = [self.eval_term(a, env, expected_sort="Real", depth=depth + 1) for a in args]
            if not all(isinstance(v, Fraction) for v in vals):
                raise ModelEvalError("/ expects Real")
            res = vals[0]
            for v in vals[1:]:
                if v == 0:
                    raise ModelEvalError("Division by zero in model evaluation")
                res = res / v  # type: ignore[operator]
            return res

        if op in ("div", "mod"):
            if len(args) != 2:
                raise ModelEvalError(f"{op} expects 2 args")
            a_v = self.eval_term(args[0], env, expected_sort="Int", depth=depth + 1)
            b_v = self.eval_term(args[1], env, expected_sort="Int", depth=depth + 1)
            if not isinstance(a_v, Fraction) or a_v.denominator != 1 or not isinstance(b_v, Fraction) or b_v.denominator != 1:
                raise ModelEvalError(f"{op} expects Int operands, got {a_v!r}, {b_v!r}")
            q, r = euclid_div_mod(a_v.numerator, b_v.numerator)
            return Fraction(q if op == "div" else r, 1)

        # Theory of Arrays: select & store
        if op == "select":
            if len(args) != 2:
                raise ModelEvalError("select expects 2 args")
            arr_v = self.eval_term(args[0], env, depth=depth + 1)
            if not isinstance(arr_v, ArrayVal):
                raise ModelEvalError(f"select expects Array, got {arr_v!r}")
            idx_v = self.eval_term(args[1], env, expected_sort=arr_v.index_sort, depth=depth + 1)
            check_sort_val(idx_v, arr_v.index_sort, ctx="select index")
            return arr_v.select(idx_v)

        if op == "store":
            if len(args) != 3:
                raise ModelEvalError("store expects 3 args")
            arr_v = self.eval_term(args[0], env, depth=depth + 1)
            if not isinstance(arr_v, ArrayVal):
                raise ModelEvalError(f"store expects Array, got {arr_v!r}")
            idx_v = self.eval_term(args[1], env, expected_sort=arr_v.index_sort, depth=depth + 1)
            val_v = self.eval_term(args[2], env, expected_sort=arr_v.elem_sort, depth=depth + 1)
            check_sort_val(idx_v, arr_v.index_sort, ctx="store index")
            check_sort_val(val_v, arr_v.elem_sort, ctx="store value")
            return arr_v.store(idx_v, val_v)

        if op in ("<", "<=", ">", ">="):
            if len(args) < 2:
                raise ModelEvalError(f"{op} expects >= 2 args")
            vals = [self.eval_term(a, env, expected_sort="Real", depth=depth + 1) for a in args]
            if not all(isinstance(v, Fraction) for v in vals):
                raise ModelEvalError(f"{op} expects Real/Int")
            for i in range(len(vals) - 1):
                a_v, b_v = vals[i], vals[i + 1]
                assert isinstance(a_v, Fraction) and isinstance(b_v, Fraction)
                if op == "<" and not (a_v < b_v):
                    return False
                elif op == "<=" and not (a_v <= b_v):
                    return False
                elif op == ">" and not (a_v > b_v):
                    return False
                elif op == ">=" and not (a_v >= b_v):
                    return False
            return True

        # Uninterpreted / defined function application
        if op in self.defs:
            fdef = self.defs[op]
            if len(args) != len(fdef.params):
                raise ModelEvalError(f"Function {op!r} arity mismatch: expected {len(fdef.params)}, got {len(args)}")
            eval_args = [
                self.eval_term(a, env, expected_sort=p_sort, depth=depth + 1)
                for a, (_, p_sort) in zip(args, fdef.params)
            ]
            call_env = {p_name: val for (p_name, _), val in zip(fdef.params, eval_args)}
            decl_ret = self.snapshot.decls[op][1] if op in self.snapshot.decls else fdef.ret_sort
            res = self.eval_term(fdef.body, call_env, expected_sort=decl_ret, depth=depth + 1)
            return check_sort_val(res, decl_ret, ctx=f"function {op}")

        raise ModelEvalError(f"Unknown operator or missing function in model: {op!r}")


def verify_model(snapshot: ScopeSnapshot, model_expr: SExpr) -> tuple[bool, str]:
    """Independently verify that model_expr satisfies every active assertion in snapshot."""
    try:
        defs, universe = parse_model_sexpr(model_expr)
        ev = ModelEvaluator(snapshot, defs, universe)
        for idx, assertion in enumerate(snapshot.assertions):
            res = ev.eval_term(assertion, {}, expected_sort="Bool")
            if res is not True:
                return False, f"Assertion #{idx + 1} evaluated to {res!r}"
        return True, "ok"
    except ModelEvalError as exc:
        return False, f"model_eval_error: {exc}"
    except Exception as exc:
        return False, f"model_exception: {exc}"


# ---------------------------------------------------------------------------
# Problem Runner & Scorer
# ---------------------------------------------------------------------------

def score_problem(
    bin_path: str,
    suite_root: Path,
    prob: dict[str, Any],
    timeout_s: float,
    input_mode: str,
) -> dict[str, Any]:
    smt_path = suite_root / prob["file"]
    smt_text = smt_path.read_text(encoding="utf-8")
    expected_verdicts: list[str] = prob["expected"]
    events = extract_events(smt_text, expected_verdicts)

    t0 = time.perf_counter()
    try:
        if input_mode == "stdin":
            proc = subprocess.run(
                [bin_path],
                input=smt_text,
                text=True,
                capture_output=True,
                timeout=timeout_s,
            )
        else:
            proc = subprocess.run(
                [bin_path, str(smt_path)],
                text=True,
                capture_output=True,
                timeout=timeout_s,
            )
    except subprocess.TimeoutExpired:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "id": prob["id"],
            "tier": prob["tier"],
            "status": "timeout",
            "unsound": False,
            "elapsed_ms": round(elapsed_ms, 2),
            "detail": f"exceeded {timeout_s*1000:.0f}ms",
        }
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "id": prob["id"],
            "tier": prob["tier"],
            "status": "error",
            "unsound": False,
            "elapsed_ms": round(elapsed_ms, 2),
            "detail": f"spawn_error: {exc}",
        }

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    if proc.returncode != 0:
        return {
            "id": prob["id"],
            "tier": prob["tier"],
            "status": "error",
            "unsound": False,
            "elapsed_ms": round(elapsed_ms, 2),
            "detail": f"exit_code={proc.returncode} stderr={proc.stderr.strip()[:200]}",
        }

    try:
        responses = parse_sexprs(proc.stdout)
    except ParseError as exc:
        return {
            "id": prob["id"],
            "tier": prob["tier"],
            "status": "error",
            "unsound": False,
            "elapsed_ms": round(elapsed_ms, 2),
            "detail": f"stdout_parse_error: {exc}",
        }

    # Walk responses aligned with expected events
    r_idx = 0
    saw_unknown = False
    for ev_idx, ev in enumerate(events):
        if r_idx >= len(responses):
            return {
                "id": prob["id"],
                "tier": prob["tier"],
                "status": "unknown" if saw_unknown else "error",
                "unsound": False,
                "elapsed_ms": round(elapsed_ms, 2),
                "detail": f"missing response for event #{ev_idx+1} ({ev.kind})",
            }
        resp = responses[r_idx]
        r_idx += 1

        if ev.kind == "check-sat":
            if not isinstance(resp, Sym):
                return {
                    "id": prob["id"],
                    "tier": prob["tier"],
                    "status": "error",
                    "unsound": False,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "detail": f"non-symbol check-sat response: {resp!r}",
                }
            got = resp.name
            if got == "unknown":
                saw_unknown = True
                # If the next event is get-model, solver may omit or emit error; stop here as unknown
                return {
                    "id": prob["id"],
                    "tier": prob["tier"],
                    "status": "unknown",
                    "unsound": False,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "detail": f"check-sat #{ev_idx+1} returned unknown",
                }
            if got not in ("sat", "unsat"):
                return {
                    "id": prob["id"],
                    "tier": prob["tier"],
                    "status": "error",
                    "unsound": False,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "detail": f"invalid check-sat token: {got!r}",
                }
            if got != ev.verdict:
                return {
                    "id": prob["id"],
                    "tier": prob["tier"],
                    "status": "unsound",
                    "unsound": True,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "detail": f"check-sat mismatch: expected {ev.verdict}, got {got}",
                }
        elif ev.kind == "get-model":
            assert ev.snapshot is not None
            ok, msg = verify_model(ev.snapshot, resp)
            if not ok:
                return {
                    "id": prob["id"],
                    "tier": prob["tier"],
                    "status": "unsound",
                    "unsound": True,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "detail": f"invalid model at event #{ev_idx+1}: {msg}",
                }

    return {
        "id": prob["id"],
        "tier": prob["tier"],
        "status": "pass",
        "unsound": False,
        "elapsed_ms": round(elapsed_ms, 2),
        "detail": "ok",
    }


def write_markdown(md_path: Path, summary: dict[str, Any], tier_rows: list[dict[str, Any]], failures: list[dict[str, Any]]) -> None:
    lines = [
        "# SMT-LIB2 `QF_UFLRA` Benchmark Score Report",
        "",
        f"- **Binary:** `{summary['bin']}`",
        f"- **Score:** **{summary['passed']}/{summary['total']} ({summary['pct']:.1f}%)**",
        f"- **Unsound:** **{summary['unsound']}**",
        f"- **Unknown:** {summary['unknown']} | **Timeout:** {summary['timeout']} | **Error:** {summary['error']}",
        f"- **Wall time:** {summary['elapsed_s']:.2f}s (per-problem cap: {summary['timeout_ms']}ms, workers: {summary['workers']})",
        "",
        "## Per-Tier Breakdown",
        "",
        "| Tier | Passed | Total | Pass % | Unsound | Unknown | Timeout | Error |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in tier_rows:
        pct = (100.0 * r["pass"] / r["total"]) if r["total"] else 0.0
        lines.append(
            f"| {r['tier']} | {r['pass']} | {r['total']} | {pct:.1f}% | {r['unsound']} | {r['unknown']} | {r['timeout']} | {r['error']} |"
        )

    if failures:
        lines.extend(["", "## Sample Failures (up to 30)", "", "| Problem | Tier | Status | Detail |", "| --- | --- | --- | --- |"])
        for f in failures[:30]:
            detail = str(f["detail"]).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{f['id']}` | {f['tier']} | `{f['status']}` | {detail} |")

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Score an SMT-LIB2 QF_UFLRA solver binary.")
    ap.add_argument("--bin", required=True, help="Path to solver binary or wrapper script")
    ap.add_argument("--suite", default=str(DEFAULT_SUITE), help="Path to suite.json")
    ap.add_argument("--json-out", default=None, help="Optional path to write JSON report")
    ap.add_argument("--md-out", default=None, help="Optional path to write Markdown report")
    ap.add_argument("--timeout-ms", type=int, default=500, help="Hard per-problem timeout in ms (default: 500)")
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4), help="Parallel worker count")
    ap.add_argument("--input-mode", choices=["file", "stdin"], default="file", help="How to feed .smt2 to binary")
    args = ap.parse_args()

    bin_path = os.path.abspath(args.bin)
    if not os.path.isfile(bin_path) or not os.access(bin_path, os.X_OK):
        print(f"ERROR: binary not found or not executable: {bin_path}", file=sys.stderr)
        return 2

    suite_path = Path(args.suite).resolve()
    suite_data = json.loads(suite_path.read_text(encoding="utf-8"))
    problems: list[dict[str, Any]] = suite_data["problems"]
    suite_root = suite_path.parent
    timeout_s = args.timeout_ms / 1000.0

    t0 = time.perf_counter()
    results_by_id: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {
            pool.submit(score_problem, bin_path, suite_root, p, timeout_s, args.input_mode): p["id"]
            for p in problems
        }
        for fut in as_completed(futs):
            res = fut.result()
            results_by_id[res["id"]] = res

    elapsed_s = time.perf_counter() - t0
    ordered_results = [results_by_id[p["id"]] for p in problems]

    counts = {"pass": 0, "unsound": 0, "unknown": 0, "timeout": 0, "error": 0}
    tier_map: dict[str, dict[str, Any]] = {}
    for res in ordered_results:
        st = res["status"]
        counts[st] = counts.get(st, 0) + 1
        t = tier_map.setdefault(
            res["tier"],
            {"tier": res["tier"], "total": 0, "pass": 0, "unsound": 0, "unknown": 0, "timeout": 0, "error": 0},
        )
        t["total"] += 1
        t[st] += 1

    total = len(ordered_results)
    passed = counts["pass"]
    pct = (100.0 * passed / total) if total else 0.0
    tier_rows = [tier_map[k] for k in sorted(tier_map)]
    failures = [r for r in ordered_results if r["status"] != "pass"]

    summary = {
        "bin": bin_path,
        "suite": str(suite_path),
        "total": total,
        "passed": passed,
        "pct": round(pct, 2),
        "unsound": counts["unsound"],
        "unknown": counts["unknown"],
        "timeout": counts["timeout"],
        "error": counts["error"],
        "elapsed_s": round(elapsed_s, 3),
        "timeout_ms": args.timeout_ms,
        "workers": args.workers,
        "input_mode": args.input_mode,
    }

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(
            json.dumps({"summary": summary, "tiers": tier_rows, "results": ordered_results}, indent=2) + "\n",
            encoding="utf-8",
        )

    if args.md_out:
        write_markdown(Path(args.md_out), summary, tier_rows, failures)

    print(
        f"SMT_SCORE passed={passed}/{total} ({pct:.1f}%) "
        f"unsound={counts['unsound']} timeout={counts['timeout']} "
        f"error={counts['error']} unknown={counts['unknown']} "
        f"elapsed={elapsed_s:.2f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
