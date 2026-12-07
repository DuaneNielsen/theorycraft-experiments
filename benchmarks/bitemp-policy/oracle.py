#!/usr/bin/env python3
"""BITEMP-POLICY provably exact brute-force elementary-interval oracle & proof validator."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from typing import Any

PRED_RE = re.compile(r"^[a-z][a-z0-9_]*$")
VAR_RE = re.compile(r"^\?[a-zA-Z_][a-zA-Z0-9_]*$")


def is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_var(s: Any) -> bool:
    return isinstance(s, str) and s.startswith("?")


def valid_term(s: Any) -> bool:
    if not isinstance(s, str):
        return False
    return bool(VAR_RE.match(s)) if s.startswith("?") else True


def valid_const(s: Any) -> bool:
    return isinstance(s, str) and not s.startswith("?")


@dataclass
class IntervalRec:
    valid_from: int
    valid_to: int | None
    tx_from: int
    tx_to: int | None = None

    def alive_at(self, tx_t: int) -> bool:
        return self.tx_from <= tx_t and (self.tx_to is None or tx_t < self.tx_to)

    def covers_point(self, t: int) -> bool:
        return self.valid_from <= t and (self.valid_to is None or t < self.valid_to)


@dataclass
class Literal:
    pred: str
    args: tuple[str, ...]
    neg: bool = False


@dataclass
class Rule:
    id: str
    kind: str  # "derive" | "policy"
    body: list[Literal]
    head_pred: str = ""
    head_args: tuple[str, ...] = ()
    effect: str = ""
    priority: int = 0
    head_target: tuple[str, str, str] = ("", "", "")
    intervals: list[IntervalRec] = field(default_factory=list)

    def head_vars(self) -> set[str]:
        terms = self.head_args if self.kind == "derive" else self.head_target
        return {t for t in terms if is_var(t)}

    def all_vars(self) -> set[str]:
        vs = self.head_vars()
        for lit in self.body:
            vs.update(t for t in lit.args if is_var(t))
        return vs

    def specificity(self) -> tuple[int, int]:
        head_consts = sum(1 for t in self.head_target if not is_var(t))
        return (head_consts, len(self.body))

    def is_live(self) -> bool:
        return any(rec.tx_to is None for rec in self.intervals)

    def active_at(self, t: int, tx_t: int) -> bool:
        return any(rec.alive_at(tx_t) and rec.covers_point(t) for rec in self.intervals)


def _retract_intervals(recs: list[IntervalRec], vf: int, vt: int | None, tx: int) -> None:
    additions: list[IntervalRec] = []
    for rec in recs:
        if rec.tx_to is not None:
            continue
        # Check overlap between [rec.valid_from, rec.valid_to) and [vf, vt)
        if vt is not None and rec.valid_from >= vt:
            continue
        if rec.valid_to is not None and vf >= rec.valid_to:
            continue
        rec.tx_to = tx
        if rec.valid_from < vf:
            additions.append(IntervalRec(rec.valid_from, vf, tx, None))
        if vt is not None and (rec.valid_to is None or vt < rec.valid_to):
            additions.append(IntervalRec(vt, rec.valid_to, tx, None))
    recs.extend(additions)


def _match_body(body: list[Literal], facts: set[tuple[str, tuple[str, ...]]], init_env: dict[str, str] | None = None) -> list[dict[str, str]]:
    pos_lits = [l for l in body if not l.neg]
    neg_lits = [l for l in body if l.neg]
    by_pred: dict[str, list[tuple[str, ...]]] = {}
    for p, a in facts:
        by_pred.setdefault(p, []).append(a)
    results: list[dict[str, str]] = []

    def backtrack(idx: int, env: dict[str, str]) -> None:
        if idx == len(pos_lits):
            for nl in neg_lits:
                inst = tuple(env[a] if is_var(a) else a for a in nl.args)
                if (nl.pred, inst) in facts:
                    return
            results.append(dict(env))
            return
        lit = pos_lits[idx]
        arity = len(lit.args)
        for cand in by_pred.get(lit.pred, ()):
            if len(cand) != arity:
                continue
            added: list[str] = []
            ok = True
            for term, val in zip(lit.args, cand):
                if is_var(term):
                    if term in env:
                        if env[term] != val:
                            ok = False
                            break
                    else:
                        env[term] = val
                        added.append(term)
                elif term != val:
                    ok = False
                    break
            if ok:
                backtrack(idx + 1, env)
            for k in added:
                del env[k]

    backtrack(0, dict(init_env) if init_env else {})
    return results


def _err(code: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error": code, "message": msg}


class BitempEngine:
    def __init__(self) -> None:
        self.tx: int = 0
        self.facts: dict[tuple[str, tuple[str, ...]], list[IntervalRec]] = {}
        self.rules: dict[str, Rule] = {}

    def _check_interval(self, vf: Any, vt: Any) -> dict[str, Any] | None:
        if not is_int(vf) or (vt is not None and not is_int(vt)):
            return _err("INVALID_REQUEST", "valid_from must be int and valid_to must be int or null")
        if vt is not None and vt <= vf:
            return _err("INVALID_INTERVAL", "valid_to must be strictly greater than valid_from")
        return None

    def _is_stratifiable(self, extra_rule: Rule | None = None) -> bool:
        rules = [r for r in self.rules.values() if r.kind == "derive" and r.is_live()]
        if extra_rule is not None and extra_rule.kind == "derive":
            rules.append(extra_rule)
        adj: dict[str, set[str]] = {}
        neg_edges: list[tuple[str, str]] = []
        for r in rules:
            h = r.head_pred
            adj.setdefault(h, set())
            for lit in r.body:
                adj[h].add(lit.pred)
                if lit.neg:
                    neg_edges.append((h, lit.pred))
        for u, v in neg_edges:
            # Negative cycle exists iff u is reachable from v
            seen: set[str] = set()
            stack = [v]
            while stack:
                cur = stack.pop()
                if cur == u:
                    return False
                if cur in seen:
                    continue
                seen.add(cur)
                stack.extend(adj.get(cur, ()))
        return True

    def _compute_strata(self, derive_rules: list[Rule]) -> dict[str, int]:
        strata: dict[str, int] = {}
        for r in derive_rules:
            strata.setdefault(r.head_pred, 0)
            for lit in r.body:
                strata.setdefault(lit.pred, 0)
        changed = True
        while changed:
            changed = False
            for r in derive_rules:
                h = r.head_pred
                for lit in r.body:
                    req = strata[lit.pred] + (1 if lit.neg else 0)
                    if strata[h] < req:
                        strata[h] = req
                        changed = True
        return strata

    def _endpoints_in(self, q_from: int, q_to: int | None, tx_t: int) -> list[int | None]:
        pts: set[int] = set()
        for recs in self.facts.values():
            for rec in recs:
                if rec.alive_at(tx_t):
                    for p in (rec.valid_from, rec.valid_to):
                        if p is not None and p > q_from and (q_to is None or p < q_to):
                            pts.add(p)
        for r in self.rules.values():
            for rec in r.intervals:
                if rec.alive_at(tx_t):
                    for p in (rec.valid_from, rec.valid_to):
                        if p is not None and p > q_from and (q_to is None or p < q_to):
                            pts.add(p)
        return [q_from, *sorted(pts), q_to]

    def eval_point_full(
        self, subject: str, action: str, resource: str, valid_t: int, tx_t: int
    ) -> dict[str, Any]:
        base_facts: set[tuple[str, tuple[str, ...]]] = set()
        for key, recs in self.facts.items():
            if any(rec.alive_at(tx_t) and rec.covers_point(valid_t) for rec in recs):
                base_facts.add(key)

        active_derive = [r for r in self.rules.values() if r.kind == "derive" and r.active_at(valid_t, tx_t)]
        active_policy = [r for r in self.rules.values() if r.kind == "policy" and r.active_at(valid_t, tx_t)]

        facts = set(base_facts)
        min_depth: dict[tuple[str, tuple[str, ...]], int] = {f: 0 for f in base_facts}
        best_deriv: dict[tuple[str, tuple[str, ...]], tuple[Rule, dict[str, str]]] = {}

        strata = self._compute_strata(active_derive)
        max_s = max(strata.values(), default=-1)
        for s in range(max_s + 1):
            s_rules = [r for r in active_derive if strata[r.head_pred] == s]
            if not s_rules:
                continue
            changed = True
            while changed:
                changed = False
                for r in s_rules:
                    for env in _match_body(r.body, facts):
                        h_args = tuple(env[a] if is_var(a) else a for a in r.head_args)
                        hf = (r.head_pred, h_args)
                        d = 1 + max(
                            (min_depth[(l.pred, tuple(env[a] if is_var(a) else a for a in l.args))] for l in r.body if not l.neg),
                            default=0,
                        )
                        if hf not in facts:
                            facts.add(hf)
                            min_depth[hf] = d
                            best_deriv[hf] = (r, env)
                            changed = True
                        elif hf not in base_facts and d < min_depth[hf]:
                            min_depth[hf] = d
                            best_deriv[hf] = (r, env)
                            changed = True

        target = (subject, action, resource)
        firing: list[tuple[Rule, dict[str, str]]] = []
        for r in active_policy:
            init_env: dict[str, str] = {}
            ok = True
            for term, val in zip(r.head_target, target):
                if is_var(term):
                    if term in init_env and init_env[term] != val:
                        ok = False
                        break
                    init_env[term] = val
                elif term != val:
                    ok = False
                    break
            if not ok:
                continue
            envs = _match_body(r.body, facts, init_env)
            if envs:
                firing.append((r, envs[0]))

        if not firing:
            decision = "DEFAULT_DENY"
            winning_rules: list[str] = []
            overridden_rules: list[str] = []
            winner_pair = None
        else:
            max_rank = max((r.priority, r.specificity()) for r, _ in firing)
            top = [(r, env) for r, env in firing if (r.priority, r.specificity()) == max_rank]
            top_denies = [(r, env) for r, env in top if r.effect == "DENY"]
            if top_denies:
                decision = "DENY"
                top_denies.sort(key=lambda x: x[0].id)
                winning_rules = [r.id for r, _ in top_denies]
                winner_pair = top_denies[0]
            else:
                decision = "ALLOW"
                top.sort(key=lambda x: x[0].id)
                winning_rules = [r.id for r, _ in top]
                winner_pair = top[0]
            opp = "ALLOW" if decision == "DENY" else "DENY"
            overridden_rules = sorted({r.id for r, _ in firing if r.effect == opp})

        return {
            "decision": decision,
            "winning_rules": winning_rules,
            "overridden_rules": overridden_rules,
            "winner_pair": winner_pair,
            "base_facts": base_facts,
            "all_facts": facts,
            "min_depth": min_depth,
            "best_deriv": best_deriv,
            "active_derive": {r.id: r for r in active_derive},
            "active_policy": {r.id: r for r in active_policy},
        }

    def _build_proof_node(
        self,
        fact: tuple[str, tuple[str, ...]],
        ev: dict[str, Any],
    ) -> dict[str, Any]:
        pred, args = fact
        if fact in ev["base_facts"]:
            return {"kind": "base_fact", "pred": pred, "args": list(args)}
        r, env = ev["best_deriv"][fact]
        premises = []
        for lit in r.body:
            inst_args = tuple(env[a] if is_var(a) else a for a in lit.args)
            if lit.neg:
                premises.append({"kind": "negated_fact", "pred": lit.pred, "args": list(inst_args)})
            else:
                premises.append(self._build_proof_node((lit.pred, inst_args), ev))
        return {
            "kind": "derived_fact",
            "pred": pred,
            "args": list(args),
            "rule_id": r.id,
            "bindings": {k: env[k] for k in sorted(r.all_vars())},
            "premises": premises,
        }

    def handle(self, req: Any) -> dict[str, Any]:
        if not isinstance(req, dict):
            return _err("INVALID_JSON", "request must be a JSON object")
        op = req.get("op")
        if op == "ASSERT_FACT":
            return self._op_fact(req, retract=False)
        if op == "RETRACT_FACT":
            return self._op_fact(req, retract=True)
        if op == "ADD_RULE":
            return self._op_add_rule(req)
        if op == "REVOKE_RULE":
            return self._op_revoke_rule(req)
        if op == "QUERY_AT":
            return self._op_query_at(req)
        if op == "EXPLAIN":
            return self._op_explain(req)
        if op == "DIFF":
            return self._op_diff(req)
        return _err("UNKNOWN_OP", f"unknown op: {op!r}")

    def _op_fact(self, req: dict[str, Any], retract: bool) -> dict[str, Any]:
        pred = req.get("pred")
        args = req.get("args")
        if not isinstance(pred, str) or not PRED_RE.match(pred):
            return _err("INVALID_REQUEST", "invalid predicate name")
        if not isinstance(args, list) or not all(valid_const(a) for a in args):
            return _err("INVALID_REQUEST", "args must be a list of constant strings")
        if "valid_from" not in req or "valid_to" not in req:
            return _err("INVALID_REQUEST", "valid_from and valid_to are required")
        vf, vt = req["valid_from"], req["valid_to"]
        err = self._check_interval(vf, vt)
        if err:
            return err
        self.tx += 1
        key = (pred, tuple(args))
        recs = self.facts.setdefault(key, [])
        if retract:
            _retract_intervals(recs, vf, vt, self.tx)
        else:
            recs.append(IntervalRec(vf, vt, self.tx, None))
        return {"ok": True, "tx": self.tx}

    def _parse_body(self, raw: Any) -> tuple[list[Literal] | None, dict[str, Any] | None]:
        if not isinstance(raw, list):
            return None, _err("INVALID_REQUEST", "body must be a list")
        lits: list[Literal] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err("INVALID_REQUEST", "body literal must be an object")
            pred = item.get("pred")
            args = item.get("args")
            neg = item.get("neg", False)
            if not isinstance(pred, str) or not PRED_RE.match(pred):
                return None, _err("INVALID_REQUEST", "invalid literal predicate")
            if not isinstance(args, list) or not all(valid_term(a) for a in args):
                return None, _err("INVALID_REQUEST", "invalid literal args")
            if not isinstance(neg, bool):
                return None, _err("INVALID_REQUEST", "neg must be boolean")
            lits.append(Literal(pred, tuple(args), neg))
        return lits, None

    def _op_add_rule(self, req: dict[str, Any]) -> dict[str, Any]:
        rid = req.get("id")
        kind = req.get("kind")
        if not isinstance(rid, str) or not rid:
            return _err("INVALID_REQUEST", "rule id must be non-empty string")
        if rid in self.rules:
            return _err("DUPLICATE_RULE_ID", f"rule id already exists: {rid}")
        if "valid_from" not in req or "valid_to" not in req:
            return _err("INVALID_REQUEST", "valid_from and valid_to are required")
        vf, vt = req["valid_from"], req["valid_to"]
        err = self._check_interval(vf, vt)
        if err:
            return err
        body, err = self._parse_body(req.get("body"))
        if err or body is None:
            return err or _err("INVALID_REQUEST", "invalid body")

        head = req.get("head")
        if not isinstance(head, dict):
            return _err("INVALID_REQUEST", "head must be an object")

        if kind == "derive":
            hp = head.get("pred")
            ha = head.get("args")
            if not isinstance(hp, str) or not PRED_RE.match(hp):
                return _err("INVALID_REQUEST", "invalid head predicate")
            if not isinstance(ha, list) or not all(valid_term(a) for a in ha):
                return _err("INVALID_REQUEST", "invalid head args")
            rule = Rule(id=rid, kind="derive", body=body, head_pred=hp, head_args=tuple(ha))
        elif kind == "policy":
            eff = req.get("effect")
            prio = req.get("priority")
            if eff not in ("ALLOW", "DENY") or not is_int(prio):
                return _err("INVALID_REQUEST", "invalid policy effect or priority")
            s, a, res = head.get("subject"), head.get("action"), head.get("resource")
            if not (valid_term(s) and valid_term(a) and valid_term(res)):
                return _err("INVALID_REQUEST", "invalid policy head terms")
            rule = Rule(id=rid, kind="policy", body=body, effect=eff, priority=prio, head_target=(s, a, res))
        else:
            return _err("INVALID_REQUEST", "kind must be 'derive' or 'policy'")

        pos_vars = {t for l in body if not l.neg for t in l.args if is_var(t)}
        neg_vars = {t for l in body if l.neg for t in l.args if is_var(t)}
        if not (rule.head_vars() <= pos_vars and neg_vars <= pos_vars):
            return _err("UNSAFE_RULE", "rule is not range-restricted")

        if kind == "derive" and not self._is_stratifiable(rule):
            return _err("UNSTRATIFIABLE_RULE", "rule creates a negative dependency cycle")

        self.tx += 1
        rule.intervals.append(IntervalRec(vf, vt, self.tx, None))
        self.rules[rid] = rule
        return {"ok": True, "tx": self.tx}

    def _op_revoke_rule(self, req: dict[str, Any]) -> dict[str, Any]:
        rid = req.get("id")
        if not isinstance(rid, str) or not rid:
            return _err("INVALID_REQUEST", "rule id must be non-empty string")
        if rid not in self.rules:
            return _err("UNKNOWN_RULE_ID", f"unknown rule id: {rid}")
        has_vf = "valid_from" in req
        has_vt = "valid_to" in req
        if has_vf != has_vt:
            return _err("INVALID_REQUEST", "valid_from and valid_to must both be provided or both omitted")
        rule = self.rules[rid]
        if has_vf:
            vf, vt = req["valid_from"], req["valid_to"]
            err = self._check_interval(vf, vt)
            if err:
                return err
            self.tx += 1
            _retract_intervals(rule.intervals, vf, vt, self.tx)
        else:
            self.tx += 1
            for rec in rule.intervals:
                if rec.tx_to is None:
                    rec.tx_to = self.tx
        return {"ok": True, "tx": self.tx}

    def _parse_target(self, req: dict[str, Any]) -> tuple[tuple[str, str, str] | None, dict[str, Any] | None]:
        s, a, r = req.get("subject"), req.get("action"), req.get("resource")
        if not (valid_const(s) and valid_const(a) and valid_const(r)):
            return None, _err("INVALID_REQUEST", "subject, action, resource must be constant strings")
        return (s, a, r), None

    def _parse_time_mode(self, req: dict[str, Any]) -> tuple[str | None, Any, dict[str, Any] | None]:
        has_pt = "valid_t" in req
        has_win = "valid_from" in req or "valid_to" in req
        if has_pt == has_win:
            return None, None, _err("INVALID_REQUEST", "provide either valid_t or both valid_from and valid_to")
        if has_pt:
            vt = req["valid_t"]
            if not is_int(vt):
                return None, None, _err("INVALID_REQUEST", "valid_t must be int")
            return "point", vt, None
        if "valid_from" not in req or "valid_to" not in req:
            return None, None, _err("INVALID_REQUEST", "both valid_from and valid_to are required")
        vf, vt = req["valid_from"], req["valid_to"]
        err = self._check_interval(vf, vt)
        if err:
            return None, None, err
        return "window", (vf, vt), None

    def _op_query_at(self, req: dict[str, Any]) -> dict[str, Any]:
        target, err = self._parse_target(req)
        if err or target is None:
            return err or _err("INVALID_REQUEST", "invalid target")
        tx_t = req.get("tx_t")
        if not is_int(tx_t):
            return _err("INVALID_REQUEST", "tx_t must be int")
        if tx_t < 0:
            return _err("INVALID_INTERVAL", "tx_t must be >= 0")
        mode, tval, err = self._parse_time_mode(req)
        if err:
            return err
        s, a, r = target
        if mode == "point":
            ev = self.eval_point_full(s, a, r, tval, tx_t)
            return {"ok": True, "decision": ev["decision"], "winning_rules": ev["winning_rules"]}
        qf, qt = tval
        pts = self._endpoints_in(qf, qt, tx_t)
        segments: list[dict[str, Any]] = []
        for i in range(len(pts) - 1):
            a_pt, b_pt = pts[i], pts[i + 1]
            ev = self.eval_point_full(s, a, r, a_pt, tx_t)
            dec, wr = ev["decision"], ev["winning_rules"]
            if segments and segments[-1]["decision"] == dec and segments[-1]["winning_rules"] == wr:
                segments[-1]["valid_to"] = b_pt
            else:
                segments.append({"valid_from": a_pt, "valid_to": b_pt, "decision": dec, "winning_rules": wr})
        return {"ok": True, "segments": segments}

    def _op_explain(self, req: dict[str, Any]) -> dict[str, Any]:
        target, err = self._parse_target(req)
        if err or target is None:
            return err or _err("INVALID_REQUEST", "invalid target")
        vt = req.get("valid_t")
        tx_t = req.get("tx_t")
        if not is_int(vt) or not is_int(tx_t):
            return _err("INVALID_REQUEST", "valid_t and tx_t must be int")
        if tx_t < 0:
            return _err("INVALID_INTERVAL", "tx_t must be >= 0")
        s, a, r = target
        ev = self.eval_point_full(s, a, r, vt, tx_t)
        if ev["decision"] == "DEFAULT_DENY":
            proof: dict[str, Any] = {"kind": "default_deny"}
        else:
            win_rule, env = ev["winner_pair"]
            premises = []
            for lit in win_rule.body:
                inst_args = tuple(env[arg] if is_var(arg) else arg for arg in lit.args)
                if lit.neg:
                    premises.append({"kind": "negated_fact", "pred": lit.pred, "args": list(inst_args)})
                else:
                    premises.append(self._build_proof_node((lit.pred, inst_args), ev))
            proof = {
                "kind": "policy_rule",
                "rule_id": win_rule.id,
                "effect": win_rule.effect,
                "priority": win_rule.priority,
                "specificity": list(win_rule.specificity()),
                "bindings": {k: env[k] for k in sorted(win_rule.all_vars())},
                "premises": premises,
                "overridden_rules": ev["overridden_rules"],
            }
        return {
            "ok": True,
            "decision": ev["decision"],
            "winning_rules": ev["winning_rules"],
            "proof": proof,
        }

    def _op_diff(self, req: dict[str, Any]) -> dict[str, Any]:
        target, err = self._parse_target(req)
        if err or target is None:
            return err or _err("INVALID_REQUEST", "invalid target")
        tx1, tx2 = req.get("tx1"), req.get("tx2")
        if not is_int(tx1) or not is_int(tx2):
            return _err("INVALID_REQUEST", "tx1 and tx2 must be int")
        if tx1 < 0 or tx2 < 0:
            return _err("INVALID_INTERVAL", "tx1 and tx2 must be >= 0")
        mode, tval, err = self._parse_time_mode(req)
        if err:
            return err
        s, a, r = target
        if mode == "point":
            e1 = self.eval_point_full(s, a, r, tval, tx1)
            e2 = self.eval_point_full(s, a, r, tval, tx2)
            b = {"decision": e1["decision"], "winning_rules": e1["winning_rules"]}
            af = {"decision": e2["decision"], "winning_rules": e2["winning_rules"]}
            return {"ok": True, "changed": b != af, "before": b, "after": af}
        qf, qt = tval
        p1 = self._endpoints_in(qf, qt, tx1)
        p2 = self._endpoints_in(qf, qt, tx2)
        mids = sorted({p for p in (*p1[1:-1], *p2[1:-1]) if p is not None})
        pts = [qf, *mids, qt]
        changes: list[dict[str, Any]] = []
        for i in range(len(pts) - 1):
            a_pt, b_pt = pts[i], pts[i + 1]
            e1 = self.eval_point_full(s, a, r, a_pt, tx1)
            e2 = self.eval_point_full(s, a, r, a_pt, tx2)
            bef = {"decision": e1["decision"], "winning_rules": e1["winning_rules"]}
            aft = {"decision": e2["decision"], "winning_rules": e2["winning_rules"]}
            if bef == aft:
                continue
            if changes and changes[-1]["valid_to"] == a_pt and changes[-1]["before"] == bef and changes[-1]["after"] == aft:
                changes[-1]["valid_to"] = b_pt
            else:
                changes.append({"valid_from": a_pt, "valid_to": b_pt, "before": bef, "after": aft})
        return {"ok": True, "changes": changes}


# ---------------------------------------------------------------------------
# Independent Minimal-Proof Validator (accepts ANY valid minimal proof tree)
# ---------------------------------------------------------------------------

def validate_explain_proof(
    engine: BitempEngine, req: dict[str, Any], resp: Any
) -> tuple[bool, str]:
    if not isinstance(resp, dict) or resp.get("ok") is not True:
        return False, f"expected ok=true response, got {resp!r}"
    s, a, res = req["subject"], req["action"], req["resource"]
    vt, tx_t = req["valid_t"], req["tx_t"]
    ev = engine.eval_point_full(s, a, res, vt, tx_t)

    if resp.get("decision") != ev["decision"]:
        return False, f"decision mismatch: got {resp.get('decision')!r}, expected {ev['decision']!r}"
    if resp.get("winning_rules") != ev["winning_rules"]:
        return False, f"winning_rules mismatch: got {resp.get('winning_rules')!r}, expected {ev['winning_rules']!r}"

    proof = resp.get("proof")
    if not isinstance(proof, dict):
        return False, "proof must be an object"

    if ev["decision"] == "DEFAULT_DENY":
        if proof != {"kind": "default_deny"}:
            return False, f"expected default_deny proof, got {proof!r}"
        return True, "ok"

    if proof.get("kind") != "policy_rule":
        return False, f"expected policy_rule proof, got kind={proof.get('kind')!r}"
    rid = proof.get("rule_id")
    if rid not in ev["winning_rules"] or rid not in ev["active_policy"]:
        return False, f"rule_id {rid!r} is not an active winning rule ({ev['winning_rules']!r})"
    rule = ev["active_policy"][rid]
    if proof.get("effect") != rule.effect:
        return False, "proof effect mismatch"
    if proof.get("priority") != rule.priority or isinstance(proof.get("priority"), bool):
        return False, "proof priority mismatch"
    if proof.get("specificity") != list(rule.specificity()):
        return False, f"proof specificity mismatch: got {proof.get('specificity')!r}, expected {list(rule.specificity())!r}"
    if proof.get("overridden_rules") != ev["overridden_rules"]:
        return False, f"overridden_rules mismatch: got {proof.get('overridden_rules')!r}, expected {ev['overridden_rules']!r}"

    bindings = proof.get("bindings")
    if not isinstance(bindings, dict) or set(bindings.keys()) != rule.all_vars():
        return False, f"policy bindings keys mismatch: expected {sorted(rule.all_vars())}"
    if not all(valid_const(v) for v in bindings.values()):
        return False, "policy bindings values must be constant strings"
    inst_head = tuple(bindings[t] if is_var(t) else t for t in rule.head_target)
    if inst_head != (s, a, res):
        return False, f"policy head instantiation {inst_head!r} != {(s, a, res)!r}"

    premises = proof.get("premises")
    if not isinstance(premises, list) or len(premises) != len(rule.body):
        return False, f"policy premises length mismatch: expected {len(rule.body)}"

    for lit, node in zip(rule.body, premises):
        ok, msg, _ = _check_premise(lit, bindings, node, ev, frozenset())
        if not ok:
            return False, msg
    return True, "ok"


def _check_premise(
    lit: Literal,
    env: dict[str, str],
    node: Any,
    ev: dict[str, Any],
    ancestors: frozenset[tuple[str, tuple[str, ...]]],
) -> tuple[bool, str, int]:
    if not isinstance(node, dict):
        return False, "premise node must be an object", -1
    inst_args = tuple(env[a] if is_var(a) else a for a in lit.args)
    fact = (lit.pred, inst_args)
    kind = node.get("kind")

    if lit.neg:
        if node != {"kind": "negated_fact", "pred": lit.pred, "args": list(inst_args)}:
            return False, f"invalid negated_fact node for {fact!r}: {node!r}", -1
        if fact in ev["all_facts"]:
            return False, f"unsound negated_fact: {fact!r} is derivable", -1
        return True, "ok", 0

    if fact not in ev["all_facts"]:
        return False, f"unsound positive premise: {fact!r} is not derivable", -1

    if kind == "base_fact":
        if node != {"kind": "base_fact", "pred": lit.pred, "args": list(inst_args)}:
            return False, f"malformed base_fact node: {node!r}", -1
        if fact not in ev["base_facts"]:
            return False, f"unsound base_fact: {fact!r} is not an active base fact", -1
        return True, "ok", 0

    if kind == "derived_fact":
        if node.get("pred") != lit.pred or node.get("args") != list(inst_args):
            return False, f"derived_fact pred/args mismatch for {fact!r}", -1
        if fact in ev["base_facts"]:
            return False, f"non-minimal proof: {fact!r} is a base fact but justified as derived_fact", -1
        if fact in ancestors:
            return False, f"non-minimal proof: cycle detected on {fact!r}", -1
        rid = node.get("rule_id")
        if rid not in ev["active_derive"]:
            return False, f"derived_fact rule_id {rid!r} is not an active derive rule", -1
        drule = ev["active_derive"][rid]
        dbind = node.get("bindings")
        if not isinstance(dbind, dict) or set(dbind.keys()) != drule.all_vars():
            return False, f"derive rule {rid!r} bindings keys mismatch", -1
        if not all(valid_const(v) for v in dbind.values()):
            return False, f"derive rule {rid!r} bindings must map to constants", -1
        inst_h = (drule.head_pred, tuple(dbind[a] if is_var(a) else a for a in drule.head_args))
        if inst_h != fact:
            return False, f"derive rule {rid!r} head {inst_h!r} != {fact!r}", -1
        dprem = node.get("premises")
        if not isinstance(dprem, list) or len(dprem) != len(drule.body):
            return False, f"derive rule {rid!r} premises length mismatch", -1
        next_anc = ancestors | {fact}
        child_depths: list[int] = []
        for dlit, dnode in zip(drule.body, dprem):
            ok, msg, cd = _check_premise(dlit, dbind, dnode, ev, next_anc)
            if not ok:
                return False, msg, -1
            child_depths.append(cd)
        depth = 1 + max(child_depths, default=0)
        if depth != ev["min_depth"][fact]:
            return False, f"non-minimal depth for {fact!r}: got {depth}, min is {ev['min_depth'][fact]}", -1
        return True, "ok", depth

    return False, f"unexpected premise kind {kind!r}", -1


def main() -> None:
    engine = BitempEngine()
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            req = json.loads(stripped)
        except json.JSONDecodeError as exc:
            resp = _err("INVALID_JSON", str(exc))
        else:
            resp = engine.handle(req)
        sys.stdout.write(json.dumps(resp, separators=(",", ":")) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
