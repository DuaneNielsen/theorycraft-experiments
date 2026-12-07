// bitemp-policy — Rehearsal Behavioral Specification (TH-104 arm)
//
// Authored ONLY from benchmarks/bitemp-policy/spec.md (no oracle / suite / scorer inspected).
// The deliverable is a single-binary Rust CLI, dist/bitemp-policy, speaking NDJSON over stdin/stdout.
// This simulation is SCENE-SCRIPTED, like the frontier-spec-ab TH-104 sim: each scene carries fixed
// command lines (taken from spec.md's own examples) paired with the exact observable response the
// spec states for them. There is NO evaluator here: no fixpoint, stratification, conflict
// resolution, coalescing or proof search. The mock replays the scene's scripted exchanges in order.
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
// Scene scripts: fixed command -> stated response pairs (no general algorithm)
// ---------------------------------------------------------------------------

const err = (error, message) => ({ ok: false, error, message });
const ok = (tx) => ({ ok: true, tx });
const dec = (decision, winning_rules) => ({ ok: true, decision, winning_rules });
const MSG = 'see spec.md section 8';

// A script is an ordered list of exchanges {raw, resp, tx}; add() returns the command so the
// scene steps can send exactly what the script expects. tx is the stated current_tx afterwards.
function script() {
  const list = [];
  return {
    list,
    add(cmd, resp, tx) { list.push({ raw: JSON.stringify(cmd), resp, tx }); return cmd; },
    raw(line, resp, tx) { list.push({ raw: line, resp, tx }); return line; },
  };
}

// spec.md example commands (sections 6.1-6.7)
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
const policyVariant = (o) => ({ ...EX.policy, ...o });
const Q = (o) => ({ op: 'QUERY_AT', subject: 'alice', action: 'read', resource: 'doc1', ...o });
const D = (o) => ({ op: 'DIFF', subject: 'alice', action: 'read', resource: 'doc1', ...o });
const X = (o) => ({ op: 'EXPLAIN', subject: 'alice', action: 'read', resource: 'doc1', ...o });
const ALLOW_P = { decision: 'ALLOW', winning_rules: ['p_admin_read'] };
const NONE = { decision: 'DEFAULT_DENY', winning_rules: [] };

// proof-node constructors (data shapes of spec section 7.1, nothing computed)
const baseFact = (pred, args) => ({ kind: 'base_fact', pred, args });
const negFact = (pred, args) => ({ kind: 'negated_fact', pred, args });
const derivedEffRole = {
  kind: 'derived_fact', pred: 'eff_role', args: ['alice', 'admin'], rule_id: 'd_eff_role',
  bindings: { '?u': 'alice', '?r': 'admin' },
  premises: [baseFact('role', ['alice', 'admin']), negFact('suspended', ['alice'])],
};

const SCRIPTS = {};

// --- Transport and error envelope ------------------------------------------
SCRIPTS.transport = (() => {
  const sc = script();
  const lines = {
    blank: sc.raw('   ', null, 0),
    notJson: sc.raw('not json', err('INVALID_JSON', MSG), 0),
    array: sc.raw('[1,2]', err('INVALID_JSON', MSG), 0),
    unknown: sc.raw('{"op":"NOPE"}', err('UNKNOWN_OP', MSG), 0),
    noOp: sc.raw('{"pred":"role"}', err('UNKNOWN_OP', MSG), 0),
  };
  return { list: sc.list, lines };
})();

// --- Bitemporal facts: tx clock, retroactive split, failures ----------------
SCRIPTS.facts = (() => {
  const sc = script();
  const c = {};
  c.assert = sc.add(EX.assertRole, ok(1), 1);
  c.badInterval = sc.add({ ...EX.assertRole, valid_from: 5, valid_to: 5 }, err('INVALID_INTERVAL', MSG), 1);
  c.badPred = sc.add({ ...EX.assertRole, pred: 'Role' }, err('INVALID_REQUEST', MSG), 1);
  c.badArg = sc.add({ ...EX.assertRole, args: ['?alice', 'admin'] }, err('INVALID_REQUEST', MSG), 1);
  c.retract = sc.add(EX.retract, ok(2), 2);
  c.noOpRetract = sc.add({ ...EX.retract, args: ['bob', 'admin'] }, ok(3), 3);
  return { list: sc.list, c };
})();

// --- Rule lifecycle, safety, stratification --------------------------------
SCRIPTS.rules = (() => {
  const sc = script();
  const c = {};
  c.derive = sc.add(EX.derive, ok(1), 1);
  c.dup = sc.add(EX.derive, err('DUPLICATE_RULE_ID', MSG), 1);
  c.policy = sc.add(EX.policy, ok(2), 2);
  c.unsafeHead = sc.add(policyVariant({ id: 'p_unsafe', head: { subject: '?x', action: 'read', resource: 'doc1' } }), err('UNSAFE_RULE', MSG), 2);
  c.unsafeNeg = sc.add({ ...EX.derive, id: 'd_unsafe_neg', head: { pred: 'eff_role', args: ['alice', 'admin'] }, body: [{ pred: 'suspended', args: ['?u'], neg: true }] }, err('UNSAFE_RULE', MSG), 2);
  c.emptyBodyConst = sc.add({ ...EX.derive, id: 'd_const', head: { pred: 'doc', args: ['doc1'] }, body: [] }, ok(3), 3);
  c.emptyBodyVar = sc.add({ ...EX.derive, id: 'd_empty_var', head: { pred: 'doc', args: ['?d'] }, body: [] }, err('UNSAFE_RULE', MSG), 3);
  c.selfNeg = sc.add({ ...EX.derive, id: 'd_self', head: { pred: 'p', args: ['?x'] }, body: [{ pred: 'base', args: ['?x'] }, { pred: 'p', args: ['?x'], neg: true }] }, err('UNSTRATIFIABLE_RULE', MSG), 3);
  c.posCycle = sc.add({ ...EX.derive, id: 'd_inherits', head: { pred: 'inherits', args: ['?a', '?c'] }, body: [{ pred: 'inherits', args: ['?a', '?b'] }, { pred: 'inherits', args: ['?b', '?c'] }] }, ok(4), 4);
  c.badVar = sc.add({ ...EX.derive, id: 'd_bad_var', head: { pred: 'eff_role', args: ['?', '?r'] }, body: [{ pred: 'role', args: ['?u', '?r'] }] }, err('INVALID_REQUEST', MSG), 4);
  c.badEffect = sc.add(policyVariant({ id: 'p_bad_effect', effect: 'MAYBE' }), err('INVALID_REQUEST', MSG), 4);
  c.unknownRevoke = sc.add({ op: 'REVOKE_RULE', id: 'nope' }, err('UNKNOWN_RULE_ID', MSG), 4);
  c.halfWindow = sc.add({ op: 'REVOKE_RULE', id: 'p_admin_read', valid_from: 40 }, err('INVALID_REQUEST', MSG), 4);
  c.partial = sc.add({ op: 'REVOKE_RULE', id: 'p_admin_read', valid_from: 40, valid_to: 80 }, ok(5), 5);
  c.full = sc.add({ op: 'REVOKE_RULE', id: 'p_admin_read' }, ok(6), 6);
  c.reuse = sc.add(EX.policy, err('DUPLICATE_RULE_ID', MSG), 6);
  return { list: sc.list, c };
})();

// shared fixture prefix for the query / diff / explain scenes: tx 1..5 (spec 6.1-6.3 + retract)
function prefix(sc, withRetract = true) {
  const c = {};
  c.role = sc.add(EX.assertRole, ok(1), 1);
  c.doc = sc.add(EX.assertDoc, ok(2), 2);
  c.derive = sc.add(EX.derive, ok(3), 3);
  c.policy = sc.add(EX.policy, ok(4), 4);
  if (withRetract) c.retract = sc.add(EX.retract, ok(5), 5);
  return c;
}

// --- QUERY_AT: point, window, tx views, mode errors --------------------------
SCRIPTS.query = (() => {
  const sc = script();
  const c = prefix(sc);
  c.pt10 = sc.add(Q({ valid_t: 10, tx_t: 4 }), dec('ALLOW', ['p_admin_read']), 5);
  c.pt45old = sc.add(Q({ valid_t: 45, tx_t: 4 }), dec('ALLOW', ['p_admin_read']), 5);
  c.pt45new = sc.add(Q({ valid_t: 45, tx_t: 5 }), dec('DEFAULT_DENY', []), 5);
  c.pt100 = sc.add(Q({ valid_t: 100, tx_t: 5 }), dec('DEFAULT_DENY', []), 5);
  c.winNew = sc.add(Q({ valid_from: 0, valid_to: 100, tx_t: 5 }), {
    ok: true,
    segments: [
      { valid_from: 0, valid_to: 30, decision: 'ALLOW', winning_rules: ['p_admin_read'] },
      { valid_from: 30, valid_to: 60, decision: 'DEFAULT_DENY', winning_rules: [] },
      { valid_from: 60, valid_to: 100, decision: 'ALLOW', winning_rules: ['p_admin_read'] },
    ],
  }, 5);
  c.winOld = sc.add(Q({ valid_from: 0, valid_to: 100, tx_t: 4 }), {
    ok: true, segments: [{ valid_from: 0, valid_to: 100, decision: 'ALLOW', winning_rules: ['p_admin_read'] }],
  }, 5);
  c.tx0 = sc.add(Q({ valid_t: 10, tx_t: 0 }), dec('DEFAULT_DENY', []), 5);
  c.txFuture = sc.add(Q({ valid_t: 45, tx_t: 99 }), dec('DEFAULT_DENY', []), 5);
  c.txNeg = sc.add(Q({ valid_t: 10, tx_t: -1 }), err('INVALID_INTERVAL', MSG), 5);
  c.both = sc.add(Q({ valid_t: 10, valid_from: 0, valid_to: 100, tx_t: 5 }), err('INVALID_REQUEST', MSG), 5);
  c.neither = sc.add(Q({ tx_t: 5 }), err('INVALID_REQUEST', MSG), 5);
  return { list: sc.list, c };
})();

// --- Three-axis conflict resolution ------------------------------------------
SCRIPTS.conflict = (() => {
  const sc = script();
  const c = prefix(sc, false);
  c.denyEqual = sc.add(policyVariant({ id: 'p_deny_equal', effect: 'DENY' }), ok(5), 5);
  c.tie = sc.add(Q({ valid_t: 10, tx_t: 5 }), dec('DENY', ['p_deny_equal']), 5);
  c.allowB = sc.add(policyVariant({ id: 'p_allow_b' }), ok(6), 6);
  c.revokeDeny = sc.add({ op: 'REVOKE_RULE', id: 'p_deny_equal' }, ok(7), 7);
  c.allowTie = sc.add(Q({ valid_t: 10, tx_t: 7 }), dec('ALLOW', ['p_admin_read', 'p_allow_b']), 7);
  c.denyLow = sc.add(policyVariant({ id: 'p_deny_low', effect: 'DENY', priority: 5 }), ok(8), 8);
  c.priority = sc.add(Q({ valid_t: 10, tx_t: 8 }), dec('ALLOW', ['p_admin_read', 'p_allow_b']), 8);
  c.denySpecific = sc.add(policyVariant({ id: 'p_deny_specific', effect: 'DENY', head: { subject: '?u', action: 'read', resource: 'doc1' } }), ok(9), 9);
  c.specificity = sc.add(Q({ valid_t: 10, tx_t: 9 }), dec('DENY', ['p_deny_specific']), 9);
  c.allowLong = sc.add(policyVariant({
    id: 'p_allow_long', head: { subject: '?u', action: 'read', resource: 'doc1' },
    body: [...EX.policy.body, { pred: 'suspended', args: ['?u'], neg: true }],
  }), ok(10), 10);
  c.bodyLen = sc.add(Q({ valid_t: 10, tx_t: 10 }), dec('ALLOW', ['p_allow_long']), 10);
  c.noRule = sc.add(Q({ action: 'write', valid_t: 10, tx_t: 10 }), dec('DEFAULT_DENY', []), 10);
  return { list: sc.list, c };
})();

// --- DIFF ----------------------------------------------------------------------
SCRIPTS.diff = (() => {
  const sc = script();
  const c = prefix(sc);
  c.pt45 = sc.add(D({ valid_t: 45, tx1: 4, tx2: 5 }), { ok: true, changed: true, before: ALLOW_P, after: NONE }, 5);
  c.pt10 = sc.add(D({ valid_t: 10, tx1: 4, tx2: 5 }), { ok: true, changed: false, before: ALLOW_P, after: ALLOW_P }, 5);
  c.win = sc.add(D({ valid_from: 0, valid_to: 100, tx1: 4, tx2: 5 }), {
    ok: true, changes: [{ valid_from: 30, valid_to: 60, before: ALLOW_P, after: NONE }],
  }, 5);
  c.same = sc.add(D({ valid_from: 0, valid_to: 100, tx1: 5, tx2: 5 }), { ok: true, changes: [] }, 5);
  c.coalesced = sc.add(D({ valid_from: 0, valid_to: 100, tx1: 0, tx2: 4 }), {
    ok: true, changes: [{ valid_from: 0, valid_to: 100, before: NONE, after: ALLOW_P }],
  }, 5);
  c.negTx = sc.add(D({ valid_t: 45, tx1: -1, tx2: 5 }), err('INVALID_INTERVAL', MSG), 5);
  return { list: sc.list, c };
})();

// --- EXPLAIN -------------------------------------------------------------------
SCRIPTS.explain = (() => {
  const sc = script();
  const c = prefix(sc, false);
  const policyProof = (rule_id, effect, overridden) => ({
    kind: 'policy_rule', rule_id, effect, priority: 10, specificity: [1, 2],
    bindings: { '?u': 'alice', '?d': 'doc1' },
    premises: [derivedEffRole, baseFact('doc', ['doc1'])],
    overridden_rules: overridden,
  });
  c.allow = sc.add(X({ valid_t: 10, tx_t: 4 }), { ok: true, decision: 'ALLOW', winning_rules: ['p_admin_read'], proof: policyProof('p_admin_read', 'ALLOW', []) }, 4);
  c.retract = sc.add(EX.retract, ok(5), 5);
  c.defaultDeny = sc.add(X({ valid_t: 45, tx_t: 5 }), { ok: true, decision: 'DEFAULT_DENY', winning_rules: [], proof: { kind: 'default_deny' } }, 5);
  c.denyEqual = sc.add(policyVariant({ id: 'p_deny_equal', effect: 'DENY' }), ok(6), 6);
  c.deny = sc.add(X({ valid_t: 10, tx_t: 6 }), { ok: true, decision: 'DENY', winning_rules: ['p_deny_equal'], proof: policyProof('p_deny_equal', 'DENY', ['p_admin_read']) }, 6);
  c.window = sc.add(X({ valid_t: 10, tx_t: 6, valid_from: 0, valid_to: 5 }), err('INVALID_REQUEST', MSG), 6);
  c.revokeDeny = sc.add({ op: 'REVOKE_RULE', id: 'p_deny_equal' }, ok(7), 7);
  c.assertDerived = sc.add({ op: 'ASSERT_FACT', pred: 'eff_role', args: ['alice', 'admin'], valid_from: 0, valid_to: 100 }, ok(8), 8);
  c.baseOverDerived = sc.add(X({ valid_t: 10, tx_t: 8 }), {
    ok: true, decision: 'ALLOW', winning_rules: ['p_admin_read'],
    proof: { ...policyProof('p_admin_read', 'ALLOW', []), premises: [baseFact('eff_role', ['alice', 'admin']), baseFact('doc', ['doc1'])] },
  }, 8);
  c.oldView = sc.add(X({ valid_t: 10, tx_t: 4 }), { ok: true, decision: 'ALLOW', winning_rules: ['p_admin_read'], proof: policyProof('p_admin_read', 'ALLOW', []) }, 8);
  const rule = (id, head, body) => ({ op: 'ADD_RULE', id, kind: 'derive', valid_from: 0, valid_to: null, head, body });
  c.step1 = sc.add(rule('d_step1', { pred: 'reach', args: ['?x'] }, [{ pred: 'doc', args: ['?x'] }]), ok(9), 9);
  c.step2 = sc.add(rule('d_step2', { pred: 'reach2', args: ['?x'] }, [{ pred: 'reach', args: ['?x'] }]), ok(10), 10);
  c.short = sc.add(rule('d_short', { pred: 'reach2', args: ['?x'] }, [{ pred: 'doc', args: ['?x'] }]), ok(11), 11);
  c.reach = sc.add(policyVariant({ id: 'p_reach', priority: 20, body: [{ pred: 'eff_role', args: ['?u', 'admin'] }, { pred: 'reach2', args: ['?d'] }] }), ok(12), 12);
  c.minDepth = sc.add(X({ valid_t: 10, tx_t: 12 }), {
    ok: true, decision: 'ALLOW', winning_rules: ['p_reach'],
    proof: {
      kind: 'policy_rule', rule_id: 'p_reach', effect: 'ALLOW', priority: 20, specificity: [1, 2],
      bindings: { '?u': 'alice', '?d': 'doc1' },
      premises: [
        baseFact('eff_role', ['alice', 'admin']),
        { kind: 'derived_fact', pred: 'reach2', args: ['doc1'], rule_id: 'd_short', bindings: { '?x': 'doc1' }, premises: [baseFact('doc', ['doc1'])] },
      ],
      overridden_rules: [],
    },
  }, 12);
  return { list: sc.list, c };
})();

// ---------------------------------------------------------------------------
// Mock transport: replays the scene script in order (a lookup, not an evaluator)
// ---------------------------------------------------------------------------

function step(s, raw) {
  const next = s.script.list[s.cursor];
  if (!next) throw new Error('script exhausted; no scripted exchange for: ' + raw);
  if (next.raw !== raw) throw new Error('unscripted input for this scene: ' + raw + ' (expected ' + next.raw + ')');
  s.cursor += 1;
  s.txTrail.push(next.tx);
  let out = null;
  if (next.resp !== null) { out = JSON.stringify(next.resp) + '\n'; s.stdout.push(out); }
  s.tx = next.tx;
  return { out, response: next.resp };
}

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
    'Bitemp Policy CLI': () => ({ script: SCRIPTS.transport, cursor: 0, tx: 0, txTrail: [], stdout: [], exitCode: null }),
  },

  tools: {
    start_binary: {
      implements: ['REQ-PROTOCOL', 'REQ-TIME'],
      doc: 'Launch a fresh dist/bitemp-policy process for a scene: empty store at tx = 0, nothing on stdout. Reports the build constraints (std + serde/serde_json only, no network, no shelling out). The scene name selects the scripted exchanges.',
      example: { scene: 'transport' },
      run(s, a) {
        if (!SCRIPTS[a.scene]) throw new Error('Unknown scene script: ' + a.scene);
        Object.assign(s, { script: SCRIPTS[a.scene], cursor: 0, tx: 0, txTrail: [], stdout: [], exitCode: null });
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
        const r = step(s, a.line);
        return { emitted: s.stdout.length - before, line: r.out, response: r.response, ends_with_newline: r.out === null ? null : r.out.endsWith('\n'), tx: s.tx };
      },
    },

    send: {
      implements: ['REQ-TIME', 'REQ-FACTS', 'REQ-RULE-LIFE', 'REQ-TERMS', 'REQ-STRAT', 'REQ-EVAL', 'REQ-CONFLICT', 'REQ-COMMANDS', 'REQ-DIFF', 'REQ-EXPLAIN', 'REQ-ERRORS'],
      doc: 'Send one command object (its JSON encoding is the NDJSON line) and return the scripted response plus the current tx.',
      example: { cmd: EX.assertRole },
      run(s, a) {
        const txBefore = s.tx;
        const r = step(s, JSON.stringify(a.cmd));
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
      label: 'current_tx never decreases and advances by at most 1 per command (failed and read-only commands leave it unchanged)',
      check: (_ev, s) => s.txTrail.every((t, i) => t - (i === 0 ? 0 : s.txTrail[i - 1]) >= 0 && t - (i === 0 ? 0 : s.txTrail[i - 1]) <= 1),
    },
  ],

  scenes: {
    'Bitemp Policy CLI': [
      scene(
        'Transport: one response per line, blank lines ignored, EOF exits 0, error envelope',
        [
          start('t1', { agent: 'author' }),
          user('Start the binary, send blank and malformed lines, then an unknown op, then close stdin.'),
          call('start_binary', { scene: 'transport' }),
          expect('REQ-PROTOCOL', 'Binary is standalone, std + serde/serde_json only, no network, no shell-outs', (_s, last) =>
            last.standalone && !last.network && !last.shells_out && last.allowed_crates.join() === 'std,serde,serde_json'),
          call('send_line', { line: SCRIPTS.transport.lines.blank }),
          expect('REQ-PROTOCOL', 'Whitespace-only line produces no output', (_s, last) => last.emitted === 0 && last.line === null),
          call('send_line', { line: SCRIPTS.transport.lines.notJson }),
          expect('REQ-ERRORS', 'Non-JSON line returns INVALID_JSON in {ok:false,error,message} shape', (_s, last) =>
            last.response.ok === false && last.response.error === 'INVALID_JSON' && typeof last.response.message === 'string'),
          expect('REQ-PROTOCOL', 'Exactly one newline-terminated object is written and flushed per command', (_s, last) =>
            last.emitted === 1 && last.ends_with_newline === true),
          call('send_line', { line: SCRIPTS.transport.lines.array }),
          expect('REQ-ERRORS', 'JSON that is not an object is INVALID_JSON', (_s, last) => last.response.error === 'INVALID_JSON'),
          call('send_line', { line: SCRIPTS.transport.lines.unknown }),
          expect('REQ-ERRORS', 'Unrecognized op is UNKNOWN_OP', (_s, last) => last.response.error === 'UNKNOWN_OP'),
          call('send_line', { line: SCRIPTS.transport.lines.noOp }),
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
          user('Assert role(alice, admin) on [0,100), try invalid facts, retract [30,60), then retract something with no live overlap.'),
          call('start_binary', { scene: 'facts' }),
          call('send', { cmd: SCRIPTS.facts.c.assert }),
          expect('REQ-COMMANDS', 'ASSERT_FACT returns {ok:true, tx:1}', (_s, last) => last.response.ok === true && last.response.tx === 1),
          expect('REQ-TIME', 'Successful mutation increments current_tx by exactly 1', (_s, last) => last.tx - last.tx_before === 1),
          expect('REQ-FACTS', 'ASSERT_FACT takes pred, args and a valid-time window as in section 6.1', (_s, last) => last.response.tx === 1),
          call('send', { cmd: SCRIPTS.facts.c.badInterval }),
          expect('REQ-TIME', 'Integer valid_to <= valid_from is INVALID_INTERVAL and tx stays 1', (_s, last) =>
            last.response.error === 'INVALID_INTERVAL' && last.tx === 1),
          call('send', { cmd: SCRIPTS.facts.c.badPred }),
          expect('REQ-FACTS', 'Predicate must match ^[a-z][a-z0-9_]*$ (INVALID_REQUEST)', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: SCRIPTS.facts.c.badArg }),
          expect('REQ-FACTS', 'A fact argument starting with ? is rejected (INVALID_REQUEST) and tx is unchanged', (_s, last) =>
            last.response.error === 'INVALID_REQUEST' && last.tx === 1),
          call('send', { cmd: SCRIPTS.facts.c.retract }),
          expect('REQ-FACTS', 'RETRACT_FACT of [30,60) succeeds and returns tx 2 (history before tx 2 is preserved)', (_s, last) =>
            last.response.ok === true && last.response.tx === 2),
          call('send', { cmd: SCRIPTS.facts.c.noOpRetract }),
          expect('REQ-FACTS', 'Retracting a fact with no live overlap is a successful no-op that still advances tx', (_s, last) =>
            last.response.ok === true && last.tx - last.tx_before === 1),
          say('Facts follow section 2.1 and 2.2: tx advances only on success.'),
          stop(),
        ],
      ),

      scene(
        'Rule lifecycle: duplicate ids, safety, stratification, revoke',
        [
          start('r1', { agent: 'author' }),
          user('Add the example derive and policy rules, then try duplicates, unsafe and unstratifiable rules, and revoke.'),
          call('start_binary', { scene: 'rules' }),
          call('send', { cmd: SCRIPTS.rules.c.derive }),
          expect('REQ-COMMANDS', 'ADD_RULE for the example derive rule returns {ok:true,tx:1}', (_s, last) => last.response.ok === true && last.response.tx === 1),
          call('send', { cmd: SCRIPTS.rules.c.dup }),
          expect('REQ-RULE-LIFE', 'Reusing a rule id is DUPLICATE_RULE_ID and tx stays 1', (_s, last) =>
            last.response.error === 'DUPLICATE_RULE_ID' && last.tx === 1),
          call('send', { cmd: SCRIPTS.rules.c.policy }),
          expect('REQ-COMMANDS', 'ADD_RULE for the example policy rule returns tx 2', (_s, last) => last.response.ok === true && last.response.tx === 2),
          call('send', { cmd: SCRIPTS.rules.c.unsafeHead }),
          expect('REQ-TERMS', 'Policy head variable not in a positive literal is UNSAFE_RULE', (_s, last) => last.response.error === 'UNSAFE_RULE'),
          call('send', { cmd: SCRIPTS.rules.c.unsafeNeg }),
          expect('REQ-TERMS', 'Negative-literal variable not in a positive literal is UNSAFE_RULE (derive too)', (_s, last) => last.response.error === 'UNSAFE_RULE'),
          call('send', { cmd: SCRIPTS.rules.c.emptyBodyConst }),
          expect('REQ-TERMS', 'Empty body with a constants-only head is safe', (_s, last) => last.response.ok === true && last.response.tx === 3),
          call('send', { cmd: SCRIPTS.rules.c.emptyBodyVar }),
          expect('REQ-TERMS', 'Empty body with a head variable is UNSAFE_RULE', (_s, last) => last.response.error === 'UNSAFE_RULE'),
          call('send', { cmd: SCRIPTS.rules.c.selfNeg }),
          expect('REQ-STRAT', 'p(?x) :- base(?x), NOT p(?x) is UNSTRATIFIABLE_RULE', (_s, last) => last.response.error === 'UNSTRATIFIABLE_RULE'),
          expect('REQ-ERRORS', 'UNSTRATIFIABLE_RULE and UNSAFE_RULE leave tx unchanged', (_s, last) => last.tx === 3),
          call('send', { cmd: SCRIPTS.rules.c.posCycle }),
          expect('REQ-STRAT', 'Positive transitive-closure cycle inherits/inherits is allowed', (_s, last) => last.response.ok === true && last.response.tx === 4),
          call('send', { cmd: SCRIPTS.rules.c.badVar }),
          expect('REQ-TERMS', 'A ?-string that is not a valid variable is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: SCRIPTS.rules.c.badEffect }),
          expect('REQ-TERMS', 'Policy effect must be ALLOW or DENY (INVALID_REQUEST)', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: SCRIPTS.rules.c.unknownRevoke }),
          expect('REQ-RULE-LIFE', 'REVOKE_RULE of a never-added id is UNKNOWN_RULE_ID', (_s, last) => last.response.error === 'UNKNOWN_RULE_ID'),
          call('send', { cmd: SCRIPTS.rules.c.halfWindow }),
          expect('REQ-RULE-LIFE', 'REVOKE_RULE with only valid_from is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: SCRIPTS.rules.c.partial }),
          expect('REQ-RULE-LIFE', 'Partial REVOKE_RULE [40,80) succeeds and advances tx', (_s, last) => last.response.ok === true && last.response.tx === 5),
          call('send', { cmd: SCRIPTS.rules.c.full }),
          expect('REQ-COMMANDS', 'Full REVOKE_RULE returns {ok:true,tx}', (_s, last) => last.response.ok === true && last.response.tx === 6),
          call('send', { cmd: SCRIPTS.rules.c.reuse }),
          expect('REQ-RULE-LIFE', 'A revoked rule id can never be reused (DUPLICATE_RULE_ID)', (_s, last) => last.response.error === 'DUPLICATE_RULE_ID'),
          say('Rule registration, safety, stratification and revocation match sections 2.3, 3.3 and 3.4.'),
          stop(),
        ],
      ),

      scene(
        'QUERY_AT window segments and mode errors',
        [
          start('q1', { agent: 'auditor' }),
          user('Load role, doc, the example rules and the [30,60) retraction, then query alice read doc1 by point and by window.'),
          call('start_binary', { scene: 'query' }),
          call('send', { cmd: SCRIPTS.query.c.role }),
          call('send', { cmd: SCRIPTS.query.c.doc }),
          call('send', { cmd: SCRIPTS.query.c.derive }),
          call('send', { cmd: SCRIPTS.query.c.policy }),
          call('send', { cmd: SCRIPTS.query.c.retract }),
          expect('REQ-FACTS', 'RETRACT_FACT [30,60) is the fifth successful mutation (tx 5)', (_s, last) => last.response.tx === 5),
          call('send', { cmd: SCRIPTS.query.c.pt10 }),
          expect('REQ-COMMANDS', 'Point mode returns {ok,decision,winning_rules}', (_s, last) =>
            last.response.decision === 'ALLOW' && last.response.winning_rules.join() === 'p_admin_read'),
          expect('REQ-EVAL', 'The derived eff_role(alice,admin) joins role and doc so p_admin_read fires at t=10', (_s, last) =>
            last.response.decision === 'ALLOW'),
          call('send', { cmd: SCRIPTS.query.c.pt45old }),
          expect('REQ-TIME', 'tx_t 4 still sees the pre-retraction view (alive at tx_t)', (_s, last) => last.response.decision === 'ALLOW'),
          call('send', { cmd: SCRIPTS.query.c.pt45new }),
          expect('REQ-FACTS', 'tx_t 5 has a hole at t=45: DEFAULT_DENY', (_s, last) => last.response.decision === 'DEFAULT_DENY' && last.response.winning_rules.length === 0),
          call('send', { cmd: SCRIPTS.query.c.pt100 }),
          expect('REQ-TIME', 'Intervals are half-open: valid_to=100 is excluded', (_s, last) => last.response.decision === 'DEFAULT_DENY'),
          call('send', { cmd: SCRIPTS.query.c.winNew }),
          expect('REQ-COMMANDS', 'Window mode returns segments with valid_from, valid_to, decision, winning_rules', (_s, last) =>
            last.response.segments.length === 3 && last.response.segments[1].decision === 'DEFAULT_DENY'),
          expect('REQ-CONFLICT', 'Maximal uniform segments ascending: [0,30) ALLOW, [30,60) DEFAULT_DENY, [60,100) ALLOW', (_s, last) => {
            const g = last.response.segments;
            return g[0].valid_from === 0 && g[0].valid_to === 30 && g[1].valid_to === 60 && g[2].valid_from === 60 && g[2].valid_to === 100 &&
              g[0].decision === 'ALLOW' && g[2].decision === 'ALLOW';
          }),
          expect('REQ-EVAL', 'Interval boundaries come from record endpoints and the window; no split at 45', (_s, last) =>
            last.response.segments.every((g) => g.valid_from !== 45 && g.valid_to !== 45)),
          call('send', { cmd: SCRIPTS.query.c.winOld }),
          expect('REQ-CONFLICT', 'tx_t 4 window coalesces to the single segment [0,100)', (_s, last) =>
            last.response.segments.length === 1 && last.response.segments[0].valid_to === 100),
          call('send', { cmd: SCRIPTS.query.c.tx0 }),
          expect('REQ-TIME', 'Nothing is alive at tx_t 0', (_s, last) => last.response.decision === 'DEFAULT_DENY'),
          call('send', { cmd: SCRIPTS.query.c.txFuture }),
          expect('REQ-TIME', 'tx_t beyond current_tx equals the current_tx view', (_s, last) => last.response.decision === 'DEFAULT_DENY'),
          call('send', { cmd: SCRIPTS.query.c.txNeg }),
          expect('REQ-TIME', 'Negative tx_t is INVALID_INTERVAL', (_s, last) => last.response.error === 'INVALID_INTERVAL'),
          call('send', { cmd: SCRIPTS.query.c.both }),
          expect('REQ-COMMANDS', 'Both valid_t and a window is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: SCRIPTS.query.c.neither }),
          expect('REQ-ERRORS', 'Neither valid_t nor a window is INVALID_REQUEST', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          expect('REQ-TIME', 'Read-only commands never advance tx', (_s, last) => last.tx === 5 && last.tx === last.tx_before),
          say('Window segmentation, tx views and mode validation match section 4, 5 and 6.5.'),
          stop(),
        ],
      ),

      scene(
        'Three-axis conflict resolution and winning rules',
        [
          start('c1', { agent: 'auditor' }),
          user('Use the example policy and add competing rules to exercise priority, specificity and deny-overrides.'),
          call('start_binary', { scene: 'conflict' }),
          call('send', { cmd: SCRIPTS.conflict.c.role }),
          call('send', { cmd: SCRIPTS.conflict.c.doc }),
          call('send', { cmd: SCRIPTS.conflict.c.derive }),
          call('send', { cmd: SCRIPTS.conflict.c.policy }),
          call('send', { cmd: SCRIPTS.conflict.c.denyEqual }),
          call('send', { cmd: SCRIPTS.conflict.c.tie }),
          expect('REQ-CONFLICT', 'Tie on priority and specificity: DENY overrides, winning_rules lists only tied DENY ids', (_s, last) =>
            last.response.decision === 'DENY' && last.response.winning_rules.join() === 'p_deny_equal'),
          call('send', { cmd: SCRIPTS.conflict.c.allowB }),
          call('send', { cmd: SCRIPTS.conflict.c.revokeDeny }),
          call('send', { cmd: SCRIPTS.conflict.c.allowTie }),
          expect('REQ-CONFLICT', 'All-ALLOW tie returns every tied ALLOW id in sorted ASCII order', (_s, last) =>
            last.response.decision === 'ALLOW' && last.response.winning_rules.join() === 'p_admin_read,p_allow_b'),
          call('send', { cmd: SCRIPTS.conflict.c.denyLow }),
          call('send', { cmd: SCRIPTS.conflict.c.priority }),
          expect('REQ-CONFLICT', 'Higher priority beats a lower-priority DENY', (_s, last) => last.response.decision === 'ALLOW'),
          call('send', { cmd: SCRIPTS.conflict.c.denySpecific }),
          call('send', { cmd: SCRIPTS.conflict.c.specificity }),
          expect('REQ-CONFLICT', 'Equal priority: more head constants (specificity) wins over the ALLOW rules', (_s, last) =>
            last.response.decision === 'DENY' && last.response.winning_rules.join() === 'p_deny_specific'),
          call('send', { cmd: SCRIPTS.conflict.c.allowLong }),
          call('send', { cmd: SCRIPTS.conflict.c.bodyLen }),
          expect('REQ-CONFLICT', 'Same head constants: more body literals (including negative ones) wins before deny-overrides', (_s, last) =>
            last.response.decision === 'ALLOW' && last.response.winning_rules.join() === 'p_allow_long'),
          call('send', { cmd: SCRIPTS.conflict.c.noRule }),
          expect('REQ-CONFLICT', 'No rule fires: DEFAULT_DENY with empty winning_rules', (_s, last) =>
            last.response.decision === 'DEFAULT_DENY' && last.response.winning_rules.length === 0),
          expect('REQ-EVAL', 'A policy rule fires only when its head matches the query (action write matches no rule)', (_s, last) =>
            last.response.winning_rules.length === 0),
          say('Priority, then (head_constants, body_literals), then deny-overrides, with sorted winners.'),
          stop(),
        ],
      ),

      scene(
        'DIFF between transaction times',
        [
          start('d1', { agent: 'auditor' }),
          user('Compare alice read doc1 before and after retracting [30,60).'),
          call('start_binary', { scene: 'diff' }),
          call('send', { cmd: SCRIPTS.diff.c.role }),
          call('send', { cmd: SCRIPTS.diff.c.doc }),
          call('send', { cmd: SCRIPTS.diff.c.derive }),
          call('send', { cmd: SCRIPTS.diff.c.policy }),
          call('send', { cmd: SCRIPTS.diff.c.retract }),
          call('send', { cmd: SCRIPTS.diff.c.pt45 }),
          expect('REQ-DIFF', 'Point mode: changed true, before ALLOW, after DEFAULT_DENY', (_s, last) =>
            last.response.changed === true && last.response.before.decision === 'ALLOW' && last.response.after.decision === 'DEFAULT_DENY' &&
            last.response.after.winning_rules.length === 0),
          call('send', { cmd: SCRIPTS.diff.c.pt10 }),
          expect('REQ-DIFF', 'Point mode unchanged: changed false', (_s, last) => last.response.changed === false),
          call('send', { cmd: SCRIPTS.diff.c.win }),
          expect('REQ-DIFF', 'Window mode lists only [30,60) ALLOW -> DEFAULT_DENY', (_s, last) =>
            JSON.stringify(last.response.changes) === JSON.stringify([{
              valid_from: 30, valid_to: 60,
              before: { decision: 'ALLOW', winning_rules: ['p_admin_read'] },
              after: { decision: 'DEFAULT_DENY', winning_rules: [] },
            }])),
          call('send', { cmd: SCRIPTS.diff.c.same }),
          expect('REQ-DIFF', 'No change across the window yields changes: []', (_s, last) => Array.isArray(last.response.changes) && last.response.changes.length === 0),
          call('send', { cmd: SCRIPTS.diff.c.coalesced }),
          expect('REQ-DIFF', 'Adjacent sub-intervals with identical (before, after) coalesce into one maximal change', (_s, last) =>
            last.response.changes.length === 1 && last.response.changes[0].valid_from === 0 && last.response.changes[0].valid_to === 100),
          call('send', { cmd: SCRIPTS.diff.c.negTx }),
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
          call('start_binary', { scene: 'explain' }),
          call('send', { cmd: SCRIPTS.explain.c.role }),
          call('send', { cmd: SCRIPTS.explain.c.doc }),
          call('send', { cmd: SCRIPTS.explain.c.derive }),
          call('send', { cmd: SCRIPTS.explain.c.policy }),
          call('send', { cmd: SCRIPTS.explain.c.allow }),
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
          call('send', { cmd: SCRIPTS.explain.c.retract }),
          call('send', { cmd: SCRIPTS.explain.c.defaultDeny }),
          expect('REQ-EXPLAIN', 'DEFAULT_DENY proof is exactly {kind: default_deny}', (_s, last) =>
            last.response.decision === 'DEFAULT_DENY' && JSON.stringify(last.response.proof) === '{"kind":"default_deny"}'),
          call('send', { cmd: SCRIPTS.explain.c.denyEqual }),
          call('send', { cmd: SCRIPTS.explain.c.deny }),
          expect('REQ-EXPLAIN', 'Winning DENY proof lists the opposing ALLOW rule in overridden_rules (sorted)', (_s, last) =>
            last.response.decision === 'DENY' && last.response.proof.rule_id === 'p_deny_equal' &&
            JSON.stringify(last.response.proof.overridden_rules) === '["p_admin_read"]'),
          call('send', { cmd: SCRIPTS.explain.c.window }),
          expect('REQ-COMMANDS', 'EXPLAIN is always point-in-time (window form rejected)', (_s, last) => last.response.error === 'INVALID_REQUEST'),
          call('send', { cmd: SCRIPTS.explain.c.revokeDeny }),
          call('send', { cmd: SCRIPTS.explain.c.assertDerived }),
          call('send', { cmd: SCRIPTS.explain.c.baseOverDerived }),
          expect('REQ-EXPLAIN', 'A positive premise active as a base fact is a base_fact, not a derived_fact', (_s, last) =>
            last.response.proof.premises[0].kind === 'base_fact'),
          call('send', { cmd: SCRIPTS.explain.c.oldView }),
          expect('REQ-EXPLAIN', 'Soundness: earlier tx view still cites the derived_fact (rules alive at that tx)', (_s, last) =>
            last.response.proof.premises[0].kind === 'derived_fact'),
          call('send', { cmd: SCRIPTS.explain.c.step1 }),
          call('send', { cmd: SCRIPTS.explain.c.step2 }),
          call('send', { cmd: SCRIPTS.explain.c.short }),
          call('send', { cmd: SCRIPTS.explain.c.reach }),
          call('send', { cmd: SCRIPTS.explain.c.minDepth }),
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
