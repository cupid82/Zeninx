/**
 * Auto mode — chart on the left, Google working on the right.
 *
 * The toolbar is the single control surface for both: switching a symbol,
 * timeframe or indicator rebuilds the TradingView widget *and* changes what
 * server-side gets computed and handed to the model, so the two never drift
 * apart. That matters because the widget is a cross-origin iframe — this page
 * cannot read anything out of it, so the only way the model and the screen
 * agree is if both are driven from the same state.
 *
 * Everything the model does happens in server.js / analyst.js. This file starts
 * runs, renders what came back, and edits the memory file through /api/memory.
 */

/* ---------------- state ---------------- */

const WATCHLIST = [
  '###CRYPTO',
  'CRYPTO:ADAUSD', 'CRYPTO:BTCUSD', 'CRYPTO:ETHUSD', 'CRYPTO:SHIBUSD',
  'CRYPTO:SOLUSD', 'CRYPTO:SUIUSD', 'CRYPTO:XRPUSD',
  '###FOREX',
  'FX:EURUSD', 'FX:GBPUSD', 'OANDA:USDCNH', 'FX_IDC:USDINR', 'FX:USDJPY',
  'OANDA:XAUUSD',
];

const INTERVALS = [
  { code: '1', label: '1m' },
  { code: '5', label: '5m' },
  { code: '15', label: '15m' },
  { code: '30', label: '30m' },
  { code: '60', label: '1h' },
  { code: '240', label: '4h' },
  { code: 'D', label: '1D' },
  { code: 'W', label: '1W' },
];

/**
 * Indicator id -> the TradingView study it draws and the name market.js knows
 * it by. One list drives both, so a chip can never light up on the chart
 * without the matching numbers reaching the model.
 */
const INDICATORS = [
  { id: 'ema', label: 'EMA', study: 'MAExp@tv-basicstudies' },
  { id: 'sma', label: 'SMA', study: 'MASimple@tv-basicstudies' },
  { id: 'rsi', label: 'RSI', study: 'RSI@tv-basicstudies' },
  { id: 'macd', label: 'MACD', study: 'MACD@tv-basicstudies' },
  { id: 'bb', label: 'Bollinger', study: 'BB@tv-basicstudies' },
  { id: 'atr', label: 'ATR', study: 'ATR@tv-basicstudies' },
  { id: 'stoch', label: 'Stoch', study: 'Stochastic@tv-basicstudies' },
  { id: 'volume', label: 'Volume', study: 'Volume@tv-basicstudies' },
];

const SAVED = 'auto-mode-state';

/** Watchlist entries that are real symbols, not "###SECTION" headings. */
const SYMBOLS = WATCHLIST.filter((s) => !s.startsWith('###'));

const state = {
  symbol: 'OANDA:XAUUSD',
  interval: '15',
  style: '1',
  indicators: ['ema', 'rsi'],
  drawings: true,
  /** Which symbols Autotrade analyses each cycle. */
  watch: ['OANDA:XAUUSD'],
  /** 'tv' — the hosted widget. 'trades' — our candles, with the trade lines. */
  chart: 'trades',
  /** Seconds between cycles, 0 for back to back. */
  every: 300,
  think: false,
  ...readSaved(),
};

// An older saved state has no rotation; fall back to whatever is charted.
if (!Array.isArray(state.watch) || !state.watch.length) state.watch = [state.symbol];

function readSaved() {
  try {
    return JSON.parse(localStorage.getItem(SAVED)) || {};
  } catch {
    return {};
  }
}

function persist() {
  localStorage.setItem(SAVED, JSON.stringify(state));
}

/* ---------------- elements ---------------- */

const el = (id) => document.getElementById(id);
const symbolEl = el('symbol');
const intervalsEl = el('intervals');
const styleEl = el('style');
const indicatorsEl = el('indicators');
const statusEl = el('auto-status');
const feedEl = el('feed');
const focusEl = el('focus');

/* ---------------- chart ---------------- */

/**
 * Show whichever chart is selected. Only one is ever built at a time — the
 * TradingView widget is an iframe with a live socket behind it, and leaving one
 * running underneath the trade chart would keep paying for a chart nobody can
 * see.
 */
function renderChart() {
  const tv = el('tv_chart');
  const trade = el('trade_chart');
  const legend = el('trade-legend');

  for (const b of el('chart-mode').querySelectorAll('button')) {
    b.classList.toggle('on', b.dataset.chart === state.chart);
  }

  if (state.chart === 'trades') {
    tv.hidden = true;
    tv.innerHTML = '';
    trade.hidden = false;
    legend.hidden = false;
    renderTradeChart();
    return;
  }

  TradeChart.destroy();
  trade.hidden = true;
  trade.innerHTML = '';
  legend.hidden = true;
  tv.hidden = false;
  renderTradingView();
}

/** Draw our own candles, then hang the account's live trade levels on them. */
async function renderTradeChart() {
  const legend = el('trade-legend');
  legend.innerHTML = '<span class="k-none">loading candles…</span>';

  try {
    const data = await TradeChart.show(el('trade_chart'), state.symbol, state.interval);
    legend.dataset.source = data.source;
    // The lines come from the account, which loadPaper already has in hand.
    loadPaper();
  } catch (err) {
    legend.innerHTML = `<span class="k-none">⚠ ${escapeHtml(err.message)}</span>`;
  }
}

/** Say what is on the chart, in the colours it is drawn in. */
function paintLegend(drawn) {
  const legend = el('trade-legend');
  if (legend.hidden || !drawn) return;

  const sym = state.symbol.split(':').pop();

  legend.innerHTML = drawn.positions || drawn.orders
    ? [
        `<b>${sym}</b>`,
        drawn.positions ? '<span class="key k-entry">entry</span>' : '',
        drawn.positions ? '<span class="key k-stop">stop</span>' : '',
        drawn.positions ? '<span class="key k-target">target</span>' : '',
        drawn.orders ? `<span class="key resting k-resting">${drawn.orders} resting</span>` : '',
      ]
        .filter(Boolean)
        .join('')
    : `<b>${sym}</b><span class="k-none">no trade on this symbol — lines appear the moment Google opens one</span>`;
}

/**
 * The hosted widget takes its studies at construction time and exposes no way
 * to add one afterwards, so every toolbar change tears it down and rebuilds.
 */
function renderTradingView() {
  const container = el('tv_chart');
  container.innerHTML = '';

  new TradingView.widget({
    container_id: 'tv_chart',
    symbol: state.symbol,
    interval: state.interval,
    autosize: true,
    timezone: 'Etc/UTC',
    locale: 'en',

    theme: 'dark',
    style: state.style,
    backgroundColor: '#0d1117',
    gridColor: 'rgba(255, 255, 255, 0.06)',
    toolbar_bg: '#0d1117',

    studies: INDICATORS.filter((i) => state.indicators.includes(i.id)).map((i) => i.study),
    watchlist: WATCHLIST,

    allow_symbol_change: true,
    withdateranges: true,
    // The drawing palette is TradingView's own, inside the iframe. All this
    // button can do is show or hide it.
    hide_side_toolbar: !state.drawings,
    hide_top_toolbar: false,
    save_image: false,
    enable_publishing: false,
    details: false,
    hotlist: false,
    calendar: false,

    support_host: 'https://www.tradingview.com',
  });
}

/* ---------------- toolbar ---------------- */

function buildToolbar() {
  symbolEl.innerHTML = '';
  let group = null;
  for (const item of WATCHLIST) {
    if (item.startsWith('###')) {
      group = document.createElement('optgroup');
      group.label = item.slice(3);
      symbolEl.appendChild(group);
      continue;
    }
    const option = document.createElement('option');
    option.value = item;
    option.textContent = item.split(':').pop();
    (group || symbolEl).appendChild(option);
  }
  symbolEl.value = state.symbol;

  intervalsEl.innerHTML = INTERVALS.map(
    (i) => `<button type="button" data-interval="${i.code}">${i.label}</button>`,
  ).join('');

  indicatorsEl.innerHTML = INDICATORS.map(
    (i) => `<button type="button" class="chip" data-indicator="${i.id}">${i.label}</button>`,
  ).join('');

  styleEl.value = state.style;

  // The cycle controls live outside `state`'s toolbar section but are just as
  // much a preference — without this they silently reset to the markup default
  // on every reload, and a chosen interval never survives a refresh.
  el('every').value = String(state.every);
  el('think').checked = Boolean(state.think);

  paintToolbar();
}

function paintToolbar() {
  for (const b of intervalsEl.querySelectorAll('button')) {
    b.classList.toggle('on', b.dataset.interval === state.interval);
  }
  for (const b of indicatorsEl.querySelectorAll('button')) {
    b.classList.toggle('on', state.indicators.includes(b.dataset.indicator));
  }
  document.querySelector('[data-tool="draw"]').classList.toggle('on', state.drawings);

  paintWatching();
}

/** The rotation chips, and the one-line summary above them. */
function paintWatching() {
  const label = INTERVALS.find((i) => i.code === state.interval)?.label || state.interval;
  const short = (s) => s.split(':').pop();

  el('watch-chips').innerHTML = SYMBOLS.map(
    (s) =>
      `<button type="button" class="wchip${state.watch.includes(s) ? ' on' : ''}" data-symbol="${s}">${short(s)}</button>`,
  ).join('');

  const names = state.watch.map(short);
  const listed = names.length <= 4 ? names.join(', ') : `${names.slice(0, 3).join(', ')} +${names.length - 3} more`;

  el('watching-summary').innerHTML =
    `<span class="on-label">trading</span> <b>${listed || 'nothing'}</b> on ${label}` +
    `<span class="up-next" id="up-next"></span>` +
    '<span class="on-hint" title="The chart is a cross-origin iframe. Switching symbol inside it — ' +
    'its search box or its own watchlist — cannot be read back, so it does not change what Google ' +
    'trades. Use these chips.">why?</span>';
}

/**
 * Apply a state change: save it, repaint the toolbar, rebuild the chart, and
 * tell a running session about it so the model follows the screen.
 */
function update(changes) {
  Object.assign(state, changes);
  persist();
  paintToolbar();
  renderChart();
  pushConfig();
}

symbolEl.addEventListener('change', () => update({ symbol: symbolEl.value }));
styleEl.addEventListener('change', () => update({ style: styleEl.value }));

el('chart-mode').addEventListener('click', (e) => {
  const which = e.target.dataset.chart;
  if (which && which !== state.chart) update({ chart: which });
});

intervalsEl.addEventListener('click', (e) => {
  const code = e.target.dataset.interval;
  if (code) update({ interval: code });
});

indicatorsEl.addEventListener('click', (e) => {
  const id = e.target.dataset.indicator;
  if (!id) return;
  const on = state.indicators.includes(id);
  update({
    indicators: on ? state.indicators.filter((x) => x !== id) : [...state.indicators, id],
  });
});

/* ---------------- the rotation ---------------- */

/** Changing the rotation must not rebuild the chart — only the chart symbol does. */
function setWatch(next) {
  state.watch = next.length ? next : [state.symbol];
  persist();
  paintWatching();
  pushConfig();
}

el('watch-chips').addEventListener('click', (e) => {
  const symbol = e.target.dataset.symbol;
  if (!symbol) return;
  setWatch(
    state.watch.includes(symbol)
      ? state.watch.filter((s) => s !== symbol)
      : [...state.watch, symbol],
  );
});

el('watching').querySelector('.watch-actions').addEventListener('click', (e) => {
  const which = e.target.dataset.watch;
  if (!which) return;

  if (which === 'all') setWatch([...SYMBOLS]);
  if (which === 'chart') setWatch([state.symbol]);
  if (which === 'crypto') setWatch(SYMBOLS.filter((s) => s.startsWith('CRYPTO:')));
  if (which === 'forex') setWatch(SYMBOLS.filter((s) => !s.startsWith('CRYPTO:')));
});

/* ---------------- drawing tools ---------------- */

el('tools').addEventListener('click', async (e) => {
  const tool = e.target.dataset.tool;
  if (!tool) return;

  if (tool === 'draw') {
    update({ drawings: !state.drawings });
    return;
  }

  // The page cannot read a drawing back out of the iframe, so a level the user
  // wants the model to know about is written straight into its memory instead.
  const noun = tool === 'note' ? 'note' : tool;
  const answer = prompt(
    tool === 'note'
      ? `Note for Google about ${state.symbol}:`
      : `${noun[0].toUpperCase()}${noun.slice(1)} level for ${state.symbol} — price, and why it matters:`,
  );
  if (!answer?.trim()) return;

  const text =
    tool === 'note' ? answer.trim() : `${noun} at ${answer.trim()} (marked on the chart by the user)`;

  await saveMemory({ kind: tool === 'note' ? 'observation' : 'level', text });
  setStatus(`saved ${noun}`, 'idle');
});

/* ---------------- the Autotrade session ---------------- */

/**
 * The loop itself runs on the server — see session.js. This page only arms it,
 * retunes it, and polls for what came back. Google is unreachable until it is
 * armed, so nothing here can wake the model by accident.
 */

const autotradeEl = el('autotrade');

/** Highest run seq already rendered, so polling only fetches what is new. */
let cursor = 0;
let armed = false;

/**
 * Identifies this tab to the server. Every open Auto page polls the same
 * session, so the server only lets the tab that armed it retune it — otherwise
 * a forgotten background tab can push its own symbol into a live session and
 * switch instruments underneath a run.
 */
const clientId =
  sessionStorage.getItem('auto-client') ||
  (() => {
    const id = `c_${Math.random().toString(36).slice(2, 10)}`;
    sessionStorage.setItem('auto-client', id);
    return id;
  })();

/** True when some other tab armed the session — we watch, we do not steer. */
let spectator = false;

function setStatus(text, stateName) {
  statusEl.textContent = text;
  statusEl.dataset.state = stateName;
}

/** What this page wants the session to be watching. */
function sessionConfig() {
  return {
    clientId,
    symbols: state.watch,
    symbol: state.symbol,
    interval: state.interval,
    indicators: state.indicators,
    everySeconds: Number(el('every').value),
    think: el('think').checked,
    note: focusEl.value.trim() || undefined,
  };
}

async function post(action, extra = {}) {
  const res = await fetch('/api/autotrade', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, ...extra }),
  });

  const body = await res.json();
  if (!res.ok) throw new Error(body.error || `${res.status}`);
  return body;
}

function paintArmed(on) {
  armed = on;
  autotradeEl.classList.toggle('on', on);
  autotradeEl.textContent = on ? 'Autotrade ■' : 'Autotrade ▶';
  autotradeEl.title = on ? 'Stop the loop and put Google back to sleep' : 'Wake Google and start the loop';
  document.body.classList.toggle('armed', on);
  feedEl.classList.toggle('asleep', !on);
}

autotradeEl.addEventListener('click', async () => {
  autotradeEl.disabled = true;
  try {
    if (armed) {
      applyStatus(await post('stop'));
    } else {
      feedEl.querySelector('.sleeping')?.remove();
      applyStatus(await post('start', sessionConfig()));
      focusEl.value = '';
    }
  } catch (err) {
    addError(err.message);
    setStatus('error', 'error');
  } finally {
    autotradeEl.disabled = false;
  }
});

// Retune a live session rather than restarting it, so switching symbol or
// timeframe mid-loop keeps Google pointed at what is on screen. A spectator tab
// stays quiet — its toolbar drives its own chart and nothing else.
async function pushConfig() {
  if (!armed || spectator) return;
  try {
    applyStatus(await post('update', sessionConfig()));
  } catch {
    // A session that stopped underneath us is picked up by the next poll.
  }
}

el('every').addEventListener('change', () => {
  state.every = Number(el('every').value);
  persist();
  pushConfig();
});

el('think').addEventListener('change', () => {
  state.think = el('think').checked;
  persist();
  pushConfig();
});

/* ---------------- polling ---------------- */

const countdown = (iso) => Math.max(0, Math.round((new Date(iso) - Date.now()) / 1000));

/** "45s", "2m 55s", "15m" — a raw 209s is a number you have to do sums on. */
function clockish(totalSeconds) {
  if (totalSeconds < 60) return `${totalSeconds}s`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return seconds ? `${minutes}m ${seconds}s` : `${minutes}m`;
}

function applyStatus(status) {
  spectator = Boolean(status.armed && status.ownerId && status.ownerId !== clientId);
  paintArmed(status.armed);

  // start / stop / update all reply with the session's full run list, so the
  // cursor is filtered here rather than trusted from the response — otherwise
  // every button press re-renders every run it has already seen.
  const fresh = (status.runs || []).filter((r) => r.seq > cursor);

  for (const run of fresh) {
    if (run.ok) addRun(run);
    else addError(run.error, run.at);
  }

  if (fresh.length) {
    cursor = Math.max(cursor, ...fresh.map((r) => r.seq));
    // A run can have opened, closed or drawn something — refresh whatever is on screen.
    loadPaper();
    if (!el('memory').hidden) loadMemory();
    if (!el('drawings').hidden) loadDrawings();
  }

  const where = spectator ? ' · armed in another tab' : '';
  const now = status.currentSymbol?.split(':').pop();

  // How far through the cycle it is — every watched symbol gets analysed each
  // time round, so "2/4" is the useful thing to show, not just a symbol name.
  const sweep = status.sweep;
  const progress = sweep ? ` (${sweep.index + 1}/${sweep.total})` : '';

  const upNext = el('up-next');
  if (upNext) {
    upNext.textContent = status.armed && now
      ? status.running ? `· reading ${now}${progress}` : `· next cycle starts on ${now}`
      : '';
  }

  if (!status.armed) {
    setStatus(status.running ? 'finishing last run…' : 'asleep', status.running ? 'busy' : 'asleep');
  } else if (status.running) {
    setStatus(`reading ${now || 'chart'}${progress}…${where}`, 'busy');
  } else if (status.nextRunAt) {
    const count = (status.rotation || []).length;
    const charts = count > 1 ? `${count} charts` : 'next cycle';
    const wait = countdown(status.nextRunAt);

    // Back to back has no wait worth counting down — saying "in 4s" over and
    // over reads like something is stuck.
    setStatus(
      status.config?.everyMs === 0
        ? `awake · ${charts}, back to back${where}`
        : `awake · ${charts}, next in ${clockish(wait)}${where}`,
      'idle',
    );
  } else {
    setStatus(`awake${where}`, 'idle');
  }
}

async function poll() {
  try {
    applyStatus(await (await fetch(`/api/autotrade?since=${cursor}`)).json());
  } catch {
    setStatus('server unreachable', 'error');
  }
}

poll();
setInterval(poll, 2000);

/**
 * The account ticks independently of the run loop. A position opened once every
 * few minutes still has a P&L that moves every second, and the feed should show
 * that rather than a number frozen at the moment of entry.
 */
setInterval(() => {
  if (!document.hidden) loadPaper();
}, 5000);

// New candles, on the server's own cache interval — anything faster is served
// from that cache and just burns a request.
setInterval(() => {
  if (!document.hidden && TradeChart.live) TradeChart.refresh().catch(() => {});
}, 20_000);

document.addEventListener('visibilitychange', () => {
  if (!document.hidden) loadPaper();
});

/* ---------------- feed ---------------- */

const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

/** Classify an outcome line so refusals and fills stand out from routine writes. */
function outcomeClass(line) {
  if (line.startsWith('REFUSED')) return 'o-refused';
  if (line.startsWith('OPENED')) return 'o-opened';
  if (line.startsWith('STOPPED OUT') || line.startsWith('TARGET HIT') || line.startsWith('closed')) return 'o-closed';
  return 'o-other';
}

function addRun(run) {
  const card = document.createElement('article');
  card.className = 'run';

  // A run that opened a trade carries a live ticker for it — see paintTickers.
  if (run.opened) card.dataset.position = run.opened.id;

  const did = (run.outcomes || []).map(
    (line) => `<li class="${outcomeClass(line)}">${escapeHtml(line)}</li>`,
  );

  const ticker = run.opened
    ? `<div class="ticker" data-for="${run.opened.id}">
         <div class="tick-row">
           <span class="dir" data-dir="${run.opened.direction}">${run.opened.direction}</span>
           <span class="tick-size">${run.opened.size} ${run.opened.unit}</span>
           <span class="tick-live">live</span>
         </div>
         <div class="tick-row nums">
           <span>entry <b>${run.opened.entry_price}</b></span>
           <span>now <b class="t-price">—</b></span>
           <span>stop <b>${run.opened.stop_price}</b></span>
           ${run.opened.target_price ? `<span>target <b>${run.opened.target_price}</b></span>` : ''}
         </div>
         <div class="tick-row pnl-row">
           <span class="t-pnl" data-dir="">—</span>
           <span class="t-r"></span>
           <span class="t-risk">risking $${run.opened.risk_currency}</span>
         </div>
       </div>`
    : '';

  const wrote = [
    ...run.writes.added.map((e) => `<li class="w-add"><b>${e.kind}</b> ${escapeHtml(e.text)}</li>`),
    ...run.writes.resolved.map(
      (e) =>
        `<li class="w-res"><b>${e.outcome}</b> ${escapeHtml(e.text)}` +
        (e.lesson ? ` — ${escapeHtml(e.lesson)}` : '') +
        '</li>',
    ),
    ...run.writes.removed.map((id) => `<li class="w-del">forgot ${id}</li>`),
  ];

  card.innerHTML = `
    <header>
      <span class="bias" data-bias="${run.bias}">${run.bias}</span>
      <span class="sym">${run.symbol} ${run.interval}</span>
      ${run.confidence != null ? `<span class="conf">${Math.round(run.confidence * 100)}%</span>` : ''}
      <time>${clock(run.at)}</time>
    </header>
    <p>${escapeHtml(run.summary)}</p>
    ${ticker}
    ${did.length ? `<ul class="did">${did.join('')}</ul>` : '<p class="wrote-none">no action taken</p>'}
    ${wrote.length ? `<ul class="wrote">${wrote.join('')}</ul>` : ''}
    ${run.lookupNext ? `<p class="lookup">asked to read next: “${escapeHtml(run.lookupNext)}”</p>` : ''}
  `;

  feedEl.prepend(card);
  while (feedEl.children.length > 40) feedEl.lastElementChild.remove();
}

/**
 * Update every live ticker in the feed from the current account snapshot.
 *
 * A trade card keeps ticking while the position is open, then freezes on its
 * closed result — so scrolling back through the feed shows how each trade
 * actually ended, not a stale number from the moment it was opened.
 */
function paintTickers(account) {
  const open = Object.fromEntries(account.positions.map((p) => [p.id, p]));
  const done = Object.fromEntries(account.journal.map((t) => [t.id, t]));

  for (const el of document.querySelectorAll('.ticker')) {
    const id = el.dataset.for;
    const live = open[id];
    const closed = done[id];

    const priceEl = el.querySelector('.t-price');
    const pnlEl = el.querySelector('.t-pnl');
    const rEl = el.querySelector('.t-r');
    const flag = el.querySelector('.tick-live');

    if (live) {
      const dir = live.open_pnl === null ? '' : live.open_pnl >= 0 ? 'up' : 'down';
      priceEl.textContent = live.current_price ?? '—';
      pnlEl.textContent = live.open_pnl === null ? '—' : money(live.open_pnl);
      pnlEl.dataset.dir = dir;
      rEl.textContent = live.open_r === null ? '' : rval(live.open_r);
      rEl.dataset.dir = dir;
      continue;
    }

    if (closed) {
      const dir = closed.r_multiple >= 0 ? 'up' : 'down';
      el.classList.add('closed');
      flag.textContent = closed.exit_reason;
      priceEl.textContent = closed.exit_price;
      pnlEl.textContent = money(closed.pnl_currency);
      pnlEl.dataset.dir = dir;
      rEl.textContent = rval(closed.r_multiple);
      rEl.dataset.dir = dir;
    }
  }
}

function addError(message, at = new Date().toISOString()) {
  const card = document.createElement('article');
  card.className = 'run error';
  card.innerHTML = `<header><time>${clock(at)}</time></header><p>⚠ ${escapeHtml(message)}</p>`;
  feedEl.prepend(card);
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

/* ---------------- memory ---------------- */

async function saveMemory(entry) {
  const res = await fetch('/api/memory', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...entry, symbol: state.symbol, interval: state.interval }),
  });
  if (!res.ok) throw new Error((await res.json()).error || 'could not save');
  if (!el('memory').hidden) loadMemory();
}

async function loadMemory() {
  const params = new URLSearchParams();
  const kind = el('mem-kind').value;
  if (kind) params.set('kind', kind);
  if (el('mem-mine').checked) params.set('symbol', state.symbol.split(':').pop());

  const listEl = el('mem-list');
  try {
    const data = await (await fetch(`/api/memory?${params}`)).json();

    el('mem-meta').textContent =
      `${data.count} entries in ${data.file} · last written ${data.updated ? clock(data.updated) : 'never'}`;

    listEl.innerHTML =
      data.entries
        .map(
          (e) => `
      <div class="mem" data-id="${e.id}">
        <header>
          <span class="kind" data-kind="${e.kind}">${e.kind}</span>
          ${e.symbol ? `<span class="sym">${e.symbol}</span>` : ''}
          ${e.outcome ? `<span class="outcome" data-outcome="${e.outcome}">${e.outcome}</span>` : ''}
          <time>${new Date(e.at).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</time>
          <button type="button" class="del" title="Delete">×</button>
        </header>
        <p>${escapeHtml(e.text)}</p>
        ${e.lesson ? `<p class="lesson">→ ${escapeHtml(e.lesson)}</p>` : ''}
      </div>`,
        )
        .join('') || '<p class="mem-empty">Nothing stored yet. Run Auto and it will start writing.</p>';
  } catch (err) {
    listEl.innerHTML = `<p class="mem-empty">⚠ ${escapeHtml(err.message)}</p>`;
  }
}

el('mem-list').addEventListener('click', async (e) => {
  if (!e.target.classList.contains('del')) return;
  const id = e.target.closest('.mem').dataset.id;
  await fetch(`/api/memory?id=${encodeURIComponent(id)}`, { method: 'DELETE' });
  loadMemory();
});

el('mem-refresh').addEventListener('click', loadMemory);
el('mem-kind').addEventListener('change', loadMemory);
el('mem-mine').addEventListener('change', loadMemory);

/* ---------------- paper account ---------------- */

const money = (v) => (v >= 0 ? '' : '−') + '$' + Math.abs(Number(v || 0)).toFixed(2);
const rval = (v) => (v === null || v === undefined ? '—' : `${v >= 0 ? '+' : ''}${v}R`);

async function loadPaper() {
  let account;
  try {
    account = await (await fetch('/api/paper')).json();
  } catch {
    return;
  }

  // Live numbers first — the feed tickers are what the eye goes to.
  paintTickers(account);

  // Then the same trade, as lines on the chart. Runs on every account refresh,
  // so a stop the model moves mid-trade slides on screen within a few seconds.
  if (TradeChart.live) paintLegend(TradeChart.levels(account));

  const m = account.metrics;
  const pnl = account.equity - m.startingBalance;

  // Equity is balance + unrealised. With nothing open the two are the same, and
  // the figure genuinely cannot move — saying so beats looking broken.
  const idle = !account.positions.length && !account.orders.length && !m.trades;

  el('account').innerHTML = `
    <div class="acct-main">
      <span class="equity">${money(account.equity)}</span>
      <span class="pnl" data-dir="${pnl >= 0 ? 'up' : 'down'}">${pnl >= 0 ? '+' : ''}${money(pnl)} (${m.returnPct}%)</span>
      ${
        account.positions.length
          ? `<span class="float" data-dir="${account.unrealised >= 0 ? 'up' : 'down'}"
                   title="Unrealised — moves with price while a position is open">
               ${account.unrealised >= 0 ? '+' : ''}${money(account.unrealised)} open
             </span>`
          : ''
      }
    </div>
    <div class="acct-stats">
      <span title="Expectancy — mean R-multiple. The number that decides everything.">E ${m.expectancyR === null ? '—' : rval(m.expectancyR)}</span>
      <span title="Closed trades">${m.trades} trades</span>
      ${m.winRate !== null ? `<span title="Win rate — on its own this tells you nothing">${m.winRate}% W</span>` : ''}
      ${m.adherence !== null ? `<span title="Rule adherence. Below 90% and the expectancy means nothing." data-warn="${m.adherence < 90}">${m.adherence}% rules</span>` : ''}
      ${account.positions.length ? `<span title="Risk currently at work">${account.positions.length} open · ${money(account.openRisk)} at risk</span>` : ''}
      ${account.orders.length ? `<span title="Orders waiting to fill">${account.orders.length} resting</span>` : ''}
    </div>
    ${
      idle
        ? '<p class="acct-idle">Balance moves when a trade closes. Nothing has been opened yet — ' +
          'most runs are meant to pass, so this can sit still for a while.</p>'
        : ''
    }`;

  // Resting orders sit above open positions — they are the next thing to happen.
  el('order-list').innerHTML = account.orders.length
    ? `<h4 class="sub">Resting orders</h4>` +
      account.orders
        .map(
          (o) => `
      <div class="order" data-id="${o.id}">
        <header>
          <span class="otype" data-side="${o.side}">${o.side} ${o.type}</span>
          <span class="sym">${o.symbol} ${o.timeframe}</span>
          <span class="waiting">${o.bars_left} bars left</span>
          <button type="button" class="cancel-order" title="Cancel this order">cancel</button>
        </header>
        <p class="pos-line">
          at ${o.entry} · stop ${o.stop_price}${o.target_price ? ` · target ${o.target_price} (${o.planned_rr}R)` : ''}
          ${o.current_price !== null ? ` · price now ${o.current_price}` : ''}
        </p>
        <p class="pos-line dim">"${escapeHtml(o.setup_tag)}" — ${escapeHtml(o.note)}</p>
      </div>`,
        )
        .join('')
    : '';

  // Positions
  el('pos-list').innerHTML = account.positions.length
    ? `<h4 class="sub">Open positions</h4>` + account.positions
        .map(
          (p) => `
      <div class="pos" data-id="${p.id}">
        <header>
          <span class="dir" data-dir="${p.direction}">${p.direction}</span>
          <span class="sym">${p.size} ${p.unit} ${p.symbol} ${p.timeframe}</span>
          ${p.open_r !== null ? `<span class="open-r" data-dir="${p.open_r >= 0 ? 'up' : 'down'}">${rval(p.open_r)}</span>` : ''}
          <button type="button" class="close-pos" title="Close at market">close</button>
        </header>
        <p class="pos-line">
          entry ${p.entry_price} · stop ${p.stop_price}${p.target_price ? ` · target ${p.target_price}` : ' · no target'}
          ${p.planned_rr ? ` · ${p.planned_rr}R planned` : ''} · risking ${money(p.risk_currency)}
        </p>
        <p class="pos-line dim">MAE ${rval(p.mae_r)} · MFE ${rval(p.mfe_r)} · "${escapeHtml(p.setup_tag)}"${p.stop_moved ? ` · stop moved ${p.stop_moved}×` : ''}</p>
        ${p.note ? `<p class="pos-line dim">${escapeHtml(p.note)}</p>` : ''}
      </div>`,
        )
        .join('')
    : account.orders.length
      ? ''
      : '<p class="mem-empty">Nothing open and nothing resting.</p>';

  el('cfg-balance').value = m.startingBalance;
  el('cfg-risk').value = (account.config.riskPct * 100).toFixed(2);
  el('cfg-maxpos').value = account.config.maxOpenPositions;
  el('cfg-balance').disabled = m.trades > 0 || account.positions.length > 0;

  // Journal + metrics
  el('metrics').innerHTML = `
    <div class="metrics">
      <div><b>${m.expectancyR === null ? '—' : rval(m.expectancyR)}</b><span>expectancy</span></div>
      <div><b>${m.totalR >= 0 ? '+' : ''}${m.totalR}R</b><span>total</span></div>
      <div><b>${m.profitFactor ?? '—'}</b><span>profit factor</span></div>
      <div><b>${m.maxDrawdownR}R</b><span>max drawdown</span></div>
      <div><b>${m.avgWinR ?? '—'}</b><span>avg win</span></div>
      <div><b>${m.avgLossR ?? '—'}</b><span>avg loss</span></div>
      <div><b>${m.avgMae ?? '—'}</b><span>avg MAE</span></div>
      <div><b>${m.avgMfe ?? '—'}</b><span>avg MFE</span></div>
    </div>
    <p class="verdict">${escapeHtml(m.verdict)}</p>`;

  el('journal-list').innerHTML = account.journal.length
    ? account.journal
        .map(
          (t) => `
      <div class="trade" data-r="${t.r_multiple >= 0 ? 'win' : 'loss'}">
        <header>
          <span class="dir" data-dir="${t.direction}">${t.direction}</span>
          <span class="sym">${t.symbol} ${t.timeframe}</span>
          <span class="r" data-dir="${t.r_multiple >= 0 ? 'up' : 'down'}">${rval(t.r_multiple)}</span>
          <time>${new Date(t.closed_utc).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</time>
        </header>
        <p class="pos-line">
          ${t.entry_price} → ${t.exit_price} (${t.exit_reason}) · ${money(t.pnl_currency)}
          · MAE ${t.mae}R MFE ${t.mfe}R
          ${t.followed_rules ? '' : '<span class="broke">broke rules</span>'}
        </p>
        <p class="pos-line dim">"${escapeHtml(t.setup_tag)}" — ${escapeHtml(t.note)}</p>
      </div>`,
        )
        .join('')
    : '<p class="mem-empty">No closed trades yet.</p>';
}

el('pos-list').addEventListener('click', async (e) => {
  if (!e.target.classList.contains('close-pos')) return;
  const id = e.target.closest('.pos').dataset.id;
  e.target.disabled = true;
  await fetch('/api/paper', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'close', id }),
  });
  loadPaper();
});

el('order-list').addEventListener('click', async (e) => {
  if (!e.target.classList.contains('cancel-order')) return;
  const id = e.target.closest('.order').dataset.id;
  e.target.disabled = true;
  await fetch('/api/paper', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'cancel', id }),
  });
  loadPaper();
});

el('cfg-save').addEventListener('click', async () => {
  const res = await fetch('/api/paper', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      action: 'config',
      startingBalance: Number(el('cfg-balance').value),
      riskPct: Number(el('cfg-risk').value) / 100,
      maxOpenPositions: Number(el('cfg-maxpos').value),
    }),
  });
  el('cfg-msg').textContent = res.ok ? 'Saved.' : 'Could not save.';
  loadPaper();
});

/* ---------------- drawings ---------------- */

async function loadDrawings() {
  const params = new URLSearchParams({ symbol: state.symbol, interval: state.interval });
  try {
    const data = await (await fetch(`/api/drawings?${params}`)).json();
    const byId = Object.fromEntries(data.evaluated.map((e) => [e.id, e]));
    const mine = data.objects.filter((o) => byId[o.id]);

    el('draw-meta').textContent =
      `${mine.length}/${data.max} objects on ${state.symbol.split(':').pop()} — ` +
      'Google draws in numbers; the chart above shows TradingView\'s own drawings, not these.';

    el('draw-list').innerHTML = mine.length
      ? mine
          .map((o) => {
            const e = byId[o.id];
            const detail =
              e.type === 'ray' ? `${e.level} — ${e.side}, ${e.distanceAtr?.toFixed(1) ?? '?'} ATR away`
              : e.type === 'zone' ? `${e.low}–${e.high} — ${e.inside ? 'price inside' : `${e.side}, ${e.distanceAtr?.toFixed(1) ?? '?'} ATR away`}`
              : e.type === 'trendline' ? `worth ${e.valueNow} now — ${e.side}, ${e.touches} touches`
              : `nearest ${e.nearest.ratio} at ${e.nearest.price}`;

            return `
        <div class="draw" data-id="${o.id}">
          <header>
            <span class="kind" data-kind="${o.type}">${o.type}</span>
            <span class="sym">${escapeHtml(o.name)}</span>
            <time>${new Date(o.at).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</time>
            <button type="button" class="del" title="Delete">×</button>
          </header>
          <p class="pos-line">${escapeHtml(detail)}</p>
          ${o.note ? `<p class="pos-line dim">${escapeHtml(o.note)}</p>` : ''}
          ${e.stale ? `<p class="pos-line stale">⚠ ${escapeHtml(e.stale)}</p>` : ''}
        </div>`;
          })
          .join('')
      : '<p class="mem-empty">Google has not drawn anything on this symbol yet.</p>';
  } catch (err) {
    el('draw-list').innerHTML = `<p class="mem-empty">⚠ ${escapeHtml(err.message)}</p>`;
  }
}

el('draw-list').addEventListener('click', async (e) => {
  if (!e.target.classList.contains('del')) return;
  const id = e.target.closest('.draw').dataset.id;
  await fetch(`/api/drawings?id=${encodeURIComponent(id)}`, { method: 'DELETE' });
  loadDrawings();
});

/* ---------------- tabs ---------------- */

const TABS = ['feed', 'positions', 'journal', 'drawings', 'memory'];

function showTab(tab) {
  for (const b of document.querySelectorAll('.tabs button')) b.classList.toggle('on', b.dataset.tab === tab);
  for (const id of TABS) el(id).hidden = id !== tab;

  if (tab === 'memory') loadMemory();
  if (tab === 'drawings') loadDrawings();
  if (tab === 'positions' || tab === 'journal') loadPaper();
}

document.querySelector('.tabs').addEventListener('click', (e) => {
  if (e.target.dataset.tab) showTab(e.target.dataset.tab);
});

/* ---------------- resizable split ---------------- */

(function initDivider() {
  const divider = el('auto-divider');
  const chart = el('chart-stack');
  let dragging = false;

  divider.addEventListener('mousedown', (e) => {
    dragging = true;
    document.body.classList.add('dragging');
    e.preventDefault();
  });

  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const bounds = divider.parentElement.getBoundingClientRect();
    const pct = Math.min(85, Math.max(30, ((e.clientX - bounds.left) / bounds.width) * 100));
    chart.style.flex = `0 0 ${pct}%`;
  });

  window.addEventListener('mouseup', () => {
    dragging = false;
    document.body.classList.remove('dragging');
  });
})();

/* ---------------- go ---------------- */

buildToolbar();
renderChart();

feedEl.innerHTML =
  '<p class="sleeping">Google is asleep. Nothing reaches the model, no trade is placed and ' +
  'nothing is written to memory until you press <b>Autotrade</b>.</p>';

loadPaper();
