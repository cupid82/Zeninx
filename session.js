/**
 * The Autotrade session — the only thing in this project that may wake Qwen.
 *
 * Nothing calls the model except tick() below, and tick() returns immediately
 * unless the session is armed. That is the whole point: pressing Autotrade is
 * what makes the model exist. With it off, the chart still renders, /api/price
 * and /api/analysis still answer, and Ollama is never touched.
 *
 * The loop lives here rather than in the browser for three reasons:
 *   - a background tab has its timers clamped to ~1 minute by Chrome, which
 *     would quietly break the shorter intervals
 *   - closing the tab should not silently kill a running session
 *   - paper positions, when they arrive, need to outlive a page load
 *
 * Runs are chained with setTimeout rather than setInterval so a slow run can
 * never stack up behind itself — the next one is scheduled once the last has
 * finished, not on a fixed drumbeat.
 */

const analyst = require('./analyst');

/**
 * The shortest breather between cycles.
 *
 * Runs cannot stack — the next cycle is scheduled only once the last has
 * finished — so this is not a safety limit, just enough of a gap that a
 * back-to-back setting still lets the page poll and the user press stop.
 */
const MIN_GAP_MS = 5_000;
const MAX_RUNS_KEPT = 60;

/** Injected by server.js so this module does not need to know about Ollama. */
let chat = null;

const state = {
  armed: false,
  config: null,
  startedAt: null,
  stoppedAt: null,
  running: false,
  nextRunAt: null,
  lastError: null,
  /** Newest last. `seq` is the cursor the browser polls against. */
  runs: [],
  seq: 0,
  /**
   * Carried between cycles, keyed by symbol. `outcomes` is what happened to
   * that symbol's last run — including every refusal and its reason — and it is
   * the single most direct teaching signal the model gets. `lookup` is the
   * textbook section it asked for, delivered on its next turn.
   *
   * Keyed rather than global because a sweep analyses several symbols in a row:
   * handing BTC's refusals to XAU as "last run's results" would teach the model
   * about a chart it never saw.
   */
  lastOutcomes: {},
  pendingLookup: {},
  /** Which browser tab armed this session; only it may retune. */
  ownerId: null,
  /** Progress through the cycle in flight: { index, total, symbol }. */
  sweep: null,
};

let timer = null;

function configure(chatFn) {
  chat = chatFn;
}

function normaliseConfig(raw = {}, previous = {}) {
  const everyMs = Number(raw.everySeconds) * 1000;

  // Every symbol here is analysed once per cycle, in this order.
  const symbols = Array.isArray(raw.symbols) && raw.symbols.length
    ? [...new Set(raw.symbols.filter(Boolean))].slice(0, 12)
    : previous.symbols || (raw.symbol ? [raw.symbol] : []);

  return {
    symbols,
    symbol: raw.symbol || previous.symbol || symbols[0],
    interval: raw.interval || previous.interval || '15',
    indicators: Array.isArray(raw.indicators) ? raw.indicators : previous.indicators || [],
    think: raw.think === undefined ? previous.think ?? false : Boolean(raw.think),
    // Zero is a real choice — "back to back", which the loop turns into the
    // minimum breather below. Only an unparseable value falls back.
    everyMs: Number.isFinite(everyMs) && everyMs >= 0
      ? everyMs
      : previous.everyMs ?? 300_000,
    // Cleared after the run that consumes it — a focus note is for one run.
    note: raw.note !== undefined ? raw.note : previous.note,
  };
}

function record(entry) {
  state.seq += 1;
  state.runs.push({ seq: state.seq, ...entry });
  if (state.runs.length > MAX_RUNS_KEPT) state.runs.shift();
}

function schedule(delayMs) {
  clearTimeout(timer);
  if (!state.armed) {
    state.nextRunAt = null;
    return;
  }
  state.nextRunAt = new Date(Date.now() + delayMs).toISOString();
  timer = setTimeout(tick, delayMs);
}

/** Every symbol currently being traded, in sweep order. */
function rotation(config = state.config) {
  return config?.symbols?.length ? config.symbols : [config?.symbol].filter(Boolean);
}

/**
 * One symbol, start to finish. Records its own result — including its own
 * failure — so one broken feed cannot take down the rest of the sweep.
 */
async function runOne(symbol, note) {
  const startedAt = Date.now();
  state.lastSymbol = symbol;

  try {
    const { note: _ignored, symbols: _list, ...rest } = state.config;

    const result = await analyst.run(
      {
        ...rest,
        symbol,
        note,
        previousOutcome: state.lastOutcomes[symbol] || [],
        pendingLookup: state.pendingLookup[symbol] || null,
      },
      chat,
    );

    state.lastOutcomes[symbol] = result.outcomes;
    state.pendingLookup[symbol] = result.lookupNext;
    state.lastError = null;
    record({ ok: true, ...result });
  } catch (err) {
    state.lastError = err.message;
    record({
      ok: false,
      at: new Date().toISOString(),
      tookMs: Date.now() - startedAt,
      symbol,
      interval: state.config?.interval,
      error: err.message,
    });
  }
}

/**
 * One cycle: every symbol being traded, one after another.
 *
 * Sequential rather than concurrent because Ollama shares a single compute pool
 * — two requests in flight against a 4B model measured 7.3 tok/s aggregate
 * against 7.1 tok/s for one, so parallelism buys nothing and doubles the KV
 * cache. What makes the sweep feel fast is that each symbol is recorded the
 * moment it finishes, so the feed fills in chart by chart instead of going
 * quiet for the length of the whole cycle.
 */
async function tick() {
  if (!state.armed || state.running) return;

  state.running = true;
  const startedAt = Date.now();
  // The focus note belongs to this cycle, and to every symbol in it.
  const note = state.config.note;

  try {
    const list = rotation();

    for (let i = 0; i < list.length; i += 1) {
      // Disarming mid-sweep lets the symbol in flight finish, then stops.
      if (!state.armed) break;
      state.sweep = { index: i, total: list.length, symbol: list[i] };
      await runOne(list[i], note);
    }
  } finally {
    if (note) state.config.note = undefined;
    state.sweep = null;
    state.running = false;
    // The interval is measured from the start of a cycle, so a sweep that took
    // 60s of a 2-minute setting waits 60s, not another two minutes. A cycle
    // that overran its own interval goes again after the minimum breather.
    const elapsed = Date.now() - startedAt;
    schedule(Math.max(MIN_GAP_MS, state.config.everyMs - elapsed));
  }
}

/** Arm the session and run once immediately. */
function start(raw) {
  const config = normaliseConfig(raw, state.config || {});
  if (!config.symbol) throw new Error('symbol is required to start Autotrade');
  if (!chat) throw new Error('session has no model connection');

  state.config = config;
  state.armed = true;
  // Whoever armed it owns it. Any other tab left open on this page is a
  // spectator — see update().
  state.ownerId = raw.clientId || null;
  state.startedAt = new Date().toISOString();
  state.stoppedAt = null;
  state.lastError = null;
  state.lastOutcomes = {};
  state.pendingLookup = {};
  state.sweep = null;

  schedule(0);
  return status();
}

/**
 * Disarm. A run already in flight is left to finish — it was started while
 * armed, and its memory write belongs to that session — but nothing is
 * scheduled after it.
 */
function stop() {
  state.armed = false;
  state.stoppedAt = new Date().toISOString();
  clearTimeout(timer);
  state.nextRunAt = null;
  return status();
}

/**
 * Change what the armed session is watching, without restarting it. Called
 * when the toolbar changes so the model follows the chart on screen.
 *
 * Only the tab that armed the session may do this. Every open Auto page polls,
 * and without this check a stale tab left open in the background could push its
 * own symbol into a live session — switching instruments underneath a run and
 * silently invalidating the trades either side of it.
 */
function update(raw) {
  if (!state.armed) throw new Error('Autotrade is not running');

  if (state.ownerId && raw.clientId !== state.ownerId) {
    throw new Error('this session was armed from another tab — stop it there, or press Autotrade here to take it over');
  }

  state.config = normaliseConfig(raw, state.config);
  return status();
}

/** @param {number} since only return runs newer than this seq */
function status(since = 0) {
  const list = rotation();

  return {
    armed: state.armed,
    running: state.running,
    ownerId: state.ownerId || null,
    config: state.config,
    /** The symbol being analysed right now, or the one the next cycle opens on. */
    currentSymbol: state.running ? state.sweep?.symbol || state.lastSymbol : list[0] || null,
    /** Where the cycle in flight has got to, for the progress line. */
    sweep: state.sweep,
    rotation: list,
    startedAt: state.startedAt,
    stoppedAt: state.stoppedAt,
    nextRunAt: state.nextRunAt,
    lastError: state.lastError,
    seq: state.seq,
    runs: state.runs.filter((r) => r.seq > since),
  };
}

module.exports = { configure, start, stop, update, status, MIN_GAP_MS };
