/**
 * Qwen's memory — a JSON file on disk it can read from and write to.
 *
 * The model has no tools and no filesystem. Read access works by injection:
 * every Auto run puts the relevant slice of this file into the prompt. Write
 * access works by protocol: the model returns `remember` / `forget` / `resolve`
 * arrays in its JSON reply and applyWrites() below is what actually touches the
 * file. That keeps the model's reach to exactly one file, in one shape, and
 * every write is attributable to the run that produced it.
 *
 * Entry kinds, and what each is for:
 *
 *   rule         a standing instruction it should follow on every run.
 *                Pinned — always injected, never aged out.
 *   lesson       something it concluded from watching this market. The point of
 *                the whole exercise: these accumulate into an edge, or into
 *                evidence that there isn't one.
 *   level        a price that mattered — where a move stalled, broke, reversed.
 *   observation  a note about current conditions. The most disposable kind.
 *   prediction   a falsifiable call with a horizon. Written with outcome
 *                "open", closed later by resolve() once price has moved. This
 *                is the only kind that can be scored, so it is the only kind
 *                that can honestly be called learning.
 */

const fs = require('fs/promises');
const path = require('path');
const { ROOT } = require('./paths');

const FILE = path.join(ROOT, 'qwen-memory.json');

/** Hard ceiling, oldest non-pinned entries pruned first. */
const MAX_ENTRIES = 500;

const KINDS = new Set(['rule', 'lesson', 'level', 'observation', 'prediction']);

/** Serialises writes so two runs finishing together cannot clobber each other. */
let queue = Promise.resolve();

const EMPTY = {
  version: 1,
  created: null,
  updated: null,
  entries: [],
};

/** Seeded on first run so the file is never an unexplained empty object. */
const SEED = [
  {
    kind: 'rule',
    text:
      'Read every price off the LIVE MARKET DATA and CHART READ blocks in the prompt. ' +
      'Never state a number from training memory — it is stale by months.',
    tags: ['core'],
  },
  {
    kind: 'rule',
    text:
      'Write a lesson only when the chart actually taught something: a level that held or broke, ' +
      'a signal that failed, a pattern that repeated. Do not write a lesson restating an indicator.',
    tags: ['core'],
  },
  {
    kind: 'rule',
    text:
      'Predictions must be falsifiable — a direction, a price, and a horizon in candles. ' +
      'Vague calls cannot be scored and teach nothing.',
    tags: ['core'],
  },
];

function nowIso() {
  return new Date().toISOString();
}

function newId() {
  return `m_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
}

/** Read the file, creating it with the seed rules the first time. */
async function load() {
  try {
    const parsed = JSON.parse(await fs.readFile(FILE, 'utf8'));
    return {
      ...EMPTY,
      ...parsed,
      entries: Array.isArray(parsed.entries) ? parsed.entries : [],
    };
  } catch (err) {
    if (err.code !== 'ENOENT') throw new Error(`qwen-memory.json is unreadable: ${err.message}`);

    const fresh = {
      ...EMPTY,
      created: nowIso(),
      updated: nowIso(),
      entries: SEED.map((s) => ({ id: newId(), at: nowIso(), source: 'seed', pinned: true, ...s })),
    };
    await fs.writeFile(FILE, `${JSON.stringify(fresh, null, 2)}\n`, 'utf8');
    return fresh;
  }
}

async function save(store) {
  store.updated = nowIso();

  // Pinned rules and open predictions survive pruning; the rest ages out.
  if (store.entries.length > MAX_ENTRIES) {
    const keep = (e) => e.pinned || e.kind === 'rule' || (e.kind === 'prediction' && e.outcome === 'open');
    const protectedEntries = store.entries.filter(keep);
    const rest = store.entries.filter((e) => !keep(e)).slice(-(MAX_ENTRIES - protectedEntries.length));
    store.entries = [...protectedEntries, ...rest].sort((a, b) => (a.at < b.at ? -1 : 1));
  }

  await fs.writeFile(FILE, `${JSON.stringify(store, null, 2)}\n`, 'utf8');
  return store;
}

/** Run `fn(store)` with exclusive access, then persist whatever it returns. */
function transaction(fn) {
  queue = queue.then(async () => {
    const store = await load();
    const result = await fn(store);
    await save(store);
    return result;
  });
  return queue;
}

/* ---------------- reading ---------------- */

async function all() {
  return load();
}

async function list({ symbol, kind, limit = 100 } = {}) {
  const { entries } = await load();
  return entries
    .filter((e) => (!kind || e.kind === kind) && (!symbol || !e.symbol || e.symbol === symbol))
    .slice(-limit)
    .reverse();
}

/**
 * The slice worth spending context on for one run: every rule, this symbol's
 * open predictions, then the most recent lessons and levels for it.
 */
async function recall(symbol, { lessons = 8, levels = 6, observations = 3 } = {}) {
  const { entries } = await load();
  const mine = (e) => !e.symbol || e.symbol === symbol;
  const take = (kind, n) => entries.filter((e) => e.kind === kind && mine(e)).slice(-n);

  return {
    rules: entries.filter((e) => e.kind === 'rule'),
    open: entries.filter((e) => e.kind === 'prediction' && e.outcome === 'open' && mine(e)),
    scored: entries.filter((e) => e.kind === 'prediction' && e.outcome && e.outcome !== 'open' && mine(e)),
    lessons: take('lesson', lessons),
    levels: take('level', levels),
    observations: take('observation', observations),
  };
}

/** How well its scored predictions have gone — injected so it can self-correct. */
function scoreline(scored) {
  if (!scored.length) return 'No predictions scored yet.';
  const right = scored.filter((e) => e.outcome === 'right').length;
  const wrong = scored.filter((e) => e.outcome === 'wrong').length;
  const other = scored.length - right - wrong;
  return (
    `Prediction record: ${right} right, ${wrong} wrong` +
    (other ? `, ${other} unresolved/void` : '') +
    ` (${scored.length} scored).`
  );
}

/** The recalled slice as the text block that goes into the prompt. */
function formatRecall(r, symbol) {
  const section = (title, items) => (items.length ? [`${title}:`, ...items] : []);
  const stamp = (e) => e.at.slice(0, 16).replace('T', ' ');

  return [
    `YOUR MEMORY (qwen-memory.json) — what you have written down so far about ${symbol}.`,
    '',
    ...section(
      'STANDING RULES (you wrote these; follow them)',
      r.rules.map((e) => `  [${e.id}] ${e.text}`),
    ),
    ...section(
      'OPEN PREDICTIONS (resolve any the chart has now settled)',
      r.open.map(
        (e) =>
          `  [${e.id}] ${stamp(e)} · ${e.symbol || '—'} ${e.interval || ''} · "${e.text}"` +
          (e.horizon ? ` · horizon ${e.horizon}` : '') +
          (Number.isFinite(e.priceAt) ? ` · price when written ${e.priceAt}` : ''),
      ),
    ),
    ...section(
      'LESSONS LEARNED',
      r.lessons.map((e) => `  [${e.id}] ${stamp(e)} · ${e.text}`),
    ),
    ...section(
      'LEVELS THAT MATTERED',
      r.levels.map((e) => `  [${e.id}] ${stamp(e)} · ${e.text}`),
    ),
    ...section(
      'RECENT OBSERVATIONS',
      r.observations.map((e) => `  [${e.id}] ${stamp(e)} · ${e.text}`),
    ),
    '',
    scoreline(r.scored),
  ].join('\n');
}

/* ---------------- writing ---------------- */

function sanitiseText(value) {
  const text = String(value ?? '').replace(/\s+/g, ' ').trim();
  return text.slice(0, 600);
}

/** Coerce one model-proposed entry into a valid record, or null to drop it. */
function coerce(raw, context) {
  if (!raw || typeof raw !== 'object') return null;

  const text = sanitiseText(raw.text);
  if (text.length < 4) return null;

  const kind = KINDS.has(raw.kind) ? raw.kind : 'observation';

  const entry = {
    id: newId(),
    at: nowIso(),
    kind,
    text,
    symbol: raw.symbol ? String(raw.symbol).toUpperCase().slice(0, 24) : context.symbol,
    interval: context.interval,
    source: context.source || 'auto',
    tags: Array.isArray(raw.tags) ? raw.tags.slice(0, 6).map((t) => String(t).slice(0, 24)) : [],
  };

  if (Number.isFinite(Number(raw.price))) entry.price = Number(raw.price);
  if (Number.isFinite(context.price)) entry.priceAt = context.price;

  if (kind === 'prediction') {
    entry.outcome = 'open';
    entry.horizon = sanitiseText(raw.horizon) || 'unspecified';
    if (Number.isFinite(Number(raw.confidence))) {
      entry.confidence = Math.min(1, Math.max(0, Number(raw.confidence)));
    }
  }

  return entry;
}

/**
 * Apply one run's writes.
 * @param {{remember?: Array, forget?: Array, resolve?: Array}} writes
 * @param {{symbol: string, interval: string, price: number, source?: string}} context
 * @returns {Promise<{added: Array, removed: Array<string>, resolved: Array}>}
 */
async function applyWrites(writes = {}, context = {}) {
  return transaction((store) => {
    const added = [];
    const removed = [];
    const resolved = [];

    // Cap per run so a looping model cannot flood the file.
    for (const raw of (Array.isArray(writes.remember) ? writes.remember : []).slice(0, 5)) {
      const entry = coerce(raw, context);
      if (!entry) continue;

      // Skip near-duplicates of something already written for this symbol.
      const dupe = store.entries.some(
        (e) => e.kind === entry.kind && e.symbol === entry.symbol && e.text === entry.text,
      );
      if (dupe) continue;

      store.entries.push(entry);
      added.push(entry);
    }

    for (const id of (Array.isArray(writes.forget) ? writes.forget : []).slice(0, 5)) {
      const at = store.entries.findIndex((e) => e.id === id && !e.pinned);
      if (at !== -1) removed.push(store.entries.splice(at, 1)[0].id);
    }

    for (const raw of (Array.isArray(writes.resolve) ? writes.resolve : []).slice(0, 5)) {
      const entry = store.entries.find((e) => e.id === raw?.id && e.kind === 'prediction');
      if (!entry || entry.outcome !== 'open') continue;

      const outcome = ['right', 'wrong', 'void'].includes(raw.outcome) ? raw.outcome : 'void';
      entry.outcome = outcome;
      entry.resolvedAt = nowIso();
      if (Number.isFinite(context.price)) entry.priceResolved = context.price;
      if (raw.lesson) entry.lesson = sanitiseText(raw.lesson);
      resolved.push(entry);
    }

    return { added, removed, resolved };
  });
}

/** Manual add from the UI — same path, tagged as human-written. */
async function add(raw, context = {}) {
  const result = await applyWrites({ remember: [raw] }, { ...context, source: 'user' });
  return result.added[0] || null;
}

async function remove(id) {
  return transaction((store) => {
    const at = store.entries.findIndex((e) => e.id === id);
    if (at === -1) return null;
    return store.entries.splice(at, 1)[0];
  });
}

async function clear({ keepRules = true } = {}) {
  return transaction((store) => {
    const before = store.entries.length;
    store.entries = keepRules ? store.entries.filter((e) => e.kind === 'rule') : [];
    return { cleared: before - store.entries.length };
  });
}

module.exports = {
  FILE,
  KINDS: [...KINDS],
  all,
  list,
  recall,
  formatRecall,
  scoreline,
  applyWrites,
  add,
  remove,
  clear,
};
