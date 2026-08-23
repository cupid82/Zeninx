/**
 * Resources mode — the brain's raw material, and what it made of it.
 *
 * Everything here talks to the Python brain through `/api/brain/*`, which the
 * Node server proxies so the page only ever calls its own origin. Nothing on
 * this page reaches the model: downloading candles, replaying a system and
 * running a learning cycle are all deterministic work, and none of them should
 * wait behind a 4B model generating at seven tokens a second.
 *
 * The long jobs — a five-year download is a minute of paging — are started with
 * a POST that returns a job id immediately, then followed by polling /jobs.
 * Polling only runs while something is actually in flight, so an idle page is
 * silent.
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

/** R-multiples read better with an explicit sign, and colour carries the rest. */
const signed = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return '<span class="res-flat">—</span>';
  const cls = n > 0 ? 'res-up' : n < 0 ? 'res-down' : 'res-flat';
  return `<span class="${cls}">${n > 0 ? '+' : ''}${n.toFixed(3)}R</span>`;
};

/* ---------------- state ---------------- */

let series = [];   // the candle store
let systems = [];  // replayable strategies
let runs = [];     // past backtests
let board = null;  // the last scoreboard, so a row can expand without refetching
let polling = null;
let checking = false;
let showAllRuns = false;

/** How much of the replay log to show before it becomes the whole page. */
const RUNS_SHOWN = 10;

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
 * Only worth a line when it is not the boring answer: a working disk store is
 * the default and saying so on every load is noise. A *failing* Mongo config
 * is worth shouting about, because the page will otherwise look completely
 * normal while silently reading from the wrong place.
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
    box.innerHTML = `<b>Candle store:</b> falling back to disk — ${esc(state.detail)}`;
    return;
  }

  box.className = 'res-status quiet on';
  box.innerHTML = `<b>Candle store:</b> MongoDB · ${esc(state.detail)}`;
}

/* ---------------- scoreboard ---------------- */

/**
 * How many strategies work, and how many do not.
 *
 * Every number here is computed in `brain/scoreboard.py` against the same
 * thresholds `stats.describe_edge` uses, and this function only lays them out.
 * Counting verdicts in the browser would be a second opinion on the same
 * question, and the two would drift the first time either changed.
 *
 * The list is the strategies in Strategy mode, one row each, under the titles
 * those documents give themselves. Won and lost are printed as counts next to
 * the rate, because "38.9% won" says nothing about whether 38.9% is a lot of
 * trades or nine of them.
 */
async function loadScoreboard() {
  board = await api('/scoreboard');
  if (board.error) {
    $('scoreboard').innerHTML = `<p class="res-empty">${esc(board.error)}</p>`;
    return;
  }

  const { counts, labels, blurbs, order, systems: rows, totals } = board;

  $('score-count').textContent =
    `${board.coded} strategies` +
    (totals.replayed ? ` · ${totals.replayed} replayed` : '') +
    (totals.trades ? ` · ${totals.trades.toLocaleString()} trades` : '');

  // Tiles read best-first, which is the opposite of the list below them: the
  // question "does anything work" wants the good news located instantly, and
  // the list wants the failures on top where they can be acted on.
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
    el.addEventListener('click', () => toggleSystem(el.dataset.system));
  }

  const { min_trades: minTrades, min_t_stat: minT } = board.thresholds;
  const where = (board.tested_on || [])
    .map((s) => `${s.symbol} ${s.timeframe}`)
    .join(', ');

  $('score-note').innerHTML =
    `Each row is <b>everything that strategy has been replayed on, added together</b> — open one ` +
    `to see the markets separately. <b>Working</b> means positive expectancy that clears ` +
    `t ≥ ${minT}, the only bucket worth real money. <b>Losing</b> is called on the sign of ` +
    `expectancy alone, deliberately: being wrong about a loser costs a rewrite, being wrong ` +
    `about a winner costs the account. Under ${minTrades} trades no verdict is offered at all.` +
    (where ? ` Replayed so far on ${esc(where)} — a verdict is only ever about the markets it was measured on.` : '');

  renderCoverage(board.documented);
}

/**
 * What to call a verdict on a row.
 *
 * The `untested` bucket covers two different situations — never replayed, and
 * replayed but never triggered — and its label only describes the first. A
 * strategy that ran over 70,000 bars and stood aside on every one of them did
 * not go unmeasured; it declined, which is a result.
 */
const verdictLabel = (verdict, trades, replayed) =>
  verdict === 'untested' && replayed ? 'No trades' : board.labels[verdict] || verdict;

/** One strategy: the verdict, the counts, and what it did on each market. */
function scoreRow(row) {
  // Three different nothings, and conflating them is how a row that could not
  // possibly have traded gets read as a strategy that failed.
  const record = row.trades
    ? `${row.trades.toLocaleString()} trades ·
       <span class="res-up">${row.wins.toLocaleString()} won</span> ·
       <span class="res-down">${row.losses.toLocaleString()} lost</span> ·
       ${num(row.win_rate, 1)}% win rate · ${signed(row.expectancy)} each ·
       PF ${num(row.profit_factor)} · t=${num(row.t_stat)}`
    : row.runs
      ? `replayed, no trades taken${row.needs ? ` — needs ${esc(row.needs)}` : ''}`
      : 'never replayed — press Start';

  return `
    <div class="res-row res-scored">
      <button type="button" class="res-row-head" data-system="${esc(row.system)}"
              aria-expanded="false" title="${esc(row.description)}">
        <div class="res-row-main">
          <span class="res-pill ${esc(row.verdict)}">${esc(
            verdictLabel(row.verdict, row.trades, row.runs),
          )}</span>
          <b>${esc(row.title)}</b>
          <span class="res-dim">${esc(row.system)}</span>
          ${
            row.runs
              ? `<span class="res-tag">${
                  row.runs === 1
                    ? `${esc(row.symbol)} ${esc(row.timeframe)}`
                    : `${row.runs} series`
                }</span>`
              : ''
          }
        </div>
        <div class="res-row-meta">${record}</div>
      </button>
      <div class="res-breakdown" id="by-${esc(row.system)}" hidden></div>
    </div>`;
}

/**
 * Open one strategy and show every market it was replayed on.
 *
 * The headline is every run pooled — see scoreboard.py — which is the honest
 * answer to "does this work" and is deliberately not the whole story: a method
 * can lose overall and still hold up on the one timeframe it was written for.
 * This is where that is visible, and it is why the runs are shipped with the
 * board rather than fetched per click.
 */
function toggleSystem(name) {
  const box = $(`by-${name}`);
  const head = document.querySelector(`[data-system="${name}"]`);
  if (!box) return;

  if (!box.hidden) {
    box.hidden = true;
    head?.setAttribute('aria-expanded', 'false');
    return;
  }

  const row = (board?.systems || []).find((s) => s.system === name) || {};
  const runsFor = row.runs_detail || [];

  box.innerHTML = `
    <p class="res-note">
      ${esc(row.description || '')}
      ${row.source ? `<br /><span class="res-dim">From ${esc(row.source)}.</span>` : ''}
      ${row.needs ? `<br /><span class="res-warn">Needs ${esc(row.needs)}</span>` : ''}
    </p>
    ${
      runsFor.length
        ? `<table class="res-table">
             <thead>
               <tr><th>Market</th><th>Trades</th><th>Won</th><th>Lost</th>
                   <th>Win rate</th><th>Per trade</th><th>PF</th><th>t</th><th>Verdict</th></tr>
             </thead>
             <tbody>
               ${runsFor
                 .map(
                   (r) => `
                   <tr>
                     <td><b>${esc(r.symbol)}</b> <span class="res-dim">${esc(r.timeframe)}</span></td>
                     <td>${(r.trades || 0).toLocaleString()}</td>
                     <td class="res-up">${(r.wins || 0).toLocaleString()}</td>
                     <td class="res-down">${(r.losses || 0).toLocaleString()}</td>
                     <td>${num(r.win_rate, 1)}%</td>
                     <td>${signed(r.expectancy)}</td>
                     <td>${num(r.profit_factor)}</td>
                     <td>${num(r.t_stat)}</td>
                     <td><span class="res-pill ${esc(r.verdict)}">${esc(
                       verdictLabel(r.verdict, r.trades, true),
                     )}</span></td>
                   </tr>`,
                 )
                 .join('')}
             </tbody>
           </table>`
        : '<p class="res-empty">No replay of this one yet.</p>'
    }`;

  box.hidden = false;
  head?.setAttribute('aria-expanded', 'true');
}

function renderCoverage(documented) {
  if (!documented) return;

  const { total, covered, uncovered } = documented;
  $('coverage-count').textContent = `${covered.length} of ${total} coded`;

  $('coverage').innerHTML = uncovered.length
    ? `<div class="res-chips">
         ${uncovered.map((doc) => `<span class="res-chip">${esc(doc.name)}</span>`).join('')}
       </div>`
    : `<p class="res-empty">All ${total} strategy documents have executable code —
       what you see in Strategy mode is exactly what gets replayed here.</p>`;
}

/* ---------------- candle store ---------------- */

async function loadLibrary() {
  const payload = await api('/library');
  series = payload.series || [];

  $('library-count').textContent = series.length
    ? `${series.length} series · ${series.reduce((s, r) => s + (r.count || 0), 0).toLocaleString()} bars`
    : '';

  $('library').innerHTML = series.length
    ? series
        .map(
          (row) => `
          <div class="res-row">
            <div class="res-row-main">
              <b>${esc(row.symbol)}</b>
              <span class="res-tag">${esc(row.label || row.interval)}</span>
              <span class="res-dim">${esc(row.source)}</span>
            </div>
            <div class="res-row-meta">
              ${(row.count || 0).toLocaleString()} bars ·
              ${esc(row.from)} → ${esc(row.to)} · ${num(row.days, 0)} days
              ${row.note ? `<span class="res-warn">${esc(row.note)}</span>` : ''}
              ${row.proxy ? `<span class="res-warn">${esc(row.proxy)}</span>` : ''}
            </div>
          </div>`,
        )
        .join('')
    : '<p class="res-empty">Nothing downloaded yet — so step 2 has nothing to replay. ' +
      'Start with BTCUSD 15m: Binance serves it complete and free.</p>';

  fillSeriesPicker();
}

function fillSeriesPicker() {
  const options = series
    .map(
      (row) =>
        `<option value="${esc(row.symbol)}|${esc(row.interval)}">` +
        `${esc(row.symbol)} ${esc(row.label || row.interval)} · ${(row.count || 0).toLocaleString()} bars</option>`,
    )
    .join('');

  $('run-series').innerHTML =
    options || '<option value="">nothing downloaded — do step 1 first</option>';

  // The checkup keeps its "everything" option first: checking one strategy
  // against several markets is the whole point of the scoreboard, so the
  // default should not be a single symbol.
  const scope = $('check-scope');
  const chosen = scope.value;
  scope.innerHTML = `<option value="">every series downloaded</option>${options}`;
  scope.value = chosen;
}

/* ---------------- systems ---------------- */

/**
 * Fill the strategy picker.
 *
 * The standalone "Systems" list this used to render is gone — the scoreboard
 * shows every system with its verdict attached, which is the same list plus
 * the only column anyone wanted. The picker still needs the names, so the
 * fetch stays.
 */
async function loadSystems() {
  const payload = await api('/systems');
  systems = payload.systems || [];

  $('run-system').innerHTML = systems
    .map(
      (row) =>
        `<option value="${esc(row.name)}" title="${esc(row.description)}">${esc(row.name)}</option>`,
    )
    .join('');
}

/* ---------------- backtests ---------------- */

/**
 * The replay log — newest first, and deliberately short.
 *
 * Checking 28 strategies against 5 series produces 140 runs, and a list of all
 * of them is the longest thing on the page by a wide margin. It is also the
 * least useful: the board above already shows every strategy once, with its
 * verdict and a per-market breakdown. This is the audit trail, so it shows the
 * recent end of it and says how much more there is.
 */
async function loadRuns() {
  const payload = await api('/runs');
  runs = payload.runs || [];

  const shown = showAllRuns ? runs : runs.slice(0, RUNS_SHOWN);

  $('runs-count').textContent = runs.length
    ? runs.length > shown.length
      ? `${shown.length} of ${runs.length}`
      : `${runs.length}`
    : '';

  $('runs').innerHTML = runs.length
    ? shown
        .map((row) => {
          const record = row.record || {};
          // A real button rather than a div with a listener: these open a panel,
          // so they need to be reachable by keyboard and announced as
          // actionable, not just clickable by mouse.
          return `
          <button type="button" class="res-row res-clickable" data-run="${esc(row.id)}">
            <div class="res-row-main">
              <b>${esc(row.system)}</b>
              <span class="res-tag">${esc(row.symbol)} ${esc(row.timeframe)}</span>
              ${row.learned ? '<span class="res-tag res-learned">learned</span>' : ''}
            </div>
            <div class="res-row-meta">
              ${(row.trades || 0).toLocaleString()} trades ·
              ${signed(record.expectancy)} each ·
              ${num(record.win_rate, 1)}% won ·
              PF ${num(record.profit_factor)}
            </div>
            <div class="res-verdict">${esc(row.verdict || '')}</div>
          </button>`;
        })
        .join('') +
      (runs.length > shown.length
        ? `<button type="button" class="res-more" id="runs-more">
             show all ${runs.length} replays</button>`
        : '')
    : '<p class="res-empty">No backtests yet.</p>';

  for (const el of document.querySelectorAll('[data-run]')) {
    el.addEventListener('click', () => showRun(el.dataset.run));
  }

  $('runs-more')?.addEventListener('click', () => {
    showAllRuns = true;
    loadRuns();
  });
}

async function showRun(id) {
  const section = $('detail-section');
  section.hidden = false;
  $('detail-title').textContent = 'Loading…';
  $('detail').innerHTML = '';
  section.scrollIntoView({ behavior: 'smooth', block: 'start' });

  const run = await api(`/run?id=${encodeURIComponent(id)}`);
  if (run.error) {
    $('detail-title').textContent = 'What it learned';
    $('detail').innerHTML = `<p class="res-empty">${esc(run.error)}</p>`;
    return;
  }

  $('detail-title').textContent = `${run.system} · ${run.symbol} ${run.timeframe}`;

  const active = run.active_rules || [];
  const record = run.record || {};

  // The same three-scope echo the brief collapses: a finding is tested globally,
  // per symbol and per setup, and on a single-system run all three fire on the
  // same trades. Showing one of each family is the readable form.
  const seen = new Set();
  const distinct = active.filter((rule) => {
    const family = rule.code.startsWith('losing_') ? 'losing' : rule.code;
    const key = `${family}:${rule.sample}:${rule.effect_r}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });

  // A merged run has no single bar count — the same candles were replayed once
  // per system — so the stat is omitted rather than shown as a misleading zero.
  const stats = [
    ['Trades', (run.trades || 0).toLocaleString()],
    ['Expectancy', signed(record.expectancy)],
    ['Total', signed(record.total_r)],
    ['Win rate', `${num(record.win_rate, 1)}%`],
    ['Profit factor', num(record.profit_factor)],
    ['t-stat', num(record.t_stat)],
    ['Max drawdown', `${num(record.max_drawdown_r)}R`],
    run.bars ? ['Bars replayed', run.bars.toLocaleString()] : null,
    run.combined_from ? ['Systems merged', String(run.combined_from.length)] : null,
  ].filter(Boolean);

  $('detail').innerHTML = `
    <div class="res-stats">
      ${stats.map(([label, value]) => `<div><span>${label}</span><b>${value}</b></div>`).join('')}
    </div>

    <p class="res-verdict big">${esc(run.verdict || '')}</p>

    ${
      run.combined_from
        ? `<p class="res-note">Merged from
             ${run.combined_from
               .map((part) => `${esc(part.system)} (${(part.trades || 0).toLocaleString()})`)
               .join(', ')}.
             Rules naming one setup against the others are the ones only this merge could find.</p>`
        : ''
    }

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
                ? `stopped — ${esc(job.progress || '')}`
                : 'done'
        }</span>
      </div>`,
    )
    .join('');

  const busy = jobs.some((job) => job.status === 'running');
  const check = jobs.find((job) => job.kind === 'backtest');

  checking = busy;
  $('check-start').disabled = busy;
  $('check-stop').disabled = !busy;
  $('check-scope').disabled = busy;
  $('check-state').textContent = check
    ? check.status === 'running'
      ? check.progress || 'starting…'
      : check.status === 'stopped'
        ? 'stopped — everything replayed before that is kept'
        : check.status === 'failed'
          ? check.error || 'failed'
          : 'finished'
    : '';

  if (!busy && polling) {
    clearInterval(polling);
    polling = null;
    // Whatever finished changed something in the store — and a finished
    // backtest changes the verdicts, so the scoreboard is refreshed too.
    await Promise.all([loadLibrary(), loadRuns(), loadStatus(), loadStore(), loadScoreboard()]);
  }
}

function watch() {
  if (polling) return;
  polling = setInterval(pollJobs, 700);
  pollJobs();
}

/* ---------------- actions ---------------- */

$('data-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const symbol = $('data-symbol').value.trim();
  if (!symbol) return;

  const query = new URLSearchParams({
    symbol,
    interval: $('data-interval').value,
    years: $('data-years').value,
  });

  const job = await post(`/data?${query}`);
  if (job.error) {
    $('brain-status').textContent = job.error;
    return;
  }
  watch();
});

$('run-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const picked = $('run-series').value;
  if (!picked) return;

  const [symbol, interval] = picked.split('|');
  const query = new URLSearchParams({ system: $('run-system').value, symbol, interval });

  await post(`/backtest?${query}`);
  watch();
});

/**
 * Start: replay every strategy over every downloaded series.
 *
 * Deliberately one POST rather than a loop of them from the browser. The page
 * would then own the sequencing, which means a refresh or a closed tab abandons
 * half the work — and the job that survives that is the one running inside the
 * brain.
 */
$('check-start').addEventListener('click', async () => {
  const picked = $('check-scope').value;
  const query = new URLSearchParams();
  if (picked) {
    const [symbol, interval] = picked.split('|');
    query.set('symbol', symbol);
    query.set('interval', interval);
  }

  $('check-state').textContent = 'starting…';
  const job = await post(`/checkup?${query}`);

  if (job.error) {
    $('check-state').textContent = job.error;
    return;
  }
  if (job.rejected) {
    $('check-state').textContent = job.rejected;
  }
  watch();
});

$('check-stop').addEventListener('click', async () => {
  $('check-stop').disabled = true;
  $('check-state').textContent = 'stopping after the current strategy…';
  await post('/stop');
  watch();
});

$('compare-btn').addEventListener('click', async () => {
  const picked = $('run-series').value;
  if (!picked) return;

  const [symbol, interval] = picked.split('|');
  await post(`/compare?${new URLSearchParams({ symbol, interval })}`);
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
  Promise.all([
    loadStatus(),
    loadStore(),
    loadScoreboard(),
    loadLibrary(),
    loadSystems(),
    loadRuns(),
  ]);

/**
 * The brain is a subprocess the Node server starts, and Python takes a second
 * or two to import. Opening this page in that window used to leave the library
 * and both series pickers empty until a manual reload — the page had asked
 * once, been told nothing, and had no reason to ask again.
 *
 * So it asks again, a few times, and only while the answer is still "not up".
 * A brain that is genuinely absent settles into the message saying so rather
 * than retrying forever.
 */
(async function boot() {
  await loadAll();

  for (let attempt = 0; attempt < 6; attempt += 1) {
    const health = await api('/health');
    if (health.ok) break;
    await new Promise((wake) => setTimeout(wake, 1200));
    await loadAll();
  }

  // Something may already be running from a previous visit to this page.
  pollJobs();
})();
