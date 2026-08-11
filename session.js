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

/** Below this the model would still be answering the previous run. */
const MIN_EVERY_MS = 30_000;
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
   * Carried between runs. `outcomes` is what happened to the last run's
   * actions — including every refusal and its reason — and it is the single
   * most direct teaching signal the model gets. `lookup` is the textbook
   * section it asked for, delivered on the following run.
   */
  lastOutcomes: [],
  pendingLookup: null,
  /** Which browser tab armed this session; only it may retune. */
  ownerId: null,
  /** Position in the symbol rotation. */
  cursor: 0,
};

let timer = null;

function configure(chatFn) {
  chat = chatFn;
}

function normaliseConfig(raw = {}, previous = {}) {
  const everyMs = Number(raw.everySeconds) * 1000;

  // The rotation. One symbol is analysed per run, then the next — a 4B model
  // takes 40-90s per chart, so analysing a whole watchlist every cycle would
  // put minutes between a symbol and the next look at it. Round-robin keeps
  // each individual look fast and gives every symbol a regular turn.
  const symbols = Array.isArray(raw.symbols) && raw.symbols.length
    ? [...new Set(raw.symbols.filter(Boolean))].slice(0, 12)
    : previous.symbols || (raw.symbol ? [raw.symbol] : []);

  return {
    symbols,
    symbol: raw.symbol || previous.symbol || symbols[0],
    interval: raw.interval || previous.interval || '15',
    indicators: Array.isArray(raw.indicators) ? raw.indicators : previous.indicators || [],
    think: raw.think === undefined ? previous.think ?? false : Boolean(raw.think),
    everyMs: Number.isFinite(everyMs) && everyMs > 0
      ? Math.max(MIN_EVERY_MS, everyMs)
      : previous.everyMs || 300_000,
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

/** One pass of the loop. The only path to the model in this codebase. */
async function tick() {
  if (!state.armed || state.running) return;

  state.running = true;
  const startedAt = Date.now();

  try {
    const { note, symbols, ...rest } = state.config;

    // Whose turn it is. Advancing before the run rather than after means a run
    // that throws does not pin the rotation on the symbol that broke.
    const list = symbols?.length ? symbols : [state.config.symbol];
    const symbol = list[state.cursor % list.length];
    state.cursor = (state.cursor + 1) % list.length;
    state.lastSymbol = symbol;

    const result = await analyst.run(
      {
        ...rest,
        symbol,
        note,
        previousOutcome: state.lastOutcomes,
        pendingLookup: state.pendingLookup,
      },
      chat,
    );

    // A focus note applies to the run that consumed it, not to every run after.
    if (note) state.config.note = undefined;

    state.lastOutcomes = result.outcomes;
    state.pendingLookup = result.lookupNext;
    state.lastError = null;
    record({ ok: true, ...result });
  } catch (err) {
    state.lastError = err.message;
    record({
      ok: false,
      at: new Date().toISOString(),
      tookMs: Date.now() - startedAt,
      symbol: state.lastSymbol || state.config?.symbol,
      interval: state.config?.interval,
      error: err.message,
    });
  } finally {
    state.running = false;
    // A run that overran its own interval goes again after a short breather
    // rather than immediately.
    const elapsed = Date.now() - startedAt;
    schedule(Math.max(5_000, state.config.everyMs - elapsed));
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
  state.lastOutcomes = [];
  state.pendingLookup = null;
  // Start the rotation at the top, so "up next" is predictable after arming.
  state.cursor = 0;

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
  const list = state.config?.symbols?.length ? state.config.symbols : [state.config?.symbol].filter(Boolean);

  return {
    armed: state.armed,
    running: state.running,
    ownerId: state.ownerId || null,
    config: state.config,
    /** The symbol being analysed right now, or the one due next. */
    currentSymbol: state.running ? state.lastSymbol : list[state.cursor % (list.length || 1)] || null,
    rotation: list,
    startedAt: state.startedAt,
    stoppedAt: state.stoppedAt,
    nextRunAt: state.nextRunAt,
    lastError: state.lastError,
    seq: state.seq,
    runs: state.runs.filter((r) => r.seq > since),
  };
}

module.exports = { configure, start, stop, update, status, MIN_EVERY_MS };
