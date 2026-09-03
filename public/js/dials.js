/**
 * Dials mode: the selected chart on top, its needles underneath, one button.
 *
 * FOUR RULES SHAPE THIS FILE.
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
 * needle at an angle the server gave it. What deflects a needle is in
 * brain/dials.py for the chart dials and newsbias.js for the news ones; what a
 * set of needles adds up to is in dialdeck.js, which the server loads too so
 * that the page and the prompt can never disagree about the arithmetic.
 *
 * THIRD, the deck is three tiers and the reader owns the middle of it. One
 * Summary, five categories, and every individual dial underneath its category
 * with a switch. Switching one off removes it from its category's average and
 * from the Summary immediately — no refetch, because the readings are already
 * here and re-reading the chart to answer "what if I ignored RSI" would put a
 * network round trip in the middle of a question that is pure arithmetic.
 * Which dials are off is remembered between visits.
 *
 * FOURTH, there is no conversation here. Google is reached through one button and
 * every press is a fresh three-message call: the standing instructions, the
 * reading taken a moment ago, and the question. Nothing is carried between
 * presses, so a summary can never quote a needle from a different symbol or
 * from ten minutes ago. The same button stops it: a 4B model that has decided
 * to think for two minutes should not hold the page hostage.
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
 * Every indicator market.js can compute, not the eight the toolbar draws.
 *
 * The deck is fifty-odd instruments and the model is being asked to reconcile
 * them against the chart. Handing it a partial chart to do that with is the
 * same mistake Autotrade avoids by reading `all` — it would be reasoning about
 * an Ichimoku cloud or a Supertrend flip that it cannot see.
 */
const CHART_INDICATORS = 'all';

const SAVED = 'dials-mode-state';

/**
 * Which dials the reader has switched off, by name.
 *
 * Stored as the off list rather than the on list on purpose: a dial added to
 * the deck in a later version should arrive switched on, not silently missing
 * because it was not in a set saved months ago.
 */
const SAVED_OFF = 'dials-mode-off';

const state = {
  symbol: 'OANDA:XAUUSD',
  interval: '15',
};

/** Name -> true for every dial the reader has switched off. */
let off = {};

/** The last reading, kept so a switch can be answered without refetching. */
let reading = null;

/** The AbortController of whatever Summarize is currently doing, or null. */
let running = null;

const el = (id) => document.getElementById(id);

const summaryRowEl = el('summary-row');
const categoryRowEl = el('category-row');
const leavesEl = el('leaves');
const summaryEl = el('summary');
const statusEl = el('status');
const summarizeEl = el('summarize');
const noteEl = el('strategy-note');

const isOn = (dial) => !off[dial.name];

/* ---------------- gauge drawing ---------------- */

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

const escapeHtml = (text) =>
  String(text ?? '').replace(/[&<>"']/g, (c) => `&${{ '&': 'amp', '<': 'lt', '>': 'gt', '"': 'quot', "'": '#39' }[c]};`);

/**
 * One dial as SVG.
 *
 * `gauge` null, or a gauge with `reading: false`, means there is nothing to
 * show: the arc is drawn grey and the needle is left off entirely. Drawing a
 * needle at zero there would be inventing a reading, and Neutral is a market
 * opinion that nobody has expressed.
 */
function gaugeSvg(name, gauge, { size = 'mid', labels = true } = {}) {
  const has = gauge && gauge.reading !== false && Number.isFinite(gauge.score);
  const score = has ? gauge.score : 0;
  const band = has ? DialDeck.bandFor(score) : null;

  // The track, then the live band on top of it — the rest of the arc stays
  // grey so the eye goes to the one segment that is being claimed.
  const track = `<path class="dial-track" d="${arcPath(-1, 1, R)}" />`;
  const live = band
    ? `<path class="dial-band" data-tone="${band.tone}" d="${arcPath(band.from, band.to, R)}" />`
    : '';

  const labelText = labels
    ? DialDeck.BANDS.map((b) => {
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
      }).join('')
    : '';

  let needle = '';
  if (has) {
    const [tx, ty] = pointAt(angleFor(score), R - 12);
    needle =
      `<line class="dial-needle" x1="${CX}" y1="${CY}" x2="${tx.toFixed(2)}" y2="${ty.toFixed(2)}" />` +
      `<circle class="dial-hub" cx="${CX}" cy="${CY}" r="4.5" />`;
  }

  // 138 tall fits the labelled faces; the compact ones lose the label ring and
  // the height that went with it.
  const box = labels ? '0 0 200 138' : '18 30 164 84';

  return (
    `<svg viewBox="${box}" role="img" aria-label="${escapeHtml(name)}: ${has ? band.label : 'no reading'}" data-size="${size}">` +
    `${track}${live}${labelText}${needle}</svg>`
  );
}

/** The score, spelled out, under a gauge. */
function readingHtml(gauge) {
  if (!gauge || gauge.reading === false || !Number.isFinite(gauge.score)) {
    return '<div class="dial-reading" data-tone="none">No reading</div>';
  }
  const band = DialDeck.bandFor(gauge.score);
  return (
    `<div class="dial-reading" data-tone="${band.tone}">${band.label}` +
    `<span class="dial-score">${gauge.score >= 0 ? '+' : ''}${gauge.score.toFixed(2)}</span></div>`
  );
}

function countsHtml(gauge, total) {
  if (!gauge || gauge.reading === false) {
    return `<div class="dial-counts"><span data-tone="none">${total ? `${total} dials, none reading` : 'nothing registered'}</span></div>`;
  }
  return `<div class="dial-counts">
      <span data-tone="sell">${gauge.counts.sell} sell</span>
      <span data-tone="flat">${gauge.counts.neutral} neutral</span>
      <span data-tone="buy">${gauge.counts.buy} buy</span>
    </div>`;
}

/* ---------------- the deck ---------------- */

/**
 * A leaf dial: one strategy, its needle, and its switch.
 *
 * The whole tile is the switch. A dial that has no opinion still draws — it is
 * the reader's dial to turn off whether or not it happened to speak on this
 * bar, and a deck that hid its silent members would move every other tile
 * under the reader's hands between readings.
 */
function leafHtml(dial) {
  const on = isOn(dial);
  const voted = DialDeck.voted(dial);
  const gauge = voted ? { score: Number(dial.strength) || 0, reading: true } : null;

  const line = voted
    ? dial.note || dial.direction
    : dial.reason || (reading ? 'no opinion on this bar' : 'not read yet');

  return `
    <button type="button" class="leaf" data-name="${escapeHtml(dial.name)}"
            data-on="${on ? '1' : '0'}" data-voted="${voted ? '1' : '0'}"
            aria-pressed="${on ? 'true' : 'false'}"
            title="${escapeHtml(dial.description || '')}${on ? '' : ' — switched off'}">
      <span class="leaf-head">
        <span class="leaf-switch" aria-hidden="true"></span>
        <span class="leaf-name">${escapeHtml(dial.name)}</span>
      </span>
      ${gaugeSvg(dial.name, on ? gauge : null, { size: 'leaf', labels: false })}
      <span class="leaf-reading" data-tone="${voted && on ? DialDeck.bandFor(gauge.score).tone : 'none'}">
        ${voted ? `${dial.direction}${on ? ` ${gauge.score >= 0 ? '+' : ''}${gauge.score.toFixed(2)}` : ''}` : '—'}
      </span>
      <span class="leaf-note">${escapeHtml(line)}</span>
    </button>`;
}

/** The leaves of one category, grouped by their group label. */
/**
 * Which category sections the reader has collapsed.
 *
 * Read off the DOM before each render and put back afterwards. Every switch
 * rebuilds the whole leaf list, and a category that sprang open again each
 * time one of its dials was clicked would fight the reader for the scroll
 * position.
 */
let openSections = null;

function readOpenSections() {
  const found = new Map();
  for (const node of leavesEl.querySelectorAll('.dial-cat')) {
    found.set(node.dataset.category, node.open);
  }
  if (found.size) openSections = found;
}

function categorySectionHtml(category) {
  const groups = new Map();
  for (const dial of category.members) {
    if (!groups.has(dial.group)) groups.set(dial.group, []);
    groups.get(dial.group).push(dial);
  }

  const onCount = category.members.filter(isOn).length;

  const body = category.members.length
    ? [...groups]
        .map(
          ([group, dials]) => `
        <div class="leaf-group">
          <h4>${escapeHtml(group)}</h4>
          <div class="leaf-grid">${dials.map(leafHtml).join('')}</div>
        </div>`,
        )
        .join('')
    : `<p class="dial-empty">Nothing is registered in ${escapeHtml(category.name)} yet.</p>`;

  const open = openSections?.has(category.name) ? openSections.get(category.name) : true;

  return `
    <details class="dial-cat" data-category="${escapeHtml(category.name)}"${open ? ' open' : ''}>
      <summary>
        <span class="cat-name">${escapeHtml(category.name)}</span>
        <span class="cat-state" data-tone="${category.reading ? category.tone : 'none'}">
          ${category.reading ? `${category.label} ${category.score >= 0 ? '+' : ''}${category.score.toFixed(2)}` : 'no reading'}
        </span>
        <span class="cat-count">${onCount} of ${category.members.length} on</span>
        <span class="cat-actions">
          <button type="button" data-all="${escapeHtml(category.name)}">all</button>
          <button type="button" data-none="${escapeHtml(category.name)}">none</button>
        </span>
      </summary>
      ${body}
    </details>`;
}

/**
 * Draw the whole deck from the readings currently in hand.
 *
 * Called on load with a skeleton (every dial, no readings), after a reading,
 * and after every switch. One function for all three so there is no state the
 * page can get into that has never been rendered.
 */
/**
 * The deck as it should be drawn: every dial that exists, carrying whatever
 * was read for it.
 *
 * The union rather than either side alone, because the two halves fail
 * independently. If the brain is down the reading comes back with only the six
 * news dials in it, and rendering that would delete forty-six switches from
 * under the reader — they would not be off, they would be *gone*, and the
 * deck would silently become a news-only instrument. Starting from the known
 * list and overlaying what was read means a half-failure looks like a half
 * failure: the dials are all still there, and the ones that could not be read
 * say why.
 */
function currentDials() {
  const readings = new Map((reading?.dials || []).map((d) => [d.name, d]));
  const known = skeleton.map((dial) => readings.get(dial.name) || dial);
  const extra = (reading?.dials || []).filter((d) => !skeleton.some((s) => s.name === d.name));
  return [...known, ...extra];
}

function renderDeck() {
  readOpenSections();
  const dials = currentDials();
  const deck = DialDeck.aggregate(dials, isOn);

  summaryRowEl.innerHTML = `
    <figure class="dial big">
      <figcaption class="dial-name">Summary</figcaption>
      ${gaugeSvg('Summary', deck.summary)}
      ${readingHtml(deck.summary)}
      ${countsHtml(deck.summary, dials.length)}
    </figure>`;

  categoryRowEl.innerHTML = deck.categories
    .map(
      (category) => `
      <figure class="dial" data-category="${escapeHtml(category.name)}">
        <figcaption class="dial-name">${escapeHtml(category.name)}</figcaption>
        ${gaugeSvg(category.name, category, { labels: false })}
        ${readingHtml(category)}
        ${countsHtml(category, category.members.length)}
      </figure>`,
    )
    .join('');

  leavesEl.innerHTML = deck.categories.map(categorySectionHtml).join('');

  noteEl.innerHTML = describeDeckLine(deck, dials);
}

function describeDeckLine(deck, dials) {
  const offCount = dials.filter((d) => off[d.name]).length;
  const bits = [`${dials.length} dials`];

  if (reading) {
    bits.push(`${deck.counted} reading`);
    if (deck.silent) bits.push(`${deck.silent} with no opinion`);
  } else {
    bits.push('not read yet — press Summarize');
  }
  if (offCount) bits.push(`${offCount} switched off`);
  if (reading?.news?.stale) bits.push('news calendar is stale');
  if (deckError) bits.push(escapeHtml(deckError));

  return bits.join(' · ');
}

/**
 * Every dial that exists, with no reading attached.
 *
 * Fetched on load so the deck and its switches are on screen before any
 * candles are. A reader who wants Math off can turn it off and then take one
 * reading, instead of taking a reading, turning it off, and wondering whether
 * what they are looking at is still the same bar.
 */
let skeleton = [];
let deckError = '';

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
 * must not have. The switches survive: which dials a reader trusts is a
 * property of the reader, not of the symbol.
 */
function selectionChanged() {
  localStorage.setItem(SAVED, JSON.stringify(state));
  markToolbar();
  renderChart();
  reading = null;
  renderDeck();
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

/* ---------------- switches ---------------- */

function saveSwitches() {
  localStorage.setItem(SAVED_OFF, JSON.stringify(Object.keys(off)));
}

/**
 * A switch moved, so the averages above it are about a different set of dials.
 *
 * The deck is redrawn from the readings already in hand — no refetch. If a
 * summary is on screen it is left there and marked, because it is still a true
 * record of what the model was told; it is just no longer a description of
 * what the needles say.
 */
function switchesChanged() {
  saveSwitches();
  renderDeck();

  const body = summaryEl.querySelector('.summary-text');
  if (body && !summaryEl.querySelector('.summary-stale')) {
    summaryEl.insertAdjacentHTML(
      'afterbegin',
      '<p class="summary-stale">Dials have been switched since this summary was written — ' +
        'press Summarize again to have it read the deck as it stands now.</p>',
    );
  }
}

leavesEl.addEventListener('click', (e) => {
  const all = e.target.closest('[data-all]');
  const none = e.target.closest('[data-none]');
  const leaf = e.target.closest('.leaf');

  if (all || none) {
    // Inside a <summary>, so stop the click from also collapsing the section.
    e.preventDefault();
    const category = (all || none).dataset.all || (all || none).dataset.none;
    for (const dial of currentDials().filter((d) => d.category === category)) {
      if (all) delete off[dial.name];
      else off[dial.name] = true;
    }
    switchesChanged();
    return;
  }

  if (!leaf) return;
  const name = leaf.dataset.name;
  if (off[name]) delete off[name];
  else off[name] = true;
  switchesChanged();
});

/* ---------------- google ---------------- */

/**
 * What the model may do here, beyond talking.
 *
 * The dials name real levels — "bullish block at 1.16920", "buy side swept at
 * 4668.30" — and until now those numbers went past in prose and were gone. A
 * level worth naming is worth marking, so the model may end its answer with a
 * JSON block asking for objects to be drawn, and the page applies it through
 * the same validated path Autotrade uses: eight objects per symbol, every one
 * named, every one born on a bar.
 *
 * It is a request, not an action. `drawings.add` refuses what breaks the rules
 * and the refusal is shown rather than swallowed — a model that believes it
 * drew something it did not will discuss a level that is not on the chart.
 */
const DRAWING_CONTRACT =
  'DRAWING. You may mark levels the dials named. To do it, end your answer with a fenced ' +
  'json block — nothing after it:\n\n' +
  '```json\n' +
  '{"draw": [{"type": "ray|zone|trendline|fib", "name": "short name", "price": 0, ' +
  '"low": 0, "high": 0, "from_bars_ago": 0, "note": "why"}], "erase": ["drawing id"]}\n' +
  '```\n\n' +
  'A ray needs "price". A zone needs "low" and "high". A trendline needs "from_bars_ago", ' +
  '"from_price", "to_bars_ago" and "to_price". A fib needs "from_price" and "to_price".\n' +
  '- At most 8 objects per symbol and at most 4 changes per answer. Every object needs a name.\n' +
  '- Draw a level BEFORE price arrives, never after. A level drawn afterwards is a ' +
  'description that can never be wrong, and is worth nothing.\n' +
  '- Erase objects price has left behind; a broken level still on the chart pollutes every ' +
  'future read. The ids are in YOUR DRAWINGS.\n' +
  '- Only mark levels that appear in the blocks above, at the prices given there. Do not ' +
  'invent a number to draw.\n' +
  '- Nothing worth marking means no json block at all. An empty chart is better than a ' +
  'cluttered one.';

const INSTRUCTIONS = {
  role: 'system',
  content:
    'You are a concise trading assistant reading one chart at a time, next to a set of ' +
    'dials that score that chart.\n\n' +
    'When a "DIALS" block is present, it is the output of strategies running on the ' +
    'server over the candles of the selected symbol, arranged into categories. Read your ' +
    'numbers from it and from the "CHART READ" and "NEWS BRIEF" blocks — never from memory, ' +
    'because your training data is stale and prices move. If the DIALS block says nothing has ' +
    'been read, say exactly that; do not describe the dials as neutral, balanced, or mixed, ' +
    'because no strategy has run.\n\n' +
    'The reader can switch individual dials off. The block you are given is the deck as it ' +
    'stands, so describe what is in it and do not speculate about what a dial that is not ' +
    'listed might have said.\n\n' +
    'Name the symbol and the timeframe you are talking about. Explain what the dials say ' +
    'and what on the chart agrees or disagrees with them. Keep it to a few short ' +
    'paragraphs. You are not a financial adviser: describe what the market and the ' +
    'instruments are doing, and do not tell the user to buy or sell.\n\n' +
    DRAWING_CONTRACT,
};

function setStatus(text, statusState) {
  statusEl.textContent = text;
  statusEl.dataset.state = statusState;
}

/**
 * Pull the trailing json block out of an answer.
 *
 * Returns the prose and the parsed request separately. The block is removed
 * from what is displayed because it is an instruction to the app, not part of
 * the explanation — and a reader should see "drew ray PDH at 1.1720" rather
 * than a paragraph of braces.
 *
 * A block that will not parse is dropped silently *as a request* and left in
 * the prose, so nothing is applied off a half-written stream and nothing the
 * model actually said disappears.
 */
function splitDrawing(text) {
  // The last fenced block, wherever it sits. The contract asks for it at the
  // end and a 4B model will sometimes add a sentence after it anyway; dropping
  // that sentence to keep the rule tidy would be losing something the model
  // said in order to punish it for a formatting slip.
  const blocks = [...text.matchAll(/```json\s*([\s\S]*?)```/g)];
  if (!blocks.length) return { prose: text, request: null };

  const match = blocks[blocks.length - 1];
  const prose = (text.slice(0, match.index) + text.slice(match.index + match[0].length)).trim();

  try {
    const parsed = JSON.parse(match[1]);
    const draw = Array.isArray(parsed.draw) ? parsed.draw : [];
    const erase = Array.isArray(parsed.erase) ? parsed.erase : [];
    return { prose, request: draw.length || erase.length ? { draw, erase } : null };
  } catch {
    // Half a stream, or a model that wrote something that is not JSON. Nothing
    // is applied, and the text stays visible rather than vanishing into a
    // parse failure nobody sees.
    return { prose: text, request: null };
  }
}

/**
 * Apply what the model asked to draw, and say what happened to each one.
 *
 * Every outcome is rendered, refusals included. `drawings.add` enforces the
 * eight-object cap and the naming rule on the server, and a refusal that the
 * page swallowed would leave the model believing it had marked a level it had
 * not — which is worse than not drawing at all, because the next answer will
 * refer to it.
 */
async function applyDrawing(request, signal) {
  const panel = document.createElement('div');
  panel.className = 'summary-drawings';
  panel.textContent = 'marking the chart…';
  summaryEl.appendChild(panel);

  try {
    const res = await fetch('/api/drawings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol: state.symbol, interval: state.interval, ...request }),
      signal,
    });
    const result = await res.json();

    if (result.error) {
      panel.textContent = `⚠ ${result.error}`;
      return;
    }

    const mine = (result.objects || []).length;
    panel.innerHTML =
      `<h4>Marked on ${escapeHtml(state.symbol)} — ${mine}/${result.max} objects</h4>` +
      (result.outcomes || [])
        .map((o) => `<div class="drawn" data-ok="${o.ok ? '1' : '0'}">${escapeHtml(o.text)}</div>`)
        .join('');
  } catch (err) {
    if (err.name === 'AbortError') panel.remove();
    else panel.textContent = `⚠ could not apply the drawing — ${err.message}`;
  }
}

/** Google reasons before answering; strip it, and report while it is at it. */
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
 *
 * Aborting mid-stream keeps whatever has been written. Half an answer that the
 * reader chose to stop is not an error, and throwing it away would punish them
 * for pressing the button this page advertises.
 */
async function askGoogle(context, prompt, signal) {
  const body = document.createElement('div');
  body.className = 'summary-text';
  body.innerHTML = '<span class="thinking">thinking…</span>';
  summaryEl.replaceChildren(body);

  let raw = '';
  let reasoning = false;
  let thought = 0;
  const startedAt = Date.now();
  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        messages: [INSTRUCTIONS, context, { role: 'user', content: prompt }],
        symbol: state.symbol,
      }),
      signal,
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
        // Google streams its reasoning in `thinking`, not in `content`, so the
        // answer stays empty for as long as it reasons. Counting only content
        // meant the progress line sat at "0 characters" for a minute, which
        // reads as a hung page rather than a working one.
        if (chunk.message?.thinking) {
          reasoning = true;
          thought += String(chunk.message.thinking).length;
        }

        const { text, thinking } = splitThinking(raw);
        if (text) {
          body.textContent = text;
        } else if (thinking || reasoning) {
          // A minute of an unchanging "thinking…" is indistinguishable from a
          // hung page, and the reader's next move is to reload rather than to
          // press Stop. The counter is the difference.
          const seconds = Math.round((Date.now() - startedAt) / 1000);
          body.innerHTML =
            `<span class="thinking">thinking… ${seconds}s, ` +
            `${(thought + raw.length).toLocaleString()} characters of reasoning so far — ` +
            `press Stop to keep what is on screen</span>`;
        }
      }
    }

    const { prose, request } = splitDrawing(splitThinking(raw).text);
    body.textContent = prose || '(empty response)';
    setStatus('local', 'idle');
    return request;
  } catch (err) {
    if (err.name === 'AbortError') {
      const written = splitThinking(raw).text;
      // The json block is only applied on a completed answer. A stream stopped
      // halfway can hold half a request, and half a request is not one.
      body.textContent = splitDrawing(written).prose || '(stopped before it said anything)';
      body.insertAdjacentHTML('beforeend', '<span class="thinking"> — stopped</span>');
      return null;
    }
    body.textContent = `⚠ ${err.message}`;
    setStatus('error', 'error');
  }

  return null;
}

/* ---------------- summarize ---------------- */

function setRunning(is) {
  summarizeEl.dataset.running = is ? '1' : '0';
  summarizeEl.textContent = is ? 'Stop' : 'Summarize';
  summarizeEl.title = is
    ? 'Stop reading and leave whatever has arrived on screen'
    : 'Read the dials on the selected chart, then have Google summarise it';
}

/**
 * Take a reading on the selected chart, draw it, then have Google describe it.
 *
 * The dials are drawn before the model is asked, and they are drawn whether or
 * not the model answers. What the strategies scored is a fact about the market;
 * what Google says about it is commentary, and the fact should not be hidden
 * behind a 4B model taking thirty seconds — or behind Ollama being off.
 */
async function summarize() {
  // Second press while one is in flight: stop, and leave everything drawn.
  if (running) {
    running.abort();
    return;
  }

  const controller = new AbortController();
  running = controller;
  setRunning(true);
  setStatus('reading dials…', 'busy');
  summaryEl.innerHTML = '';

  const query = new URLSearchParams({ symbol: state.symbol, interval: state.interval });

  try {
    const res = await fetch(`/api/dials?${query}`, { signal: controller.signal });
    reading = await res.json();
    renderDeck();
  } catch (err) {
    if (err.name !== 'AbortError') {
      noteEl.textContent = `could not read the dials — ${err.message}`;
      setStatus('error', 'error');
    } else {
      setStatus('stopped', 'idle');
    }
    running = null;
    setRunning(false);
    return;
  }

  if (reading.error) {
    // Whatever came back is not a reading of this chart. The deck falls back
    // to the skeleton rather than showing a partial one as though it were
    // complete.
    const why = reading.error;
    reading = null;
    renderDeck();
    noteEl.textContent = `could not read the dials — ${why}`;
    setStatus('error', 'error');
    running = null;
    setRunning(false);
    return;
  }

  // The chart read alongside it, so the summary has something to reconcile the
  // needles against — and the objects it has already drawn on this symbol, so
  // it can refer to them, measure price against them, and erase the ones price
  // has left behind instead of drawing the same level a second time.
  let chart = '';
  let drawn = '';
  try {
    const [analysis, objects] = await Promise.all([
      fetch(`/api/analysis?${query}&indicators=${CHART_INDICATORS}`, {
        signal: controller.signal,
      }).then((r) => r.json()),
      fetch(`/api/drawings?${query}`, { signal: controller.signal }).then((r) => r.json()),
    ]);
    if (analysis.text) chart = `CHART READ:\n${analysis.text}`;
    if (objects.text) drawn = objects.text;
  } catch (err) {
    if (err.name === 'AbortError') {
      setStatus('stopped', 'idle');
      running = null;
      setRunning(false);
      return;
    }
    // A summary off the dials alone is still worth having.
  }

  setStatus('thinking…', 'busy');

  const label = INTERVALS.find((i) => i.code === state.interval)?.label || state.interval;

  // Built from the deck on screen, switches included, rather than from the
  // server's own text: the model is told exactly what the reader is looking at.
  const deck = DialDeck.aggregate(reading.dials, isOn);
  const dialsBlock = DialDeck.describe(deck, {
    symbol: state.symbol,
    interval: label,
    bars: reading.bars,
    price: reading.price,
  });

  const news = reading.news?.brief ? `${reading.news.brief}\n\n${reading.news.instructions}` : '';

  const context = {
    role: 'system',
    content:
      `Taken just now for ${state.symbol} on the ${label} chart — this is the chart the ` +
      `user has selected, and the only one to talk about.\n\n` +
      [dialsBlock, chart, news, drawn].filter(Boolean).join('\n\n'),
  };

  try {
    const request = await askGoogle(
      context,
      `Summarize ${state.symbol} on ${label}: what do the dials say, and what on the chart backs it up?`,
      controller.signal,
    );
    if (request && !controller.signal.aborted) await applyDrawing(request, controller.signal);
  } finally {
    running = null;
    setRunning(false);
    if (statusEl.dataset.state === 'busy') setStatus('local', 'idle');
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
  for (const name of JSON.parse(localStorage.getItem(SAVED_OFF) || '[]')) off[name] = true;
} catch {
  // A corrupt saved selection is not worth a broken page.
  off = {};
}

buildToolbar();
renderChart();
renderDeck();

initSplit('dials-hsplit', el('tv_chart'));

// The proxy is asked for its model purely to find out whether it answers at
// all: a failure here has to be said out loud, because it means the button
// will not work. The toolbar is too narrow for a name, so the credit goes on
// the status chip's tooltip.
fetch('/api/model')
  .then((r) => r.json())
  .then(() => {
    statusEl.title = 'summaries come from Google';
  })
  .catch(() => setStatus('ollama offline', 'error'));

// The deck itself, before any candles: every dial, its category and its switch.
fetch('/api/dials/strategies')
  .then((r) => r.json())
  .then((d) => {
    skeleton = (d.strategies || []).map((s) => ({ ...s, direction: null }));
    if (d.error) deckError = `chart dials unavailable — ${d.error}`;
    renderDeck();
  })
  .catch((err) => {
    deckError = `the dial list could not be loaded — ${err.message}`;
    renderDeck();
  });
