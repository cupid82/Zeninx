/**
 * Dials mode: the selected chart on top, its needles underneath, one button.
 *
 * Three rules shape this file.
 *
 * FIRST, the selection is owned here and nowhere else. The TradingView widget
 * is a cross-origin iframe: picking a symbol inside its own search box is
 * invisible to this page, and index.html only ever catches it as a best-effort
 * hint off a postMessage that is not part of any public API. A needle is a
 * claim about a specific market, so guessing which one is not good enough — the
 * `<select>` in the toolbar is the selection, the widget is re-rendered from
 * it, and the reading is taken on that symbol or on nothing.
 *
 * SECOND, no strategy logic lives in the browser. This file draws arcs and a
 * needle at an angle the server gave it. What deflects the needle is in
 * brain/dials.py, and while that registry is empty this page shows dials with
 * no needle rather than dials sitting at Neutral — Neutral is a market opinion
 * and nobody has expressed one yet.
 *
 * THIRD, there is no conversation here. Qwen is reached through one button and
 * every press is a fresh three-message call: the standing instructions, the
 * reading taken a moment ago, and the question. Nothing is carried between
 * presses, so a summary can never quote a needle from a different symbol or
 * from ten minutes ago — which is exactly the failure a chat transcript beside
 * a live instrument invites. Ask-anything lives in the chat pane on the main
 * page; this mode does one thing.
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

/** Every indicator market.js can compute, so the summary reads a whole chart. */
const CHART_INDICATORS = 'ema,sma,rsi,macd,bb,atr,stoch,volume';

const SAVED = 'dials-mode-state';

const state = {
  symbol: 'OANDA:XAUUSD',
  interval: '15',
};

const el = (id) => document.getElementById(id);

const deckEl = el('deck');
const summaryEl = el('summary');
const statusEl = el('status');
const summarizeEl = el('summarize');

/* ---------------- gauge drawing ---------------- */

/**
 * The five bands, in score order, with the edges brain/dials.py scores against.
 * `to` is exclusive except on the last band. Kept in sync with BANDS there —
 * this copy exists so the arc can be drawn before any reading has arrived.
 */
const BANDS = [
  { from: -1.0, to: -0.5, label: 'Strong sell', tone: 'sell' },
  { from: -0.5, to: -0.1, label: 'Sell', tone: 'sell' },
  { from: -0.1, to: 0.1, label: 'Neutral', tone: 'flat' },
  { from: 0.1, to: 0.5, label: 'Buy', tone: 'buy' },
  { from: 0.5, to: 1.0, label: 'Strong buy', tone: 'buy' },
];

const CX = 100;
const CY = 104;
const R = 68;

/**
 * Score to angle, in degrees off the positive x-axis.
 *
 * -1 lands at 180° (hard left, strong sell) and +1 at 0° (hard right, strong
 * buy), so the arc reads left-to-right the way the labels do.
 */
function angleFor(score) {
  return 90 - Math.max(-1, Math.min(1, score)) * 90;
}

function pointAt(angle, radius) {
  const rad = (angle * Math.PI) / 180;
  return [CX + radius * Math.cos(rad), CY - radius * Math.sin(rad)];
}

/** An arc path between two scores, drawn at `radius`. */
function arcPath(fromScore, toScore, radius) {
  const [x1, y1] = pointAt(angleFor(fromScore), radius);
  const [x2, y2] = pointAt(angleFor(toScore), radius);
  // Always the short way round; no band here is a half turn or more.
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${radius} ${radius} 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

function bandFor(score) {
  return BANDS.find((b) => score < b.to) || BANDS[BANDS.length - 1];
}

/**
 * One dial as SVG.
 *
 * `gauge` null means there is nothing to show: the arc is drawn grey and the
 * needle is left off entirely. That is the empty registry case, and drawing a
 * needle at zero there would be inventing a reading.
 */
function gaugeSvg(name, gauge, { big = false } = {}) {
  const has = gauge && Number.isFinite(gauge.score);
  const score = has ? gauge.score : 0;
  const band = has ? bandFor(score) : null;

  // The track, then the live band on top of it — the rest of the arc stays
  // grey so the eye goes to the one segment that is being claimed.
  const track = `<path class="dial-track" d="${arcPath(-1, 1, R)}" />`;
  const live = band
    ? `<path class="dial-band" data-tone="${band.tone}" d="${arcPath(band.from, band.to, R)}" />`
    : '';

  const labels = BANDS.map((b) => {
    const mid = (b.from + b.to) / 2;
    const angle = angleFor(mid);
    // Pushed out past the arc; the two end labels sit furthest out because
    // their text is longest and would otherwise overlap the stroke.
    const [x, y] = pointAt(angle, R + (Math.abs(mid) > 0.6 ? 30 : 22));
    const active = band && band.label === b.label;
    return `<text class="dial-label" data-tone="${b.tone}" data-on="${active ? '1' : '0'}"
      x="${x.toFixed(1)}" y="${y.toFixed(1)}"
      text-anchor="${x < CX - 6 ? 'end' : x > CX + 6 ? 'start' : 'middle'}"
      dominant-baseline="middle">${b.label}</text>`;
  }).join('');

  let needle = '';
  if (has) {
    const [tx, ty] = pointAt(angleFor(score), R - 12);
    needle =
      `<line class="dial-needle" x1="${CX}" y1="${CY}" x2="${tx.toFixed(2)}" y2="${ty.toFixed(2)}" />` +
      `<circle class="dial-hub" cx="${CX}" cy="${CY}" r="4.5" />`;
  }

  const reading = has
    ? `<div class="dial-reading" data-tone="${band.tone}">${band.label}</div>`
    : '<div class="dial-reading" data-tone="none">No reading</div>';

  const counts = has
    ? `<div class="dial-counts">
         <span data-tone="sell">${gauge.counts.sell} sell</span>
         <span data-tone="flat">${gauge.counts.neutral} neutral</span>
         <span data-tone="buy">${gauge.counts.buy} buy</span>
       </div>`
    : '<div class="dial-counts"><span data-tone="none">0 strategies</span></div>';

  return `
    <figure class="dial${big ? ' big' : ''}">
      <figcaption class="dial-name">${name}</figcaption>
      <svg viewBox="0 0 200 138" role="img" aria-label="${name}: ${has ? band.label : 'no reading'}">
        ${track}${live}${labels}${needle}
      </svg>
      ${reading}
      ${counts}
    </figure>`;
}

/** What each dial was built from, so a needle is never just asserted. */
function votesHtml(gauge) {
  if (!gauge.votes?.length) return '';
  return `
    <details class="dial-votes">
      <summary>${gauge.votes.length} strategies · ${gauge.name}</summary>
      ${gauge.votes
        .map(
          (v) => `<div class="vote" data-dir="${v.direction}">
                    <span class="vote-name">${v.name}</span>
                    <span class="vote-dir">${v.direction}</span>
                    <span class="vote-note">${v.note || ''}</span>
                  </div>`,
        )
        .join('')}
    </details>`;
}

function renderDials(payload) {
  if (payload?.error) {
    deckEl.innerHTML = `<div class="dial-empty">⚠ ${payload.error}</div>`;
    return;
  }

  const gauges = payload?.gauges || [];

  // Nothing registered, or everything abstained. Show the Summary face with no
  // needle and say why, rather than a needle resting on Neutral.
  if (!gauges.length) {
    deckEl.innerHTML = `
      <div class="dial-row">${gaugeSvg('Summary', null, { big: true })}</div>
      <p class="dial-empty">
        ${payload?.note || 'nothing to read'} —
        the needles stay off until strategies are registered in
        <code>brain/dials.py</code>.
      </p>`;
    return;
  }

  const [summary, ...groups] = gauges;

  deckEl.innerHTML = `
    <div class="dial-row">${gaugeSvg(summary.name, summary, { big: true })}</div>
    ${groups.length ? `<div class="dial-row">${groups.map((g) => gaugeSvg(g.name, g)).join('')}</div>` : ''}
    <div class="dial-detail">
      <p class="dial-meta">
        ${payload.symbol} · ${payload.interval} ·
        ${payload.strategies} strategies over ${payload.bars} bars
        ${payload.abstained?.length ? `· ${payload.abstained.length} abstained` : ''}
      </p>
      ${gauges.map(votesHtml).join('')}
    </div>`;
}

/* ---------------- chart ---------------- */

function renderChart() {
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
    style: '1',
    backgroundColor: '#0d1117',
    gridColor: 'rgba(255, 255, 255, 0.06)',
    toolbar_bg: '#0d1117',

    watchlist: WATCHLIST,

    // Off deliberately. The dials describe the symbol in the toolbar, and a
    // symbol changed inside the iframe would not reach this page — the chart
    // and the needles would then be showing two different markets.
    allow_symbol_change: false,
    withdateranges: true,
    hide_side_toolbar: true,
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
  const symbolEl = el('symbol');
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

  el('intervals').innerHTML = INTERVALS.map(
    (i) => `<button type="button" data-interval="${i.code}">${i.label}</button>`,
  ).join('');

  markToolbar();
}

function markToolbar() {
  for (const button of el('intervals').querySelectorAll('button')) {
    button.classList.toggle('on', button.dataset.interval === state.interval);
  }

  const label = INTERVALS.find((i) => i.code === state.interval)?.label || state.interval;
  el('selected').textContent = `dials read ${state.symbol} on ${label}`;
}

/**
 * The selection changed, so the reading on screen is about a different market.
 * Clear it — a stale needle beside a fresh chart is the one failure this mode
 * must not have.
 */
function selectionChanged() {
  localStorage.setItem(SAVED, JSON.stringify(state));
  markToolbar();
  renderChart();
  deckEl.innerHTML = '<div class="dial-empty">Press <strong>Summarize</strong> to take a reading.</div>';
  // The summary described the market that was on screen a moment ago. Left up,
  // it would read as a description of this one.
  summaryEl.innerHTML = '';
}

el('symbol').addEventListener('change', (e) => {
  state.symbol = e.target.value;
  selectionChanged();
});

el('intervals').addEventListener('click', (e) => {
  const code = e.target.closest('button')?.dataset.interval;
  if (!code) return;
  state.interval = code;
  selectionChanged();
});

/* ---------------- qwen ---------------- */

const INSTRUCTIONS = {
  role: 'system',
  content:
    'You are a concise trading assistant reading one chart at a time, next to a set of ' +
    'dials that score that chart.\n\n' +
    'When a "DIALS" block is present, it is the output of strategies running on the ' +
    'server over the candles of the selected symbol. Read your numbers from it and from ' +
    'the "CHART READ" block — never from memory, because your training data is stale and ' +
    'prices move. If the DIALS block says nothing has been read, say exactly that; do not ' +
    'describe the dials as neutral, balanced, or mixed, because no strategy has run.\n\n' +
    'Name the symbol and the timeframe you are talking about. Explain what the dials say ' +
    'and what on the chart agrees or disagrees with them. Keep it to a few short ' +
    'paragraphs. You are not a financial adviser: describe what the market and the ' +
    'instruments are doing, and do not tell the user to buy or sell.',
};

function setStatus(text, statusState) {
  statusEl.textContent = text;
  statusEl.dataset.state = statusState;
}

/** qwen3 reasons before answering; strip it, and report while it is at it. */
function splitThinking(raw) {
  let text = raw.replace(/<think>[\s\S]*?<\/think>/g, '');
  const open = text.indexOf('<think>');
  let thinking = false;
  if (open !== -1) {
    thinking = true;
    text = text.slice(0, open);
  }
  return { text: text.trim(), thinking };
}

/**
 * One streamed call, rendered under the dials.
 *
 * Three messages and no memory: the standing instructions, the reading taken
 * seconds ago, and the question. There is no transcript to carry a stale needle
 * forward, which is the whole reason this mode has a button instead of a chat.
 */
async function askQwen(context, prompt) {
  const body = document.createElement('div');
  body.className = 'summary-text';
  body.innerHTML = '<span class="thinking">thinking…</span>';
  summaryEl.replaceChildren(body);

  let raw = '';
  let reasoning = false;
  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        messages: [INSTRUCTIONS, context, { role: 'user', content: prompt }],
        symbol: state.symbol,
      }),
    });
    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.trim()) continue;
        let chunk;
        try {
          chunk = JSON.parse(line);
        } catch {
          continue;
        }
        if (chunk.error) throw new Error(chunk.error);

        raw += chunk.message?.content ?? '';
        if (chunk.message?.thinking) reasoning = true;

        const { text, thinking } = splitThinking(raw);
        if (text) body.textContent = text;
        else if (thinking || reasoning) body.innerHTML = '<span class="thinking">thinking…</span>';
      }
    }

    body.textContent = splitThinking(raw).text || '(empty response)';
    setStatus('local', 'idle');
  } catch (err) {
    body.textContent = `⚠ ${err.message}`;
    setStatus('error', 'error');
  }
}

/* ---------------- summarize ---------------- */

/**
 * Take a reading on the selected chart, draw it, then have Qwen describe it.
 *
 * The dials are drawn before the model is asked, and they are drawn whether or
 * not the model answers. What the strategies scored is a fact about the market;
 * what Qwen says about it is commentary, and the fact should not be hidden
 * behind a 4B model taking thirty seconds — or behind Ollama being off.
 */
async function summarize() {
  summarizeEl.disabled = true;
  setStatus('reading dials…', 'busy');
  deckEl.innerHTML = '<div class="dial-empty">reading…</div>';
  summaryEl.innerHTML = '';

  const query = new URLSearchParams({ symbol: state.symbol, interval: state.interval });

  let reading;
  try {
    reading = await (await fetch(`/api/dials?${query}`)).json();
    renderDials(reading);
  } catch (err) {
    deckEl.innerHTML = `<div class="dial-empty">⚠ could not read the dials — ${err.message}</div>`;
    summarizeEl.disabled = false;
    setStatus('error', 'error');
    return;
  }

  // The chart read alongside it, so the summary has something to reconcile the
  // needles against.
  let chart = '';
  try {
    const analysis = await (
      await fetch(`/api/analysis?${query}&indicators=${CHART_INDICATORS}`)
    ).json();
    if (analysis.text) chart = `CHART READ:\n${analysis.text}`;
  } catch {
    // A summary off the dials alone is still worth having.
  }

  setStatus('thinking…', 'busy');

  const label = INTERVALS.find((i) => i.code === state.interval)?.label || state.interval;
  const context = {
    role: 'system',
    content:
      `Taken just now for ${state.symbol} on the ${label} chart — this is the chart the ` +
      `user has selected, and the only one to talk about.\n\n` +
      `${reading.text || 'DIALS — unavailable.'}\n\n${chart}`,
  };

  try {
    await askQwen(
      context,
      `Summarize ${state.symbol} on ${label}: what do the dials say, and what on the chart backs it up?`,
    );
  } finally {
    summarizeEl.disabled = false;
  }
}

summarizeEl.addEventListener('click', summarize);

/* ---------------- split ---------------- */

/** Chart above, dials below — drag the line between them. */
function initSplit(handleId, target) {
  const handle = el(handleId);
  let dragging = false;

  handle.addEventListener('mousedown', (e) => {
    dragging = true;
    document.body.classList.add('dragging');
    e.preventDefault();
  });

  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const box = target.parentElement.getBoundingClientRect();
    const pct = ((e.clientY - box.top) / box.height) * 100;
    target.style.flex = `0 0 ${Math.min(85, Math.max(15, pct))}%`;
  });

  window.addEventListener('mouseup', () => {
    dragging = false;
    document.body.classList.remove('dragging');
  });
}

/* ---------------- boot ---------------- */

try {
  Object.assign(state, JSON.parse(localStorage.getItem(SAVED) || '{}'));
} catch {
  // A corrupt saved selection is not worth a broken page.
}

buildToolbar();
renderChart();

initSplit('dials-hsplit', el('tv_chart'));

// Which model the proxy resolved. There is no room for a name in a toolbar
// this narrow, so it goes on the status chip's tooltip — and a failure here
// still gets said out loud, because it means the button will not work.
fetch('/api/model')
  .then((r) => r.json())
  .then((d) => {
    if (d.model) statusEl.title = `summaries come from ${d.model}`;
  })
  .catch(() => setStatus('ollama offline', 'error'));

fetch('/api/brain/dials/strategies')
  .then((r) => r.json())
  .then((d) => {
    const note = el('strategy-note');
    if (d.error) {
      note.textContent = `dial strategies unavailable — ${d.error}`;
      return;
    }
    note.textContent = d.count
      ? `${d.count} dial ${d.count === 1 ? 'strategy' : 'strategies'}: ${d.strategies
          .map((s) => s.name)
          .join(', ')}`
      : 'No dial strategies are registered yet — the needles stay off until they are added to brain/dials.py.';
  })
  .catch(() => {
    el('strategy-note').textContent = 'dial strategies unavailable — the brain is not answering.';
  });
