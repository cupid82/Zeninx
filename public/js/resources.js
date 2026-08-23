/**
 * Resources mode — how your strategies did on one chart.
 *
 * The whole page is about a single selection: one symbol, one timeframe. Press
 * Start and every strategy in Strategy mode is replayed over exactly that
 * series — 28 strategies in, 28 results out. Change the chart and the board
 * changes with it, because a verdict is only ever about the market it was
 * measured on.
 *
 * Everything here talks to the Python brain through `/api/brain/*`, which the
 * Node server proxies so the page only ever calls its own origin. Nothing on
 * this page reaches the model: downloading candles and replaying a strategy are
 * deterministic work, and neither should wait behind a 4B model generating at
 * seven tokens a second.
 *
 * The long jobs are started with a POST that returns a job id immediately, then
 * followed by polling /jobs. Polling only runs while something is actually in
 * flight, so an idle page is silent.
 */

const $ = (id) => document.getElementById(id);

const api = async (route, options) => {
  try {
    const res = await fetch(`/api/brain${route}`, options);
    return await res.json();
  } catch (err) {
    return { error: err.message };
  }
};

const post = (route) => api(route, { method: 'POST' });

/** Escape anything that came from a file on disk before it becomes markup. */
const esc = (value) =>
  String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[c]);

const num = (value, digits = 2) =>
  Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : '—';

const count = (value) => (Number(value) || 0).toLocaleString();

/** R-multiples read better with an explicit sign, and colour carries the rest. */
const signed = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return '<span class="res-flat">—</span>';
  const cls = n > 0 ? 'res-up' : n < 0 ? 'res-down' : 'res-flat';
  return `<span class="${cls}">${n > 0 ? '+' : ''}${n.toFixed(3)}R</span>`;
};

/* ---------------- state ---------------- */

let charts = [];   // the watchlist, with what is downloaded
let board = null;  // the last scoreboard, so a row can open without refetching
let picked = { symbol: 'BTCUSD', interval: '15' };
let polling = null;

/** The chart currently selected, as the watchlist knows it. */
const chosen = () =>
  charts.find((c) => c.symbol === picked.symbol && c.interval === picked.interval);

/* ---------------- brain status ---------------- */

async function loadStatus() {
  const [health, record] = await Promise.all([api('/health'), api('/record')]);

  if (health.error || !health.ok) {
    $('brain-status').className = 'res-status off';
    $('brain-status').innerHTML =
      'The brain is not running. It starts with the server when Python 3.10+ is installed ' +
      'and can import <code>brain/</code> — everything on this page needs it.';
    return;
  }

  const closed = record?.account?.closed_trades ?? 0;
  const summary = record?.record || {};

  $('brain-status').className = 'res-status on';
  $('brain-status').innerHTML =
    `<b>Live record:</b> ${closed} closed trade${closed === 1 ? '' : 's'}` +
    (summary.n
      ? ` · ${signed(summary.expectancy)} each · ${esc(record.verdict || '')}`
      : ' — not enough to conclude anything yet, which is why this page exists.');
}

/**
 * Where the candles are kept.
 *
 * A working disk store is the default and saying so on every load is noise. A
 * *failing* Mongo config is worth shouting about: the page will otherwise look
 * completely normal while silently reading from somewhere else.
 */
async function loadStore() {
  const state = await api('/store');
  const box = $('store-status');

  if (state.error || (state.backend === 'disk' && state.ok)) {
    box.hidden = true;
    return;
  }

  box.hidden = false;
  if (!state.ok) {
    box.className = 'res-status off';
    box.innerHTML =
      '<b>MongoDB is refusing the connection</b> — candles are being kept on disk instead, so ' +
      'nothing here is broken, it is just local to this machine. Atlas usually does this when ' +
      'the machine\'s IP is not on the project\'s Network Access list. ' +
      `<span class="res-dim">${esc(state.detail)}</span>`;
    return;
  }

  box.className = 'res-status quiet on';
  box.innerHTML = `<b>Candle store:</b> MongoDB · ${esc(state.detail)}`;
}

/* ---------------- the chart picker ---------------- */

async function loadCharts() {
  const payload = await api('/watchlist');
  charts = payload.charts || [];
  if (!charts.length) return;

  const symbols = [...new Set(charts.map((c) => c.symbol))];
  const frames = [...new Set(charts.map((c) => c.interval))];

  $('charts').innerHTML = symbols
    .map(
      (symbol) => `
      <button type="button" class="res-choice ${symbol === picked.symbol ? 'on' : ''}"
              role="radio" aria-checked="${symbol === picked.symbol}"
              data-symbol="${esc(symbol)}">${esc(symbol)}</button>`,
    )
    .join('');

  $('frames').innerHTML = frames
    .map((interval) => {
      const label = charts.find((c) => c.interval === interval)?.label || interval;
      return `
      <button type="button" class="res-choice ${interval === picked.interval ? 'on' : ''}"
              role="radio" aria-checked="${interval === picked.interval}"
              data-interval="${esc(interval)}">${esc(label)}</button>`;
    })
    .join('');

  for (const el of document.querySelectorAll('[data-symbol]')) {
    el.addEventListener('click', () => choose({ symbol: el.dataset.symbol }));
  }
  for (const el of document.querySelectorAll('[data-interval]')) {
    el.addEventListener('click', () => choose({ interval: el.dataset.interval }));
  }

  describeChart();
}

/** Switch chart or timeframe, and reload everything that depends on it. */
async function choose(change) {
  picked = { ...picked, ...change };
  await loadCharts();
  await loadScoreboard();
}

/**
 * What is actually downloaded for this selection.
 *
 * The Yahoo caveat is repeated here rather than buried in a help page, because
 * it decides how much a verdict is worth: two years of BTCUSD 5m is 210,000
 * bars, and the same request for gold returns about two months. A strategy that
 * took 40 trades on gold and 4,000 on BTC has not been tested equally.
 */
function describeChart() {
  const chart = chosen();
  if (!chart) return;

  $('chart-state').textContent = chart.downloaded
    ? `${count(chart.bars)} candles`
    : 'not downloaded yet';

  const yahoo = chart.source === 'yahoo';

  $('chart-note').innerHTML = chart.downloaded
    ? `<b>${esc(chart.symbol)} ${esc(chart.label)}</b> — ${count(chart.bars)} candles, ` +
      `${esc(chart.from)} to ${esc(chart.to)} (${num(chart.days, 0)} days), from ` +
      `${esc(chart.source)}.` +
      (chart.proxy ? ` <span class="res-warn">${esc(chart.proxy)}</span>` : '') +
      // The record carries its own note when the download was truncated. Only
      // explain the cap when it has not already said so, or the line says the
      // same thing twice.
      (chart.note
        ? ` <span class="res-warn">${esc(chart.note)} — a far smaller sample than the crypto
            charts, so read the verdicts accordingly.</span>`
        : yahoo
          ? ' <span class="res-warn">Yahoo caps intraday history at roughly 60 days, so this is ' +
            'a far smaller sample than the crypto charts.</span>'
          : '')
    : `<b>${esc(chart.symbol)} ${esc(chart.label)}</b> has not been downloaded yet. Press ` +
      `<b>Download candles</b> — it comes from ${esc(chart.source)}` +
      (yahoo
        ? ', which serves roughly 60 days of intraday history no matter what is asked for.'
        : ', which serves complete history back to listing.');
}

/* ---------------- the board ---------------- */

/**
 * Every strategy, on the chosen chart, with what it did there.
 *
 * Always one row per strategy whether or not anything has been replayed — a
 * strategy dropping off the list because it has no result would turn this into
 * a list of runs, and the question is about the strategies.
 *
 * Every number is computed in `brain/scoreboard.py` against the same thresholds
 * `stats.describe_edge` uses. Counting verdicts in the browser would be a
 * second opinion on the same question, and the two would drift the first time
 * either changed.
 */
async function loadScoreboard() {
  const query = new URLSearchParams({ symbol: picked.symbol, interval: picked.interval });
  board = await api(`/scoreboard?${query}`);

  if (board.error) {
    $('scoreboard').innerHTML = `<p class="res-empty">${esc(board.error)}</p>`;
    return;
  }

  const { counts, labels, blurbs, order, strategies: rows, totals } = board;

  $('board-title').textContent = `Your strategies on ${board.symbol} ${board.timeframe}`;
  $('score-count').textContent =
    `${board.coded} strategies` +
    (totals.replayed ? ` · ${totals.replayed} replayed` : ' · none replayed yet') +
    (totals.trades ? ` · ${count(totals.trades)} trades` : '');

  // Tiles read best-first, the opposite of the list below them: "does anything
  // work" wants the good news located instantly, and the list wants the
  // failures on top where they can be acted on.
  const tiles = [...order].reverse();

  $('scoreboard').innerHTML = `
    <div class="res-tiles">
      ${tiles
        .map(
          (key) => `
          <div class="res-tile ${esc(key)} ${counts[key] ? '' : 'zero'}" title="${esc(blurbs[key])}">
            <b>${counts[key]}</b>
            <span>${esc(labels[key])}</span>
          </div>`,
        )
        .join('')}
    </div>

    <div class="res-rows res-board">
      ${rows.map(scoreRow).join('')}
    </div>`;

  for (const el of document.querySelectorAll('[data-system]')) {
    el.addEventListener('click', () => openStrategy(el.dataset.system));
  }

  const { min_trades: minTrades, min_t_stat: minT } = board.thresholds;
  const { commission_bps: fee, slippage_bps: slip } = board.costs || {};

  $('score-note').innerHTML =
    `Every row is <b>${esc(board.symbol)} ${esc(board.timeframe)}</b> and nothing else — a ` +
    `verdict is only ever about the chart it was measured on. ` +
    (fee !== undefined
      ? `Charged at <b>${esc(board.market)}</b> rates: ${fee}bp commission and ${slip}bp ` +
        `slippage per leg. A basis point is not the same trade in every market — forex moves ` +
        `about an eighth of what crypto moves as a share of price, so charging it crypto fees ` +
        `would measure the fee rather than the method. `
      : '') +
    `<b>Working</b> means positive ` +
    `expectancy that clears t ≥ ${minT}, the only bucket worth real money. <b>Losing</b> is ` +
    `called on the sign of expectancy alone, deliberately: being wrong about a loser costs a ` +
    `rewrite, being wrong about a winner costs the account. Under ${minTrades} trades no ` +
    `verdict is offered at all.`;

  renderCoverage(board.documented);
}

/** One strategy: the verdict, then the counts that back it. */
function scoreRow(row) {
  // Three different nothings, and conflating them is how a row that could not
  // possibly have traded gets read as a strategy that failed.
  const record = row.trades
    ? `<b>${count(row.trades)}</b> trades ·
       <span class="res-up">${count(row.wins)} won</span> ·
       <span class="res-down">${count(row.losses)} lost</span> ·
       ${num(row.win_rate, 1)}% win rate · ${signed(row.expectancy)} each ·
       PF ${num(row.profit_factor)} · t=${num(row.t_stat)}`
    : row.replayed
      ? `replayed over ${count(row.bars)} candles, never triggered${
          row.needs ? ` — needs ${esc(row.needs)}` : ''
        }`
      : 'not replayed yet — press Start';

  return `
    <div class="res-row res-scored">
      <button type="button" class="res-row-head" data-system="${esc(row.system)}"
              title="${esc(row.description)}">
        <div class="res-row-main">
          <span class="res-pill ${esc(row.verdict)}">${esc(row.label)}</span>
          <b>${esc(row.title)}</b>
          <span class="res-dim">${esc(row.system)}</span>
        </div>
        <div class="res-row-meta">${record}</div>
      </button>
    </div>`;
}

/** Open one strategy: what it is, what it did, and the rules its replay earned. */
function openStrategy(name) {
  const row = (board?.strategies || []).find((s) => s.system === name);
  if (!row) return;

  const section = $('detail-section');
  section.hidden = false;
  $('detail-title').textContent = `${row.title} · ${board.symbol} ${board.timeframe}`;

  const stats = row.trades
    ? [
        ['Trades', count(row.trades)],
        ['Won', `<span class="res-up">${count(row.wins)}</span>`],
        ['Lost', `<span class="res-down">${count(row.losses)}</span>`],
        ['Win rate', `${num(row.win_rate, 1)}%`],
        ['Per trade', signed(row.expectancy)],
        ['Total', signed(row.total_r)],
        ['Profit factor', num(row.profit_factor)],
        ['t-stat', num(row.t_stat)],
        ['Max drawdown', `${num(row.max_drawdown_r)}R`],
        ['Worst streak', `${row.longest_loss_streak} losses`],
      ]
    : [];

  $('detail').innerHTML = `
    <p class="res-note">
      ${esc(row.description)}
      ${row.source ? `<br /><span class="res-dim">From ${esc(row.source)}.</span>` : ''}
      ${row.needs ? `<br /><span class="res-warn">Needs ${esc(row.needs)}</span>` : ''}
    </p>
    ${
      stats.length
        ? `<div class="res-stats">
             ${stats.map(([label, value]) => `<div><span>${label}</span><b>${value}</b></div>`).join('')}
           </div>`
        : ''
    }
    <div id="detail-rules"><p class="res-empty">loading…</p></div>`;

  section.scrollIntoView({ behavior: 'smooth', block: 'start' });

  if (row.run) loadRules(row.run);
  else $('detail-rules').innerHTML = '<p class="res-empty">Not replayed yet.</p>';
}

/** The rules one replay earned, fetched only when a strategy is opened. */
async function loadRules(runId) {
  const run = await api(`/run?id=${encodeURIComponent(runId)}`);
  const box = $('detail-rules');
  if (!box) return;

  if (run.error) {
    box.innerHTML = `<p class="res-empty">${esc(run.error)}</p>`;
    return;
  }

  // The same three-scope echo the brief collapses: a finding is tested globally,
  // per symbol and per setup, and on a single-strategy run all three fire on the
  // same trades. Showing one of each family is the readable form.
  const seen = new Set();
  const distinct = (run.active_rules || []).filter((rule) => {
    const family = rule.code.startsWith('losing_') ? 'losing' : rule.code;
    const key = `${family}:${rule.sample}:${rule.effect_r}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });

  box.innerHTML = `
    ${
      run.costs
        ? `<p class="res-note">Charged ${run.costs.commission_bps}bp commission and
           ${run.costs.slippage_bps}bp slippage, risking ${(run.costs.risk_pct * 100).toFixed(2)}%
           of the balance per trade. Stops won every tied bar.</p>`
        : ''
    }
    <h3 class="res-h3">Rules it earned ${distinct.length ? `(${distinct.length})` : ''}</h3>
    ${
      distinct.length
        ? `<div class="res-rules">${distinct
            .map(
              (rule) => `
              <div class="res-rule">
                <div class="res-rule-text">${esc(rule.text)}</div>
                <div class="res-rule-evidence">
                  ${rule.sample} trades · ${signed(rule.effect_r)} · p=${esc(rule.p_value)}
                </div>
              </div>`,
            )
            .join('')}</div>`
        : `<p class="res-empty">
             Nothing cleared the bar. A rule needs enough trades, a big enough effect, and it has
             to beat a shuffle test — most findings die at one of those three, which is the point.
           </p>`
    }`;
}

function renderCoverage(documented) {
  if (!documented) return;
  const { total, uncovered } = documented;

  $('coverage-section').hidden = uncovered.length === 0;
  if (!uncovered.length) return;

  $('coverage-count').textContent = `${uncovered.length} of ${total}`;
  $('coverage').innerHTML = `<div class="res-chips">
      ${uncovered.map((doc) => `<span class="res-chip">${esc(doc.name)}</span>`).join('')}
    </div>`;
}

/* ---------------- jobs ---------------- */

async function pollJobs() {
  const payload = await api('/jobs');
  const jobs = (payload.jobs || []).filter(
    (job) => job.status === 'running' || Date.now() - Date.parse(job.finished_at || 0) < 12_000,
  );

  const box = $('jobs');
  box.hidden = jobs.length === 0;
  box.innerHTML = jobs
    .map(
      (job) => `
      <div class="res-job ${esc(job.status)}">
        <b>${esc(job.label)}</b>
        <span>${
          job.status === 'running'
            ? esc(job.progress || 'working…')
            : job.status === 'failed'
              ? esc(job.error)
              : job.status === 'stopped'
                ? 'stopped'
                : 'done'
        }</span>
      </div>`,
    )
    .join('');

  const busy = jobs.some((job) => job.status === 'running');
  const latest = jobs[jobs.length - 1];

  $('check-start').disabled = busy;
  $('check-stop').disabled = !busy;
  $('download-btn').disabled = busy;

  $('check-state').textContent = latest
    ? latest.status === 'running'
      ? latest.progress || 'starting…'
      : latest.status === 'stopped'
        ? 'stopped — nothing saved for that run'
        : latest.status === 'failed'
          ? latest.error || 'failed'
          : 'finished'
    : '';

  if (!busy && polling) {
    clearInterval(polling);
    polling = null;
    // Whatever finished changed something: a download changes what is on the
    // chart, and a replay changes every verdict on it.
    await Promise.all([loadCharts(), loadScoreboard(), loadStore()]);
  }
}

function watch() {
  if (polling) return;
  polling = setInterval(pollJobs, 700);
  pollJobs();
}

/* ---------------- actions ---------------- */

/**
 * Start: replay every strategy over the chosen chart.
 *
 * Deliberately one POST rather than a loop of them from the browser. The page
 * would then own the sequencing, which means a refresh or a closed tab abandons
 * half the work — and the job that survives that is the one running inside the
 * brain.
 */
$('check-start').addEventListener('click', async () => {
  const query = new URLSearchParams(picked);
  $('check-state').textContent = 'starting…';

  const job = await post(`/checkup?${query}`);
  if (job.error) {
    $('check-state').textContent = job.error;
    return;
  }
  if (job.rejected) $('check-state').textContent = job.rejected;
  watch();
});

$('check-stop').addEventListener('click', async () => {
  $('check-stop').disabled = true;
  $('check-state').textContent = 'stopping…';
  await post('/stop');
  watch();
});

$('download-btn').addEventListener('click', async () => {
  const query = new URLSearchParams({ ...picked, years: '2' });
  $('check-state').textContent = 'starting the download…';

  const job = await post(`/data?${query}`);
  if (job.error) {
    $('check-state').textContent = job.error;
    return;
  }
  watch();
});

$('detail-close').addEventListener('click', () => {
  $('detail-section').hidden = true;
});

$('parity-btn').addEventListener('click', async () => {
  $('parity-note').textContent = 'checking…';
  const result = await api('/parity');

  if (!result.ran) {
    $('parity-note').innerHTML = `<span class="res-warn">${esc(result.error)}</span>`;
    return;
  }

  $('parity-note').innerHTML = result.ok
    ? `<span class="res-up">${esc(result.summary)}</span>`
    : `<span class="res-down">${esc(result.summary)}</span>`;
});

/* ---------------- boot ---------------- */

const loadAll = () =>
  Promise.all([loadStatus(), loadStore(), loadCharts(), loadScoreboard()]);

/**
 * Wait for the brain, then load — in that order.
 *
 * The brain is a subprocess the Node server starts, and Python takes a second
 * or two to import. Opening this page inside that window left the chart list
 * empty until a manual reload: the page had asked once, been told nothing, and
 * had no reason to ask again.
 *
 * Asking first costs nothing when the brain is already up, which is the normal
 * case — `/health` answers immediately and the loads follow. A brain that never
 * arrives falls through after a few seconds and `loadStatus` renders the
 * message saying so, rather than the page retrying forever.
 */
(async function boot() {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    const health = await api('/health');
    if (health.ok) break;
    await new Promise((wake) => setTimeout(wake, 1000));
  }

  await loadAll();

  // Something may already be running from a previous visit to this page.
  pollJobs();
})();
