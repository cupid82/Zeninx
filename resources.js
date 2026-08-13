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
let polling = null;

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
    : '<p class="res-empty">Nothing downloaded yet. Start with BTCUSD 15m — Binance serves it complete and free.</p>';

  fillSeriesPicker();
}

function fillSeriesPicker() {
  $('run-series').innerHTML = series.length
    ? series
        .map(
          (row) =>
            `<option value="${esc(row.symbol)}|${esc(row.interval)}">` +
            `${esc(row.symbol)} ${esc(row.label || row.interval)} · ${(row.count || 0).toLocaleString()} bars</option>`,
        )
        .join('')
    : '<option value="">download something first</option>';
}

/* ---------------- systems ---------------- */

async function loadSystems() {
  const payload = await api('/systems');
  systems = payload.systems || [];

  $('systems-count').textContent = systems.length ? `${systems.length}` : '';

  $('systems').innerHTML = systems
    .map(
      (row) => `
      <div class="res-row">
        <div class="res-row-main">
          <b>${esc(row.name)}</b>
          <span class="res-tag">${esc(row.setup_tag)}</span>
        </div>
        <div class="res-row-meta">${esc(row.description)}</div>
      </div>`,
    )
    .join('');

  $('run-system').innerHTML = systems
    .map((row) => `<option value="${esc(row.name)}">${esc(row.name)}</option>`)
    .join('');
}

/* ---------------- backtests ---------------- */

async function loadRuns() {
  const payload = await api('/runs');
  runs = payload.runs || [];

  $('runs-count').textContent = runs.length ? `${runs.length}` : '';

  $('runs').innerHTML = runs.length
    ? runs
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
        .join('')
    : '<p class="res-empty">No backtests yet.</p>';

  for (const el of document.querySelectorAll('[data-run]')) {
    el.addEventListener('click', () => showRun(el.dataset.run));
  }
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
              : 'done'
        }</span>
      </div>`,
    )
    .join('');

  const busy = jobs.some((job) => job.status === 'running');

  if (!busy && polling) {
    clearInterval(polling);
    polling = null;
    // Whatever finished changed something on disk.
    await Promise.all([loadLibrary(), loadRuns(), loadStatus()]);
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

(async function boot() {
  await Promise.all([loadStatus(), loadLibrary(), loadSystems(), loadRuns()]);
  // Something may already be running from a previous visit to this page.
  pollJobs();
})();
