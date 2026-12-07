// bitemp-policy — Rehearsal Behavioral Specification (TH-104 arm)
//
// Authored ONLY from benchmarks/bitemp-policy/spec.md (no oracle / suite / scorer inspected).
// The deliverable is a single-binary Rust CLI, dist/bitemp-policy, speaking NDJSON over stdin/stdout.
// This simulation models that CLI as a world: a bitemporal store (facts + rules with
// valid-time x tx-time rectangles), a transaction clock, and the commands ASSERT_FACT, RETRACT_FACT,
// ADD_RULE, REVOKE_RULE, QUERY_AT, DIFF, EXPLAIN. Tools are the CLI's observable behaviour only.
//
// Run: node ~/monorepo/projects/rehearsal/bin/rehearsal.mjs check <this-file>
//
// ATOM COVERAGE (atoms.json A001..A115 -> requirement; every atom listed once)
//   REQ-PROTOCOL   A001-A008
//   REQ-TIME       A009-A022
//   REQ-FACTS      A023-A032
//   REQ-RULE-LIFE  A033-A039
//   REQ-TERMS      A040-A051
//   REQ-STRAT      A052-A056
//   REQ-EVAL       A057-A066
//   REQ-CONFLICT   A067-A074
//   REQ-COMMANDS   A075-A084
//   REQ-DIFF       A085-A090
//   REQ-EXPLAIN    A091-A110
//   REQ-ERRORS     A111-A115

const { start, user, call, say, stop, expect } = AgentSim.steps;
const scene = AgentSim.scene;

const ATOM_COVERAGE = {
  'REQ-PROTOCOL': range(1, 8),
  'REQ-TIME': range(9, 22),
  'REQ-FACTS': range(23, 32),
  'REQ-RULE-LIFE': range(33, 39),
  'REQ-TERMS': range(40, 51),
  'REQ-STRAT': range(52, 56),
  'REQ-EVAL': range(57, 66),
  'REQ-CONFLICT': range(67, 74),
  'REQ-COMMANDS': range(75, 84),
  'REQ-DIFF': range(85, 90),
  'REQ-EXPLAIN': range(91, 110),
  'REQ-ERRORS': range(111, 115),
};
function range(a, b) {
  const out = [];
  for (let i = a; i <= b; i++) out.push('A' + String(i).padStart(3, '0'));
  return out;
}

// ---------------------------------------------------------------------------
// Mock engine: state transitions straight from the spec's rules
// ---------------------------------------------------------------------------

const PRED_RE = /^[a-z][a-z0-9_]*$/;
const VAR_RE = /^\?[a-zA-Z_][a-zA-Z0-9_]*$/;
const INF = Infinity;

function err(error, message) { return { ok: false, error, message }; }
function isInt(x) { return Number.isInteger(x); }
function fresh() { return { tx: 0, facts: [], rules: [], ruleIds: [] }; }
const hi = (vt) => (vt === null ? INF : vt);
const alive = (r, txt) => r.tf <= txt && (r.tt === null || txt < r.tt);
const covers = (r, t) => r.vf <= t && t < hi(r.vt);

// Validate a [valid_from, valid_to) pair; returns an error response or null.
function checkInterval(c) {
  if (!isInt(c.valid_from)) return err('INVALID_REQUEST', 'valid_from must be an integer');
  if (!('valid_to' in c) || !(c.valid_to === null || isInt(c.valid_to))) return err('INVALID_REQUEST', 'valid_to must be an integer or null');
  if (c.valid_to !== null && c.valid_to <= c.valid_from) return err('INVALID_INTERVAL', 'valid_to must be > valid_from');
  return null;
}

// Retroactive split (RETRACT_FACT and partial REVOKE_RULE): close overlapping live records at tx,
// re-insert left/right remainders as new live records.
function retractWindow(list, match, vf, vt, tx) {
  const adds = [];
  for (const r of list) {
    if (!match(r) || r.tt !== null) continue;
    const overlap = r.vf < hi(vt) && vf < hi(r.vt);
    if (!overlap) continue;
    r.tt = tx;
    if (r.vf < vf) adds.push({ ...r, vf: r.vf, vt: vf, tf: tx, tt: null });
    if (vt !== null && (r.vt === null || vt < r.vt)) adds.push({ ...r, vf: vt, vt: r.vt, tf: tx, tt: null });
  }
  list.push(...adds);
}

function checkTerm(t) {
  if (typeof t !== 'string') return 'term must be a string';
  if (t.startsWith('?') && !VAR_RE.test(t)) return 'malformed variable ' + t;
  return null;
}
const isVar = (t) => t.startsWith('?');

function checkLiteral(l) {
  if (!l || typeof l !== 'object' || typeof l.pred !== 'string' || !PRED_RE.test(l.pred)) return 'bad body literal pred';
  if (!Array.isArray(l.args)) return 'literal args must be an array';
  if ('neg' in l && typeof l.neg !== 'boolean') return 'neg must be boolean';
  for (const a of l.args) { const e = checkTerm(a); if (e) return e; }
  return null;
}

function varsOf(terms) { return terms.filter(isVar); }

function ruleBodyVars(rule) {
  return rule.body.flatMap((l) => varsOf(l.args));
}
function ruleHeadTerms(rule) {
  return rule.kind === 'derive' ? rule.head.args : [rule.head.subject, rule.head.action, rule.head.resource];
}
function ruleVars(rule) {
  return Array.from(new Set([...ruleHeadTerms(rule).filter(isVar), ...ruleBodyVars(rule)]));
}

function isSafe(rule) {
  const pos = new Set(rule.body.filter((l) => !l.neg).flatMap((l) => varsOf(l.args)));
  for (const v of ruleHeadTerms(rule).filter(isVar)) if (!pos.has(v)) return false;
  for (const l of rule.body) if (l.neg) for (const v of varsOf(l.args)) if (!pos.has(v)) return false;
  return true;
}

// Dependency graph over live derive rules (+ candidate): edge H -> P, negative iff neg literal.
function hasNegativeCycle(rules) {
  const edges = [];
  for (const r of rules) for (const l of r.body) edges.push({ from: r.head.pred, to: l.pred, neg: !!l.neg });
  const reach = (a, b) => {
    const seen = new Set([a]); const q = [a];
    while (q.length) {
      const x = q.shift();
      for (const e of edges) if (e.from === x && !seen.has(e.to)) { seen.add(e.to); q.push(e.to); }
    }
    return seen.has(b);
  };
  return edges.some((e) => e.neg && reach(e.to, e.from));
}

function liveDeriveRules(s) {
  const ids = new Set(s.rules.filter((r) => r.tt === null).map((r) => r.id));
  const seen = new Map();
  for (const r of s.rules) if (ids.has(r.id) && r.kind === 'derive') seen.set(r.id, r);
  return [...seen.values()];
}

// Strata: positive H->P needs st(P) <= st(H); negative needs st(P) < st(H).
function strataOf(rules) {
  const st = {};
  const preds = new Set();
  for (const r of rules) { preds.add(r.head.pred); for (const l of r.body) preds.add(l.pred); }
  preds.forEach((p) => { st[p] = 0; });
  let changed = true;
  while (changed) {
    changed = false;
    for (const r of rules) for (const l of r.body) {
      const need = st[l.pred] + (l.neg ? 1 : 0);
      if (st[r.head.pred] < need) { st[r.head.pred] = need; changed = true; }
    }
  }
  return st;
}

const fkey = (pred, args) => pred + '(' + JSON.stringify(args) + ')';

function unify(args, vals, theta) {
  const th = { ...theta };
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (isVar(a)) { if (a in th) { if (th[a] !== vals[i]) return null; } else th[a] = vals[i]; }
    else if (a !== vals[i]) return null;
  }
  return th;
}
const inst = (args, th) => args.map((a) => (isVar(a) ? th[a] : a));

function* solve(body, facts, theta) {
  const pos = body.filter((l) => !l.neg);
  const neg = body.filter((l) => l.neg);
  function* go(i, th) {
    if (i === pos.length) {
      if (neg.every((l) => !facts.has(fkey(l.pred, inst(l.args, th))))) yield th;
      return;
    }
    const l = pos[i];
    for (const f of facts.values()) {
      if (f.pred !== l.pred || f.args.length !== l.args.length) continue;
      const th2 = unify(l.args, f.args, th);
      if (th2) yield* go(i + 1, th2);
    }
  }
  yield* go(0, theta);
}

// Evaluate one elementary interval at point t of tx view txt.
function evalPoint(s, txt, t, subject, action, resource) {
  const base = new Map();
  for (const f of s.facts) if (alive(f, txt) && covers(f, t)) base.set(fkey(f.pred, f.args), { pred: f.pred, args: f.args });
  const active = s.rules.filter((r) => alive(r, txt) && covers(r, t));
  const derive = active.filter((r) => r.kind === 'derive');
  const facts = new Map(base);
  const st = strataOf(derive);
  const maxS = Math.max(0, ...Object.values(st));
  for (let k = 0; k <= maxS; k++) {
    let added = true;
    while (added) {
      added = false;
      for (const r of derive.filter((x) => st[x.head.pred] === k)) {
        for (const th of solve(r.body, facts, {})) {
          const args = inst(r.head.args, th);
          const key = fkey(r.head.pred, args);
          if (!facts.has(key)) { facts.set(key, { pred: r.head.pred, args }); added = true; }
        }
      }
    }
  }
  const fired = [];
  for (const r of active.filter((x) => x.kind === 'policy')) {
    const th0 = unify([r.head.subject, r.head.action, r.head.resource], [subject, action, resource], {});
    if (!th0) continue;
    const sol = solve(r.body, facts, th0).next();
    if (!sol.done) {
      const hc = [r.head.subject, r.head.action, r.head.resource].filter((x) => !isVar(x)).length;
      fired.push({ r, theta: sol.value, spec: [hc, r.body.length] });
    }
  }
  return { base, facts, derive, fired };
}

function decide(fired) {
  if (fired.length === 0) return { decision: 'DEFAULT_DENY', winning_rules: [], top: [] };
  const key = (f) => [f.r.priority, f.spec[0], f.spec[1]];
  const cmp = (a, b) => { const x = key(a); const y = key(b); for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] - y[i]; return 0; };
  const best = fired.reduce((m, f) => (cmp(f, m) > 0 ? f : m));
  const tied = fired.filter((f) => cmp(f, best) === 0);
  const denies = tied.filter((f) => f.r.effect === 'DENY');
  const pick = denies.length ? denies : tied;
  return { decision: denies.length ? 'DENY' : 'ALLOW', winning_rules: pick.map((f) => f.r.id).sort(), top: pick };
}

// Elementary partition + per-interval decision + maximal coalescing.
function evalWindow(s, txt, qf, qt, subject, action, resource) {
  const pts = new Set();
  for (const r of [...s.facts, ...s.rules]) if (alive(r, txt)) { pts.add(r.vf); if (r.vt !== null) pts.add(r.vt); }
  const inside = [...pts].filter((e) => e > qf && e < hi(qt)).sort((a, b) => a - b);
  const bounds = [qf, ...inside, qt];
  const segs = [];
  for (let i = 0; i < bounds.length - 1; i++) {
    const { decision, winning_rules } = decide(evalPoint(s, txt, bounds[i], subject, action, resource).fired);
    const last = segs[segs.length - 1];
    if (last && last.decision === decision && JSON.stringify(last.winning_rules) === JSON.stringify(winning_rules)) last.valid_to = bounds[i + 1];
    else segs.push({ valid_from: bounds[i], valid_to: bounds[i + 1], decision, winning_rules });
  }
  return segs;
}

// Minimum derivation depth per derivable fact (base facts depth 0, so base always wins).
function minDepths(ev) {
  const best = new Map();
  for (const [k] of ev.base) best.set(k, { depth: 0, base: true });
  let changed = true;
  while (changed) {
    changed = false;
    for (const r of ev.derive) {
      const posOnly = r.body.filter((l) => !l.neg);
      for (const th of solve(r.body, ev.facts, {})) {
        const ds = posOnly.map((l) => best.get(fkey(l.pred, inst(l.args, th))));
        if (ds.some((d) => !d)) continue;
        const depth = 1 + Math.max(0, ...ds.map((d) => d.depth));
        const args = inst(r.head.args, th);
        const k = fkey(r.head.pred, args);
        if (!best.has(k) || best.get(k).depth > depth) { best.set(k, { depth, rule: r, theta: th, pred: r.head.pred, args }); changed = true; }
      }
    }
  }
  return best;
}

function premisesFor(rule, th, best) {
  return rule.body.map((l) => {
    const args = inst(l.args, th);
    if (l.neg) return { kind: 'negated_fact', pred: l.pred, args };
    const b = best.get(fkey(l.pred, args));
    if (b.base) return { kind: 'base_fact', pred: l.pred, args };
    return {
      kind: 'derived_fact', pred: l.pred, args, rule_id: b.rule.id,
      bindings: bindingsOf(b.rule, b.theta), premises: premisesFor(b.rule, b.theta, best),
    };
  });
}
function bindingsOf(rule, th) {
  const o = {};
  for (const v of ruleVars(rule)) o[v] = th[v];
  return o;
}

// ---------------------------------------------------------------------------
// Command dispatch (one NDJSON line in -> exactly one JSON object out)
// ---------------------------------------------------------------------------

function mutOk(s) { s.tx += 1; return { ok: true, tx: s.tx }; }

function handle(s, c) {
  switch (c.op) {
    case 'ASSERT_FACT':
    case 'RETRACT_FACT': {
      if (typeof c.pred !== 'string' || !PRED_RE.test(c.pred)) return err('INVALID_REQUEST', 'bad pred');
      if (!Array.isArray(c.args) || c.args.some((a) => typeof a !== 'string' || a.startsWith('?'))) return err('INVALID_REQUEST', 'args must be constant strings');
      const bad = checkInterval(c); if (bad) return bad;
      const tx = s.tx + 1;
      if (c.op === 'ASSERT_FACT') s.facts.push({ pred: c.pred, args: c.args, vf: c.valid_from, vt: c.valid_to, tf: tx, tt: null });
      else retractWindow(s.facts, (r) => r.pred === c.pred && JSON.stringify(r.args) === JSON.stringify(c.args), c.valid_from, c.valid_to, tx);
      return mutOk(s);
    }
    case 'ADD_RULE': return addRule(s, c);
    case 'REVOKE_RULE': {
      if (typeof c.id !== 'string') return err('INVALID_REQUEST', 'id must be a string');
      if (!s.ruleIds.includes(c.id)) return err('UNKNOWN_RULE_ID', 'no such rule ' + c.id);
      const hasF = 'valid_from' in c; const hasT = 'valid_to' in c;
      if (hasF !== hasT) return err('INVALID_REQUEST', 'valid_from and valid_to must be given together');
      const tx = s.tx + 1;
      if (!hasF) { for (const r of s.rules) if (r.id === c.id && r.tt === null) r.tt = tx; }
      else {
        const bad = checkInterval(c); if (bad) return bad;
        retractWindow(s.rules, (r) => r.id === c.id, c.valid_from, c.valid_to, tx);
      }
      return mutOk(s);
    }
    case 'QUERY_AT': case 'EXPLAIN': case 'DIFF': return readOp(s, c);
    default: return err('UNKNOWN_OP', 'unrecognized op');
  }
}

function addRule(s, c) {
  if (typeof c.id !== 'string' || c.id === '') return err('INVALID_REQUEST', 'id must be a non-empty string');
  if (c.kind !== 'derive' && c.kind !== 'policy') return err('INVALID_REQUEST', 'kind must be derive or policy');
  if (!c.head || typeof c.head !== 'object' || !Array.isArray(c.body)) return err('INVALID_REQUEST', 'head/body malformed');
  let rule;
  if (c.kind === 'derive') {
    if (typeof c.head.pred !== 'string' || !PRED_RE.test(c.head.pred) || !Array.isArray(c.head.args)) return err('INVALID_REQUEST', 'bad derive head');
    for (const t of c.head.args) { const e = checkTerm(t); if (e) return err('INVALID_REQUEST', e); }
  } else {
    if (c.effect !== 'ALLOW' && c.effect !== 'DENY') return err('INVALID_REQUEST', 'effect must be ALLOW or DENY');
    if (!isInt(c.priority)) return err('INVALID_REQUEST', 'priority must be an integer');
    for (const k of ['subject', 'action', 'resource']) { const e = checkTerm(c.head[k]); if (e) return err('INVALID_REQUEST', e); }
  }
  for (const l of c.body) { const e = checkLiteral(l); if (e) return err('INVALID_REQUEST', e); }
  const bad = checkInterval(c); if (bad) return bad;
  if (s.ruleIds.includes(c.id)) return err('DUPLICATE_RULE_ID', 'rule id already used: ' + c.id);
  rule = { id: c.id, kind: c.kind, effect: c.effect, priority: c.priority, head: c.head, body: c.body.map((l) => ({ pred: l.pred, args: l.args, neg: !!l.neg })) };
  if (!isSafe(rule)) return err('UNSAFE_RULE', 'rule is not range-restricted');
  if (rule.kind === 'derive' && hasNegativeCycle([...liveDeriveRules(s), rule])) return err('UNSTRATIFIABLE_RULE', 'negative cycle in dependency graph');
  const tx = s.tx + 1;
  s.ruleIds.push(c.id);
  s.rules.push({ ...rule, vf: c.valid_from, vt: c.valid_to, tf: tx, tt: null });
  return mutOk(s);
}

function readOp(s, c) {
  for (const k of ['subject', 'action', 'resource']) if (typeof c[k] !== 'string' || c[k].startsWith('?')) return err('INVALID_REQUEST', k + ' must be a constant string');
  const txOk = (v) => (isInt(v) ? (v < 0 ? err('INVALID_INTERVAL', 'negative tx') : null) : err('INVALID_REQUEST', 'tx must be an integer'));
  const hasT = 'valid_t' in c; const hasW = 'valid_from' in c || 'valid_to' in c;
  if (c.op === 'EXPLAIN' && !hasT) return err('INVALID_REQUEST', 'EXPLAIN requires valid_t');
  if (hasT === hasW) return err('INVALID_REQUEST', 'exactly one of valid_t or valid_from/valid_to');
  if (hasT && !isInt(c.valid_t)) return err('INVALID_REQUEST', 'valid_t must be an integer');
  if (hasW) {
    if (!('valid_from' in c) || !('valid_to' in c)) return err('INVALID_REQUEST', 'window needs valid_from and valid_to');
    const bad = checkInterval(c); if (bad) return bad;
  }
  const q = hasT ? [c.valid_t, c.valid_t + 1] : [c.valid_from, c.valid_to];
  const run = (txt) => evalWindow(s, txt, q[0], q[1], c.subject, c.action, c.resource);
  if (c.op === 'DIFF') {
    for (const k of ['tx1', 'tx2']) { const e = txOk(c[k]); if (e) return e; }
    const A = run(c.tx1); const B = run(c.tx2);
    if (hasT) {
      const b = { decision: A[0].decision, winning_rules: A[0].winning_rules };
      const a = { decision: B[0].decision, winning_rules: B[0].winning_rules };
      return { ok: true, changed: JSON.stringify(a) !== JSON.stringify(b), before: b, after: a };
    }
    const cuts = new Set([q[0], ...A.flatMap((x) => [x.valid_from, x.valid_to]), ...B.flatMap((x) => [x.valid_from, x.valid_to]), q[1]]);
    const pts = [...cuts].filter((x) => x !== null).sort((x, y) => x - y);
    if (q[1] === null) pts.push(null);
    const pick = (segs, t) => segs.find((x) => x.valid_from <= t && t < hi(x.valid_to));
    const changes = [];
    for (let i = 0; i < pts.length - 1; i++) {
      const x = pick(A, pts[i]); const y = pick(B, pts[i]);
      const before = { decision: x.decision, winning_rules: x.winning_rules };
      const after = { decision: y.decision, winning_rules: y.winning_rules };
      if (JSON.stringify(before) === JSON.stringify(after)) continue;
      const last = changes[changes.length - 1];
      if (last && last.valid_to === pts[i] && JSON.stringify(last.before) === JSON.stringify(before) && JSON.stringify(last.after) === JSON.stringify(after)) last.valid_to = pts[i + 1];
      else changes.push({ valid_from: pts[i], valid_to: pts[i + 1], before, after });
    }
    return { ok: true, changes };
  }
  const e = txOk(c.tx_t); if (e) return e;
  if (c.op === 'QUERY_AT') {
    const segs = run(c.tx_t);
    return hasT ? { ok: true, decision: segs[0].decision, winning_rules: segs[0].winning_rules } : { ok: true, segments: segs };
  }
  // EXPLAIN
  const ev = evalPoint(s, c.tx_t, c.valid_t, c.subject, c.action, c.resource);
  const d = decide(ev.fired);
  if (d.decision === 'DEFAULT_DENY') return { ok: true, decision: d.decision, winning_rules: [], proof: { kind: 'default_deny' } };
  const win = d.top.slice().sort((x, y) => (x.r.id < y.r.id ? -1 : 1))[0];
  const best = minDepths(ev);
  return {
    ok: true, decision: d.decision, winning_rules: d.winning_rules,
    proof: {
      kind: 'policy_rule', rule_id: win.r.id, effect: win.r.effect, priority: win.r.priority, specificity: win.spec,
      bindings: bindingsOf(win.r, win.theta), premises: premisesFor(win.r, win.theta, best),
      overridden_rules: ev.fired.filter((f) => f.r.effect !== d.decision).map((f) => f.r.id).sort(),
    },
  };
}

// Transport: one stdin line -> zero or one stdout line. Blank lines produce nothing.
function transport(s, line) {
  if (line.trim() === '') return { out: null, response: null };
  let obj;
  try { obj = JSON.parse(line); } catch (_e) { obj = undefined; }
  const response = obj === undefined || obj === null || typeof obj !== 'object' || Array.isArray(obj)
    ? err('INVALID_JSON', 'not a JSON object')
    : (typeof obj.op !== 'string' ? err('UNKNOWN_OP', 'missing op') : handle(s, obj));
  s.stdout.push(JSON.stringify(response) + '\n');
  return { out: JSON.stringify(response) + '\n', response };
}

// Spec example payloads (section 6)
const EX = {
  assertRole: { op: 'ASSERT_FACT', pred: 'role', args: ['alice', 'admin'], valid_from: 0, valid_to: 100 },
  assertDoc: { op: 'ASSERT_FACT', pred: 'doc', args: ['doc1'], valid_from: 0, valid_to: 100 },
  retract: { op: 'RETRACT_FACT', pred: 'role', args: ['alice', 'admin'], valid_from: 30, valid_to: 60 },
  derive: {
    op: 'ADD_RULE', id: 'd_eff_role', kind: 'derive', valid_from: 0, valid_to: null,
    head: { pred: 'eff_role', args: ['?u', '?r'] },
    body: [{ pred: 'role', args: ['?u', '?r'] }, { pred: 'suspended', args: ['?u'], neg: true }],
  },
  policy: {
    op: 'ADD_RULE', id: 'p_admin_read', kind: 'policy', effect: 'ALLOW', priority: 10, valid_from: 0, valid_to: null,
    head: { subject: '?u', action: 'read', resource: '?d' },
    body: [{ pred: 'eff_role', args: ['?u', 'admin'] }, { pred: 'doc', args: ['?d'] }],
  },
};

// ---------------------------------------------------------------------------
// Rehearsal definition
// ---------------------------------------------------------------------------

AgentSim.define({
  name: 'bitemp-policy NDJSON CLI (dist/bitemp-policy)',
  server: 'bitemp_policy',
  harness: 'claude-code',

  intent: {
    summary:
      'Behavioral specification for dist/bitemp-policy: a single-binary Rust CLI (std + serde/serde_json only) speaking NDJSON, implementing a bitemporal stratified policy-rule engine with sub-interval conflict resolution, transaction-time diffing, and minimal derivation/conflict witness proofs.',
    personas: [
      {
        name: 'Policy Author',
        role: 'Human or agent asserting facts and rules over valid time and transaction time',
        description: 'Feeds ASSERT_FACT / RETRACT_FACT / ADD_RULE / REVOKE_RULE lines and expects tx numbers, safe rules and stable history.',
        goals: ['Retroactive corrections that never alter earlier transaction-time views', 'Unsafe and unstratifiable rules rejected without side effects'],
        pains: ['Silent state change on failed commands', 'Rule ids reused after revocation'],
      },
      {
        name: 'Policy Auditor',
        role: 'Caller of QUERY_AT, DIFF and EXPLAIN',
        description: 'Asks what a subject could do over a window, what changed between two tx views, and why.',
        goals: ['Maximal uniform sub-interval segments', 'Minimal-depth, sound, acyclic proofs with overridden rules listed'],
        pains: ['Ambiguous decisions when rules tie', 'Proofs that cite facts not active at the queried time'],
      },
    ],
    stories: [
      {
        title: 'Transport and error envelope', persona: 'Policy Author',
        narrative: 'Each command line yields exactly one JSON line; blank lines are skipped; malformed input and unknown ops produce error objects.',
        scenes: ['Transport: one response per line, blank lines ignored, EOF exits 0, error envelope'],
      },
      {
        title: 'Bitemporal facts with retroactive splits', persona: 'Policy Author',
        narrative: 'Assert a role, retract a middle window, and see old tx views preserved while new ones have a hole.',
        scenes: ['Bitemporal facts: tx clock, retroactive retract split, no-op retract, failed commands'],
      },
      {
        title: 'Rule lifecycle, safety and stratification', persona: 'Policy Author',
        narrative: 'Add derive/policy rules, hit duplicate-id, unsafe and unstratifiable errors, and revoke fully or partially.',
        scenes: ['Rule lifecycle: duplicate ids, safety, stratification, revoke'],
      },
      {
        title: 'Window queries and conflict resolution', persona: 'Policy Auditor',
        narrative: 'Query a window and get segments split by the retraction; resolve priority, specificity and deny-overrides.',
        scenes: ['QUERY_AT window segments and mode errors', 'Three-axis conflict resolution and winning rules'],
      },
      {
        title: 'Diff and explain', persona: 'Policy Auditor',
        narrative: 'Compare tx views by point or window and fetch proof trees with premises, negations and overridden rules.',
        scenes: ['DIFF between transaction times', 'EXPLAIN proof trees: derived, negated, base-over-derived, minimum depth'],
      },
    ],
  },

  requirements: {
    'REQ-PROTOCOL':
      'dist/bitemp-policy is one standalone Rust binary (std + serde/serde_json only; no Datalog/policy/DB crates, no shelling out to souffle/z3/python3/sqlite3; all storage, stratification, fixpoint, conflict resolution, diffing and proofs in Rust, no network). NDJSON over stdin/stdout: each non-empty line is one command; exactly one JSON object + newline is written and flushed per command; blank/whitespace lines produce no output; EOF exits 0; diagnostics go to stderr only. Atoms ' + ATOM_COVERAGE['REQ-PROTOCOL'].join(','),
    'REQ-TIME':
      'Valid time is i64 with half-open [valid_from, valid_to), valid_to integer > valid_from or null (+inf); point t in interval iff vf<=t and (vt null or t<vt); integer vt<=vf is INVALID_INTERVAL. tx starts at 0; every successful mutating command increments tx by 1 and returns it; failed commands change nothing and do not advance tx; QUERY_AT/EXPLAIN/DIFF never advance tx. Records carry [vf,vt) x [tx_from,tx_to) with tx_from>=1; alive at tx_t iff tx_from<=tx_t and (tx_to null or tx_t<tx_to); nothing alive at tx_t=0; tx_t>current_tx equals current_tx view; negative tx_t/tx1/tx2 is INVALID_INTERVAL. Atoms ' + ATOM_COVERAGE['REQ-TIME'].join(','),
    'REQ-FACTS':
      'Base fact is (pred, args) with pred ^[a-z][a-z0-9_]*$ and args an array of constant strings (none starting with ?). A fact valid-time set at tx_t is the union of its alive records. ASSERT_FACT at tx makes it true on the window for all tx_t>=tx without altering earlier views (append or coalesce are equivalent). RETRACT_FACT removes the window for tx_t>=tx preserving earlier views: close each overlapping live record at tx and insert left remainder [vf,valid_from) and right remainder [valid_to,vt); no live overlap is a successful no-op that still advances tx. Atoms ' + ATOM_COVERAGE['REQ-FACTS'].join(','),
    'REQ-RULE-LIFE':
      'ADD_RULE registers a rule id on [vf,vt) x [tx,null); id must be a non-empty string never used before, even if revoked (DUPLICATE_RULE_ID). REVOKE_RULE of an id never added is UNKNOWN_RULE_ID; omitting both valid_from and valid_to closes all live intervals at tx; giving valid_from with valid_to (integer or null) retracts that window with the same split as RETRACT_FACT; giving only one is INVALID_REQUEST. Atoms ' + ATOM_COVERAGE['REQ-RULE-LIFE'].join(','),
    'REQ-TERMS':
      'Variable matches ^\\?[a-zA-Z_][a-zA-Z0-9_]*$; constant is any string not starting with ?; a ?-string that is not a valid variable is INVALID_REQUEST. Body literal {pred, args, neg?} with neg default false. Derive rule: kind derive, head {pred,args}, body. Policy rule: kind policy, effect ALLOW|DENY, priority i64 (higher wins), head {subject,action,resource}, body. Safety: every head variable and every negative-literal variable must occur in a positive literal; empty body safe iff head and negatives are constants-only; violations are UNSAFE_RULE for both kinds. Atoms ' + ATOM_COVERAGE['REQ-TERMS'].join(','),
    'REQ-STRAT':
      'Dependency graph over currently live derive rules plus the candidate: edge H->P per body literal, negative iff neg. Stratifiable iff no directed cycle contains a negative edge; positive cycles (transitive closure) are allowed. A derive ADD_RULE creating a negative cycle (including p(?x) :- base(?x), NOT p(?x)) is UNSTRATIFIABLE_RULE; revocation only removes edges so ADD_RULE checking suffices. Atoms ' + ATOM_COVERAGE['REQ-STRAT'].join(','),
    'REQ-EVAL':
      'At fixed tx_t and window [q_from,q_to) (point valid_t = [t,t+1)): elementary partition at all finite endpoints of alive fact and rule records plus q_from/q_to, kept only strictly inside (q_from,q_to), sorted and deduplicated; facts and rules are constant inside each elementary interval. Per interval: start from active base facts, run strata 0..m, within a stratum fire active derive rules to a fixpoint (positive literals in facts, negative literals not in facts). Interval-intersection joins and NOT subtraction arise from this. A policy rule fires iff head matches the query under a substitution satisfying its body. Atoms ' + ATOM_COVERAGE['REQ-EVAL'].join(','),
    'REQ-CONFLICT':
      'No firing rule: DEFAULT_DENY with []. Otherwise rank by priority (higher wins), then specificity (head_constants 0..3, body literal count) lexicographically higher wins, then deny-overrides among rules tied on all three: any tied DENY gives DENY with the sorted tied DENY ids; else ALLOW with the sorted tied ALLOW ids. Window QUERY_AT merges adjacent elementary intervals with identical (decision, winning_rules) into maximal ascending segments. Atoms ' + ATOM_COVERAGE['REQ-CONFLICT'].join(','),
    'REQ-COMMANDS':
      'Failed responses are {ok:false,error,message}. ASSERT_FACT, RETRACT_FACT, ADD_RULE (derive and policy), REVOKE_RULE (full or partial) return {ok:true,tx}. QUERY_AT point mode (valid_t) returns {ok,decision,winning_rules}; window mode (valid_from,valid_to) returns {ok,segments:[{valid_from,valid_to,decision,winning_rules}]}; both or neither mode returns INVALID_REQUEST. Atoms ' + ATOM_COVERAGE['REQ-COMMANDS'].join(','),
    'REQ-DIFF':
      'DIFF compares the evaluation of (subject,action,resource) between tx1 and tx2. Point mode returns {ok,changed,before,after}; window mode returns {ok,changes:[{valid_from,valid_to,before,after}]} with only sub-intervals where before!=after (decision and winning_rules), adjacent identical (before,after) coalesced, and [] when nothing changed. Atoms ' + ATOM_COVERAGE['REQ-DIFF'].join(','),
    'REQ-EXPLAIN':
      'EXPLAIN is point-in-time and returns {ok,decision,winning_rules,proof}. DEFAULT_DENY proof is {kind:default_deny}. ALLOW/DENY proof is policy_rule with rule_id (any winner), effect, priority, specificity [head_constants,body_literals], bindings (exactly the rule variables), premises (one per body literal: base_fact, derived_fact with rule_id/bindings/premises, or negated_fact) and overridden_rules (sorted ids of firing opposite-effect rules). Soundness (rules alive, base facts active, negated facts not derivable, overridden exact), acyclicity, base-over-derived, and every derived_fact node at its minimum derivation depth (base 0, negated 0, derived 1+max premises). Atoms ' + ATOM_COVERAGE['REQ-EXPLAIN'].join(','),
    'REQ-ERRORS':
      'INVALID_JSON (not JSON or not an object), UNKNOWN_OP (missing/unrecognized op), INVALID_REQUEST (missing/wrong-type field, bad pred/variable name, bad kind/effect, bad mode combination), INVALID_INTERVAL (integer vt<=vf or negative tx), DUPLICATE_RULE_ID, UNKNOWN_RULE_ID, UNSAFE_RULE, UNSTRATIFIABLE_RULE under the conditions of sections 2.3, 3.3, 3.4. Atoms ' + ATOM_COVERAGE['REQ-ERRORS'].join(','),
  },

  worlds: {
    'Bitemp Policy CLI': () => ({ ...fresh(), stdout: [], exitCode: null, examples: EX }),
  },

  tools: {
    start_binary: {
      implements: ['REQ-PROTOCOL', 'REQ-TIME'],
      doc: 'Launch a fresh dist/bitemp-policy process: empty store at tx = 0, nothing on stdout. Reports the build constraints (std + serde/serde_json only, no network, no shelling out).',
      example: {},
      run(s) {
        Object.assign(s, fresh(), { stdout: [], exitCode: null });
        return {
          tx: s.tx, standalone: true, network: false,
          allowed_crates: ['std', 'serde', 'serde_json'], shells_out: false,
        };
      },
    },

    send_line: {
      implements: ['REQ-PROTOCOL', 'REQ-ERRORS'],
      doc: 'Write one raw stdin line. Blank/whitespace lines yield no output; any other line yields exactly one JSON object + newline on stdout.',
      example: { line: '{"op":"NOPE"}' },
      run(s, a) {
        const before = s.stdout.length;
        const r = transport(s, a.line);
        return { emitted: s.stdout.length - before, line: r.out, response: r.response, ends_with_newline: r.out === null ? null : r.out.endsWith('\n'), tx: s.tx };
      },
    },

    send: {
      implements: ['REQ-TIME', 'REQ-FACTS', 'REQ-RULE-LIFE', 'REQ-TERMS', 'REQ-STRAT', 'REQ-EVAL', 'REQ-CONFLICT', 'REQ-COMMANDS', 'REQ-DIFF', 'REQ-EXPLAIN', 'REQ-ERRORS'],
      doc: 'Send one command object (the NDJSON line is its JSON encoding) and return the parsed response plus the current tx.',
      example: { cmd: EX.assertRole },
      run(s, a) {
        const txBefore = s.tx;
        const r = transport(s, JSON.stringify(a.cmd));
        return { response: r.response, tx_before: txBefore, tx: s.tx };
      },
    },

    close_stdin: {
      implements: ['REQ-PROTOCOL'],
      doc: 'Reach stdin EOF. The process exits with status 0 and has written nothing to stdout beyond the per-command responses.',
      example: {},
      run(s) { s.exitCode = 0; return { exit_code: s.exitCode, responses_written: s.stdout.length }; },
    },
  },

  invariants: [
    {
      tests: 'REQ-PROTOCOL',
      label: 'stdout holds one newline-terminated JSON object per non-empty command line',
      check: (_ev, s) => s.stdout.every((l) => l.endsWith('\n') && l.indexOf('\n') === l.length - 1 && typeof JSON.parse(l) === 'object'),
    },
    {
      tests: 'REQ-TIME',
      label: 'current_tx equals the number of successful mutating commands and every record has tx_from>=1',
      check: (_ev, s) => [...s.facts, ...s.rules].every((r) => r.tf >= 1 && r.tf <= s.tx && (r.tt === null || r.tt > r.tf)),
    },
  ],

  scenes: {
    'Bitemp Policy CLI': [
      scene(
        'Transport: one response per line, blank lines ignored, EOF exits 0, error envelope',
        [
          start('t1', { agent: 'author' }),
          user('Start the binary, send blank and malformed lines, then an unknown op, then close stdin.'),
          call('start_binary', {}),
          expect('REQ-PROTOCOL', 'Binary is standalone, std + serde/serde_json only, no network, no shell-outs', (_s, last) =>
            last.standalone && !last.network && !last.shells_out && last.allowed_crates.join() === 'std,serde,serde_json'),
          call('send_line', { line: '   ' }),
          expect('REQ-PROTOCOL', 'Whitespace-only line produces no output', (_s, last) => last.emitted === 0 && last.line === null),
          call('send_line', { line: 'not json' }),
          expect('REQ-ERRORS', 'Non-JSON line returns INVALID_JSON in {ok:false,error,message} shape', (_s, last) =>
            last.response.ok === false && last.response.error === 'INVALID_JSON' && typeof last.response.message === 'string'),
          expect('REQ-PROTOCOL', 'Exactly one newline-terminated object is written and flushed per command', (_s, last) =>
            last.emitted === 1 && last.ends_with_newline === true),
          call('send_line', { line: '[1,2]' }),
          expect('REQ-ERRORS', 'JSON that is not an object is INVALID_JSON', (_s, last) => last.response.error === 'INVALID_JSON'),
          call('send_line', { line: '{"op":"NOPE"}' }),
          expect('REQ-ERRORS', 'Unrecognized op is UNKNOWN_OP', (_s, last) => last.response.error === 'UNKNOWN_OP'),
          call('send_line', { line: '{"pred":"role"}' }),
          expect('REQ-ERRORS', 'Missing op is UNKNOWN_OP', (_s, last) => last.response.error === 'UNKNOWN_OP'),
          expect('REQ-TIME', 'Failed commands never advance tx', (_s, last) => last.tx === 0),
          call('close_stdin', {}),
          expect('REQ-PROTOCOL', 'EOF exits with status 0', (_s, last) => last.exit_code === 0),
          say('Transport framing and the error envelope behave per section 1 and section 8.'),
          stop(),
        ],
      ),

      scene(
        'Bitemporal facts: tx clock, retroactive retract split, no-op retract, failed commands',
        [
          start('f1', { agent: 'author' }),
          user('Assert role(alice, admin) on [0,100), retract [30,60), and compare views before and after.'),
          call('start_binary', {}),
          call('send', { cmd: EX.assertRole }),
          expect('REQ-COMMANDS', 'ASSERT_FACT returns {ok:true, tx:1}', (_s, last) => last.response.ok === true && last.response.tx === 1),
          expect('REQ-TIME', 'Successful mutation increments current_tx by exactly 1', (_s, last) => last.tx - last.tx_before === 1),
          call('send', { cmd: { ...EX.assertRole, valid_from: 5, valid_to: 5 } }),
          expect('REQ-TIME', 'Integer valid_to <= valid_from is INVALID_INTERVAL and tx stays 1', (_s, last) =>
            last.response.error === 'INVALID_INTERVAL' && last.tx === 1),
          call('send', { cmd: { ...EX.assertRole, pred: 'Role' } }),
          expect('REQ-FACTS', 'Predicate must match ^[a-z][a-z0-9_]*$ (INVALID_REQUEST)', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { ...EX.assertRole, args: ['?alice', 'admin'] } }),
          expect('REQ-FACTS', 'Fact args must be constants not starting with ?', (_s, last) => last.response.error === 'INVALID_REQUEST' && last.tx === 1),
          call('send', { cmd: { ...EX.assertRole, valid_to: null } }),
          expect('REQ-TIME', 'valid_to null means +infinity and is accepted', (_s, last) => last.response.ok === true && last.tx === 2),
          call('start_binary', {}),
          call('send', { cmd: EX.assertRole }),
          call('send', { cmd: EX.retract }),
          expect('REQ-COMMANDS', 'RETRACT_FACT returns {ok:true, tx:2}', (_s, last) => last.response.ok === true && last.response.tx === 2),
          expect('REQ-FACTS', 'Retract closes the overlapping record and inserts left [0,30) and right [60,100) remainders at tx 2', (s) => {
            const live = s.facts.filter((r) => r.tt === null).map((r) => [r.vf, r.vt, r.tf]).sort((a, b) => a[0] - b[0]);
            const closed = s.facts.filter((r) => r.tt === 2).map((r) => [r.vf, r.vt]);
            return JSON.stringify(live) === '[[0,30,2],[60,100,2]]' && JSON.stringify(closed) === '[[0,100]]';
          }),
          call('send', { cmd: { op: 'RETRACT_FACT', pred: 'role', args: ['bob', 'admin'], valid_from: 0, valid_to: 10 } }),
          expect('REQ-FACTS', 'Retract with no live overlap is a successful no-op that still increments tx', (_s, last) =>
            last.response.ok === true && last.response.tx === 3),
          call('send', { cmd: { op: 'RETRACT_FACT', pred: 'role', args: ['alice', 'admin'], valid_from: 80, valid_to: null } }),
          expect('REQ-FACTS', 'Right remainder is omitted when retract window is unbounded', (s) =>
            s.facts.filter((r) => r.tt === null).map((r) => [r.vf, r.vt]).sort((a, b) => a[0] - b[0]).join('|') === '0,30|60,80'),
          say('Assert/retract follow the retroactive split rules and keep tx accounting exact.'),
          stop(),
        ],
      ),

      scene(
        'Rule lifecycle: duplicate ids, safety, stratification, revoke',
        [
          start('r1', { agent: 'author' }),
          user('Add the example derive and policy rules, then try duplicate, unsafe and unstratifiable rules, and revoke.'),
          call('start_binary', {}),
          call('send', { cmd: EX.derive }),
          expect('REQ-COMMANDS', 'Derive ADD_RULE returns {ok:true, tx:1}', (_s, last) => last.response.ok === true && last.response.tx === 1),
          call('send', { cmd: EX.policy }),
          expect('REQ-COMMANDS', 'Policy ADD_RULE returns {ok:true, tx:2}', (_s, last) => last.response.ok === true && last.response.tx === 2),
          call('send', { cmd: EX.policy }),
          expect('REQ-RULE-LIFE', 'Reusing a rule id is DUPLICATE_RULE_ID and tx is unchanged', (_s, last) =>
            last.response.error === 'DUPLICATE_RULE_ID' && last.tx === 2),
          call('send', { cmd: { ...EX.policy, id: '' } }),
          expect('REQ-RULE-LIFE', 'Rule id must be a non-empty string', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { ...EX.policy, id: 'p_bad_var', head: { subject: '?', action: 'read', resource: '?d' } } }),
          expect('REQ-TERMS', 'A ?-string that is not a valid variable is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { ...EX.policy, id: 'p_bad_kind', kind: 'other' } }),
          expect('REQ-TERMS', 'Invalid kind is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { ...EX.policy, id: 'p_bad_effect', effect: 'MAYBE' } }),
          expect('REQ-TERMS', 'Invalid effect is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { ...EX.policy, id: 'p_unsafe_head', head: { subject: '?u', action: 'read', resource: '?z' } } }),
          expect('REQ-TERMS', 'Head variable absent from every positive literal is UNSAFE_RULE', (_s, last) => last.response.error === 'UNSAFE_RULE'),
          call('send', { cmd: { ...EX.derive, id: 'd_unsafe_neg', body: [{ pred: 'role', args: ['?u', 'admin'] }, { pred: 'suspended', args: ['?x'], neg: true }], head: { pred: 'ok_user', args: ['?u'] } } }),
          expect('REQ-TERMS', 'Negative-literal variable absent from every positive literal is UNSAFE_RULE (derive too)', (_s, last) => last.response.error === 'UNSAFE_RULE'),
          call('send', { cmd: { op: 'ADD_RULE', id: 'p_ground', kind: 'policy', effect: 'ALLOW', priority: 0, valid_from: 0, valid_to: null, head: { subject: 'alice', action: 'read', resource: 'doc1' }, body: [] } }),
          expect('REQ-TERMS', 'Empty body is safe when head is constants only', (_s, last) => last.response.ok === true),
          call('send', { cmd: { op: 'ADD_RULE', id: 'd_self_neg', kind: 'derive', valid_from: 0, valid_to: null, head: { pred: 'p', args: ['?x'] }, body: [{ pred: 'base', args: ['?x'] }, { pred: 'p', args: ['?x'], neg: true }] } }),
          expect('REQ-STRAT', 'Self-loop through NOT is UNSTRATIFIABLE_RULE', (_s, last) => last.response.error === 'UNSTRATIFIABLE_RULE'),
          call('send', { cmd: { op: 'ADD_RULE', id: 'd_inherits', kind: 'derive', valid_from: 0, valid_to: null, head: { pred: 'inherits', args: ['?a', '?c'] }, body: [{ pred: 'inherits', args: ['?a', '?b'] }, { pred: 'inherits', args: ['?b', '?c'] }] } }),
          expect('REQ-STRAT', 'Positive cycle (transitive closure) is allowed', (_s, last) => last.response.ok === true),
          call('send', { cmd: { op: 'REVOKE_RULE', id: 'nope' } }),
          expect('REQ-RULE-LIFE', 'Revoking an id never added is UNKNOWN_RULE_ID', (_s, last) => last.response.error === 'UNKNOWN_RULE_ID'),
          call('send', { cmd: { op: 'REVOKE_RULE', id: 'p_admin_read', valid_from: 40 } }),
          expect('REQ-RULE-LIFE', 'Providing only one of valid_from/valid_to is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { op: 'REVOKE_RULE', id: 'p_admin_read', valid_from: 40, valid_to: 80 } }),
          expect('REQ-RULE-LIFE', 'Partial revoke succeeds and splits the live interval into [0,40) and [80,inf)', (s, last) =>
            last.response.ok === true &&
            JSON.stringify(s.rules.filter((r) => r.id === 'p_admin_read' && r.tt === null).map((r) => [r.vf, r.vt]).sort((a, b) => a[0] - b[0])) === '[[0,40],[80,null]]'),
          call('send', { cmd: { op: 'REVOKE_RULE', id: 'p_admin_read' } }),
          expect('REQ-RULE-LIFE', 'Full revoke closes every live interval (tx_to = tx)', (s) =>
            s.rules.filter((r) => r.id === 'p_admin_read').every((r) => r.tt !== null)),
          call('send', { cmd: EX.policy }),
          expect('REQ-RULE-LIFE', 'A revoked rule id can never be reused', (_s, last) => last.response.error === 'DUPLICATE_RULE_ID'),
          say('Rule registration, safety, stratification and revocation follow sections 2.3, 3.3 and 3.4.'),
          stop(),
        ],
      ),

      scene(
        'QUERY_AT window segments and mode errors',
        [
          start('q1', { agent: 'auditor' }),
          user('Build the spec example (role, doc, d_eff_role, p_admin_read, retract [30,60)) and query alice read doc1 over [0,100).'),
          call('start_binary', {}),
          call('send', { cmd: EX.assertRole }),
          call('send', { cmd: EX.assertDoc }),
          call('send', { cmd: EX.derive }),
          call('send', { cmd: EX.policy }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 4 } }),
          expect('REQ-COMMANDS', 'Point mode returns {ok, decision:ALLOW, winning_rules:[p_admin_read]}', (_s, last) =>
            last.response.decision === 'ALLOW' && last.response.winning_rules.join() === 'p_admin_read'),
          expect('REQ-TIME', 'Read-only commands never increment tx', (_s, last) => last.tx === last.tx_before),
          call('send', { cmd: EX.retract }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx_t: 5 } }),
          expect('REQ-CONFLICT', 'Window result is ALLOW [0,30), DEFAULT_DENY [30,60), ALLOW [60,100)', (_s, last) =>
            JSON.stringify(last.response.segments) === JSON.stringify([
              { valid_from: 0, valid_to: 30, decision: 'ALLOW', winning_rules: ['p_admin_read'] },
              { valid_from: 30, valid_to: 60, decision: 'DEFAULT_DENY', winning_rules: [] },
              { valid_from: 60, valid_to: 100, decision: 'ALLOW', winning_rules: ['p_admin_read'] },
            ])),
          expect('REQ-EVAL', 'The derive rule and fact endpoints form elementary intervals; adjacent equal ones coalesce', (_s, last) => last.response.segments.length === 3),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx_t: 4 } }),
          expect('REQ-TIME', 'Earlier tx view is unaffected by the later retraction (one ALLOW segment)', (_s, last) =>
            last.response.segments.length === 1 && last.response.segments[0].valid_to === 100),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx_t: 99 } }),
          expect('REQ-TIME', 'tx_t beyond current_tx equals the current_tx view', (_s, last) => last.response.segments.length === 3),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx_t: 0 } }),
          expect('REQ-TIME', 'At tx_t = 0 nothing is alive (DEFAULT_DENY across the window)', (_s, last) =>
            last.response.segments.length === 1 && last.response.segments[0].decision === 'DEFAULT_DENY'),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: -1 } }),
          expect('REQ-TIME', 'Negative tx_t is INVALID_INTERVAL', (_s, last) => last.response.error === 'INVALID_INTERVAL'),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, valid_from: 0, valid_to: 100, tx_t: 5 } }),
          expect('REQ-COMMANDS', 'Both valid_t and a window is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', tx_t: 5 } }),
          expect('REQ-COMMANDS', 'Neither valid_t nor a window is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 30, tx_t: 5 } }),
          expect('REQ-EVAL', 'NOT/retract punches a hole: point 30 has no effective role', (_s, last) => last.response.decision === 'DEFAULT_DENY'),
          call('send', { cmd: { op: 'ASSERT_FACT', pred: 'suspended', args: ['alice'], valid_from: 70, valid_to: 80 } }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 60, valid_to: 100, tx_t: 6 } }),
          expect('REQ-EVAL', 'Negative literal subtracts an interval, splitting [60,100) into [60,70) and [80,100)', (_s, last) =>
            last.response.segments.map((x) => x.decision).join() === 'ALLOW,DEFAULT_DENY,ALLOW' &&
            last.response.segments[1].valid_from === 70 && last.response.segments[1].valid_to === 80),
          say('Window segmentation, tx views and mode validation match section 4, 5 and 6.5.'),
          stop(),
        ],
      ),

      scene(
        'Three-axis conflict resolution and winning rules',
        [
          start('c1', { agent: 'auditor' }),
          user('Use the example policy and add competing rules to exercise priority, specificity and deny-overrides.'),
          call('start_binary', {}),
          call('send', { cmd: EX.assertRole }),
          call('send', { cmd: EX.assertDoc }),
          call('send', { cmd: EX.derive }),
          call('send', { cmd: EX.policy }),
          call('send', { cmd: { ...EX.policy, id: 'p_deny_equal', effect: 'DENY' } }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 6 } }),
          expect('REQ-CONFLICT', 'Tie on priority and specificity: DENY overrides, winning_rules lists only tied DENY ids', (_s, last) =>
            last.response.decision === 'DENY' && last.response.winning_rules.join() === 'p_deny_equal'),
          call('send', { cmd: { ...EX.policy, id: 'p_allow_b', effect: 'ALLOW' } }),
          call('send', { cmd: { op: 'REVOKE_RULE', id: 'p_deny_equal' } }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 8 } }),
          expect('REQ-CONFLICT', 'All-ALLOW tie returns every tied ALLOW id in sorted ASCII order', (_s, last) =>
            last.response.decision === 'ALLOW' && last.response.winning_rules.join() === 'p_admin_read,p_allow_b'),
          call('send', { cmd: { ...EX.policy, id: 'p_deny_low', effect: 'DENY', priority: 5 } }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 9 } }),
          expect('REQ-CONFLICT', 'Higher priority beats a lower-priority DENY', (_s, last) => last.response.decision === 'ALLOW'),
          call('send', { cmd: { ...EX.policy, id: 'p_deny_specific', effect: 'DENY', head: { subject: '?u', action: 'read', resource: 'doc1' } } }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 10 } }),
          expect('REQ-CONFLICT', 'Equal priority: more head constants (specificity) wins over the ALLOW rules', (_s, last) =>
            last.response.decision === 'DENY' && last.response.winning_rules.join() === 'p_deny_specific'),
          call('send', { cmd: { ...EX.policy, id: 'p_allow_long', effect: 'ALLOW', head: { subject: '?u', action: 'read', resource: 'doc1' }, body: [...EX.policy.body, { pred: 'suspended', args: ['?u'], neg: true }] } }),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 11 } }),
          expect('REQ-CONFLICT', 'Same head constants: more body literals (including negative ones) wins before deny-overrides', (_s, last) =>
            last.response.decision === 'ALLOW' && last.response.winning_rules.join() === 'p_allow_long'),
          call('send', { cmd: { op: 'QUERY_AT', subject: 'alice', action: 'write', resource: 'doc1', valid_t: 10, tx_t: 11 } }),
          expect('REQ-CONFLICT', 'No rule fires: DEFAULT_DENY with empty winning_rules', (_s, last) =>
            last.response.decision === 'DEFAULT_DENY' && last.response.winning_rules.length === 0),
          say('Priority, then (head_constants, body_literals), then deny-overrides, with sorted winners.'),
          stop(),
        ],
      ),

      scene(
        'DIFF between transaction times',
        [
          start('d1', { agent: 'auditor' }),
          user('Compare alice read doc1 before and after retracting [30,60).'),
          call('start_binary', {}),
          call('send', { cmd: EX.assertRole }),
          call('send', { cmd: EX.assertDoc }),
          call('send', { cmd: EX.derive }),
          call('send', { cmd: EX.policy }),
          call('send', { cmd: EX.retract }),
          call('send', { cmd: { op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 45, tx1: 4, tx2: 5 } }),
          expect('REQ-DIFF', 'Point mode: changed true, before ALLOW, after DEFAULT_DENY', (_s, last) =>
            last.response.changed === true && last.response.before.decision === 'ALLOW' && last.response.after.decision === 'DEFAULT_DENY' &&
            last.response.after.winning_rules.length === 0),
          call('send', { cmd: { op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx1: 4, tx2: 5 } }),
          expect('REQ-DIFF', 'Point mode unchanged: changed false', (_s, last) => last.response.changed === false),
          call('send', { cmd: { op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx1: 4, tx2: 5 } }),
          expect('REQ-DIFF', 'Window mode lists only [30,60) ALLOW -> DEFAULT_DENY', (_s, last) =>
            JSON.stringify(last.response.changes) === JSON.stringify([{
              valid_from: 30, valid_to: 60,
              before: { decision: 'ALLOW', winning_rules: ['p_admin_read'] },
              after: { decision: 'DEFAULT_DENY', winning_rules: [] },
            }])),
          call('send', { cmd: { op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx1: 5, tx2: 5 } }),
          expect('REQ-DIFF', 'No change across the window yields changes: []', (_s, last) => Array.isArray(last.response.changes) && last.response.changes.length === 0),
          call('send', { cmd: { op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', valid_from: 0, valid_to: 100, tx1: 0, tx2: 5 } }),
          expect('REQ-DIFF', 'Adjacent sub-intervals with identical (before, after) coalesce into maximal changes', (_s, last) =>
            last.response.changes.length === 2 && last.response.changes[0].valid_to === 30 && last.response.changes[1].valid_from === 60),
          call('send', { cmd: { op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 45, tx1: -1, tx2: 5 } }),
          expect('REQ-TIME', 'Negative tx1 is INVALID_INTERVAL', (_s, last) => last.response.error === 'INVALID_INTERVAL'),
          say('DIFF compares both decision and winning_rules and coalesces maximal change intervals.'),
          stop(),
        ],
      ),

      scene(
        'EXPLAIN proof trees: derived, negated, base-over-derived, minimum depth',
        [
          start('e1', { agent: 'auditor' }),
          user('Explain alice read doc1 at valid time 10 with the example rules, then at 45, then with competing and shortcut rules.'),
          call('start_binary', {}),
          call('send', { cmd: EX.assertRole }),
          call('send', { cmd: EX.assertDoc }),
          call('send', { cmd: EX.derive }),
          call('send', { cmd: EX.policy }),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 4 } }),
          expect('REQ-EXPLAIN', 'Response carries decision, winning_rules and a policy_rule proof with effect, priority and specificity [1,2]', (_s, last) => {
            const p = last.response.proof;
            return last.response.decision === 'ALLOW' && p.kind === 'policy_rule' && p.rule_id === 'p_admin_read' && p.effect === 'ALLOW' &&
              p.priority === 10 && JSON.stringify(p.specificity) === '[1,2]';
          }),
          expect('REQ-EXPLAIN', 'bindings has exactly the rule variables and premises matches body length', (_s, last) =>
            JSON.stringify(last.response.proof.bindings) === JSON.stringify({ '?u': 'alice', '?d': 'doc1' }) && last.response.proof.premises.length === 2),
          expect('REQ-EXPLAIN', 'Derived premise names d_eff_role, its bindings, a base_fact role premise and a negated_fact suspended premise', (_s, last) => {
            const d = last.response.proof.premises[0];
            return d.kind === 'derived_fact' && d.rule_id === 'd_eff_role' && JSON.stringify(d.bindings) === JSON.stringify({ '?u': 'alice', '?r': 'admin' }) &&
              d.premises[0].kind === 'base_fact' && d.premises[1].kind === 'negated_fact' && d.premises[1].pred === 'suspended';
          }),
          expect('REQ-EXPLAIN', 'Base fact doc(doc1) premise is justified as base_fact; overridden_rules is empty', (_s, last) =>
            last.response.proof.premises[1].kind === 'base_fact' && last.response.proof.overridden_rules.length === 0),
          call('send', { cmd: EX.retract }),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 45, tx_t: 5 } }),
          expect('REQ-EXPLAIN', 'DEFAULT_DENY proof is exactly {kind: default_deny}', (_s, last) =>
            last.response.decision === 'DEFAULT_DENY' && JSON.stringify(last.response.proof) === '{"kind":"default_deny"}'),
          call('send', { cmd: { ...EX.policy, id: 'p_deny_equal', effect: 'DENY' } }),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 6 } }),
          expect('REQ-EXPLAIN', 'Winning DENY proof lists the opposing ALLOW rule in overridden_rules (sorted)', (_s, last) =>
            last.response.decision === 'DENY' && last.response.proof.rule_id === 'p_deny_equal' &&
            JSON.stringify(last.response.proof.overridden_rules) === '["p_admin_read"]'),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 6, valid_from: 0, valid_to: 5 } }),
          expect('REQ-COMMANDS', 'EXPLAIN is always point-in-time (window form rejected)', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: { op: 'REVOKE_RULE', id: 'p_deny_equal' } }),
          call('send', { cmd: { op: 'ASSERT_FACT', pred: 'eff_role', args: ['alice', 'admin'], valid_from: 0, valid_to: 100 } }),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 9 } }),
          expect('REQ-EXPLAIN', 'A positive premise active as a base fact is a base_fact, not a derived_fact', (_s, last) =>
            last.response.proof.premises[0].kind === 'base_fact'),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 4 } }),
          expect('REQ-EXPLAIN', 'Soundness: earlier tx view still cites the derived_fact (rules alive at that tx)', (_s, last) =>
            last.response.proof.premises[0].kind === 'derived_fact'),
          call('send', { cmd: { op: 'ADD_RULE', id: 'd_step1', kind: 'derive', valid_from: 0, valid_to: null, head: { pred: 'reach', args: ['?x'] }, body: [{ pred: 'doc', args: ['?x'] }] } }),
          call('send', { cmd: { op: 'ADD_RULE', id: 'd_step2', kind: 'derive', valid_from: 0, valid_to: null, head: { pred: 'reach2', args: ['?x'] }, body: [{ pred: 'reach', args: ['?x'] }] } }),
          call('send', { cmd: { op: 'ADD_RULE', id: 'd_short', kind: 'derive', valid_from: 0, valid_to: null, head: { pred: 'reach2', args: ['?x'] }, body: [{ pred: 'doc', args: ['?x'] }] } }),
          call('send', { cmd: { ...EX.policy, id: 'p_reach', priority: 20, body: [{ pred: 'eff_role', args: ['?u', 'admin'] }, { pred: 'reach2', args: ['?d'] }] } }),
          call('send', { cmd: { op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', valid_t: 10, tx_t: 14 } }),
          expect('REQ-EXPLAIN', 'Every derived_fact node is at minimum derivation depth: reach2(doc1) uses the one-step rule', (_s, last) => {
            const d = last.response.proof.premises[1];
            return last.response.proof.rule_id === 'p_reach' && d.kind === 'derived_fact' && d.rule_id === 'd_short' &&
              d.premises.length === 1 && d.premises[0].kind === 'base_fact';
          }),
          say('Proofs are sound, acyclic, base-over-derived and minimum-depth, with overridden_rules per section 7.'),
          stop(),
        ],
      ),
    ],
  },
});
