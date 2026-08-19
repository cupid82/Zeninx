/**
 * News mode — the headline wire and the economic calendar, kept current.
 *
 * One request drives the whole page: /api/news returns the merged stream and
 * the week's calendar together, because both halves come from feeds the server
 * already caches and two round trips would buy nothing. Everything below is
 * rendering and filtering; no decision is made here.
 *
 * "Live" is a poll, not a socket. The upstream feeds are files that change
 * every few minutes, so a socket would spend the day idle to save a request a
 * minute. The poll pauses while the tab is hidden — a backgrounded window has
 * nobody to show a headline to — and fires once immediately on return, so
 * coming back to the tab shows current news rather than whatever was on screen
 * when it was left.
 *
 * Times arrive as ISO instants and are rendered with toLocale*, so the reader
 * sees their own clock. This matters more than it looks: the calendar's source
 * feed is published in UTC, and a trader reading "2:30pm" for an event that
 * fires at 8:00pm their time has been misled by the page, not by the data.
 */

const $ = (id) => document.getElementById(id);

const REFRESH_MS = 60_000;

/** Escape anything that came off a feed before it becomes markup. */
const esc = (value) =>
  String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[c]);

/* ---------------- state ---------------- */

let items = [];        // merged wire
let events = [];       // calendar
let feeds = [];        // per-source status
let payload = {};      // last response, for the footer
let seen = new Set();  // urls rendered before, so arrivals can be marked
let firstLoad = true;

let tab = 'wire';
let search = '';
const mutedSources = new Set();          // sources switched off in the wire
const impacts = new Set(['high', 'medium', 'low']);
let upcomingOnly = false;

let timer = null;
let lastFetch = null;

/* ---------------- time ---------------- */

const asDate = (iso) => (iso ? new Date(iso) : null);

const clock = (iso) => {
  const d = asDate(iso);
  return d ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
};

const day = (iso) => {
  const d = asDate(iso);
  return d ? d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }) : 'Undated';
};

/** "just now" / "6 min ago" / "3 h ago" — past only. */
function ago(iso) {
  const d = asDate(iso);
  if (!d) return '';

  const mins = Math.round((Date.now() - d.getTime()) / 60_000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  if (mins < 60 * 24) return `${Math.round(mins / 60)} h ago`;
  return `${Math.round(mins / (60 * 24))} d ago`;
}

/** "in 12 min" / "in 3 h 20 min" — for the next release. */
function until(iso) {
  const d = asDate(iso);
  if (!d) return '';

  const mins = Math.round((d.getTime() - Date.now()) / 60_000);
  if (mins <= 0) return 'now';
  if (mins < 60) return `in ${mins} min`;

  const hours = Math.floor(mins / 60);
  if (hours < 24) return `in ${hours} h ${mins % 60} min`;
  return `in ${Math.round(hours / 24)} d`;
}

/* ---------------- fetch ---------------- */

async function load({ manual = false } = {}) {
  if (manual) setStatus('loading', 'fetching…');

  try {
    const res = await fetch('/api/news');
    const data = await res.json();

    payload = data;
    items = Array.isArray(data.items) ? data.items : [];
    events = Array.isArray(data.calendar) ? data.calendar : [];
    feeds = Array.isArray(data.feeds) ? data.feeds : [];
    lastFetch = Date.now();

    renderSources();
    render();

    // The first paint marks nothing as new — on a cold page every item is.
    if (firstLoad) {
      seen = new Set(items.map((i) => i.url));
      firstLoad = false;
    }
  } catch (err) {
    setStatus('off', err.message);
  }
}

/* ---------------- status ---------------- */

function setStatus(state, text) {
  const el = $('news-status');
  el.dataset.state = state;
  el.textContent = text;
}

/** Re-stamped on a timer so "2 min ago" does not sit there saying "just now". */
function tickStatus() {
  if (!lastFetch) return;

  const failed = payload.errors && Object.keys(payload.errors).length;
  const secs = Math.round((Date.now() - lastFetch) / 1000);
  const when = secs < 60 ? `${secs}s ago` : `${Math.round(secs / 60)} min ago`;

  setStatus(payload.stale || failed ? 'warn' : 'on', `updated ${when}`);
  if (tab === 'calendar') renderNext();
}

/* ---------------- wire ---------------- */

function renderSources() {
  const names = [...new Set(feeds.map((f) => f.name.split(' · ')[0]))];

  $('wire-sources').innerHTML = names
    .map((name) => {
      // A feed that failed but is still showing held headlines is not broken —
      // only one contributing nothing at all is.
      const broken = feeds.filter((f) => f.name.startsWith(name)).every((f) => f.error && !f.count);
      const off = mutedSources.has(name);
      return `<button type="button" class="news-chip${off ? '' : ' on'}${broken ? ' broken' : ''}"
        data-source="${esc(name)}"${broken ? ' title="this source is not answering"' : ''}>${esc(name)}</button>`;
    })
    .join('');
}

const visibleItems = () =>
  items.filter((item) => {
    if (mutedSources.has(item.source)) return false;
    if (!search) return true;
    const hay = `${item.title} ${item.preview} ${item.source} ${item.section}`.toLowerCase();
    return hay.includes(search);
  });

function renderWire() {
  const list = visibleItems();

  if (!list.length) {
    $('wire-list').innerHTML = `<p class="news-empty">${
      items.length ? 'Nothing matches that filter.' : 'No headlines yet.'
    }</p>`;
    return;
  }

  $('wire-list').innerHTML = list
    .map((item) => {
      const fresh = !firstLoad && !seen.has(item.url);
      const impact = item.impact ? `<span class="news-dot ${esc(item.impact)}" title="${esc(item.impact)} impact"></span>` : '';

      return `
        <article class="news-item${fresh ? ' is-new' : ''}">
          ${item.image ? `<img class="news-thumb" src="${esc(item.image)}" alt="" loading="lazy"
            onerror="this.remove()" />` : ''}
          <div class="news-item-body">
            <div class="news-meta">
              ${impact}
              <span class="news-source">${esc(item.source)}</span>
              ${item.section ? `<span class="news-section">${esc(item.section)}</span>` : ''}
              <span class="news-time" title="${esc(asDate(item.at)?.toLocaleString() || '')}">${esc(ago(item.at))}</span>
              ${item.comments ? `<span class="news-comments">${item.comments} comments</span>` : ''}
            </div>
            <a class="news-title" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a>
            ${item.preview ? `<p class="news-preview">${esc(item.preview)}</p>` : ''}
          </div>
        </article>`;
    })
    .join('');

  // Everything on screen counts as seen from here on.
  for (const item of list) seen.add(item.url);
}

/* ---------------- calendar ---------------- */

const visibleEvents = () =>
  events.filter((e) => {
    if (!impacts.has(e.impact)) return false;
    if (upcomingOnly && (!e.at || new Date(e.at) < Date.now())) return false;
    return true;
  });

/** The next release that has not fired yet, whatever the filters are set to. */
const nextEvent = () =>
  events.find((e) => e.at && new Date(e.at).getTime() > Date.now() && e.impact === 'high') ||
  events.find((e) => e.at && new Date(e.at).getTime() > Date.now());

function renderNext() {
  const e = nextEvent();
  const box = $('cal-next');

  if (!e) {
    box.hidden = true;
    return;
  }

  box.hidden = false;
  box.innerHTML = `
    <span class="news-next-label">Next</span>
    <span class="news-dot ${esc(e.impact)}"></span>
    <span class="news-cur">${esc(e.currency)}</span>
    <span class="news-next-title">${esc(e.title)}</span>
    <span class="news-next-when">${esc(clock(e.at))} · ${esc(until(e.at))}</span>`;
}

function renderCalendar() {
  const list = visibleEvents();
  renderNext();

  if (!list.length) {
    $('cal-list').innerHTML = `<p class="news-empty">${
      events.length ? 'Nothing matches that filter.' : 'Calendar unavailable.'
    }</p>`;
    return;
  }

  // Grouped by the reader's own day, not the feed's — an event at 23:50 UTC
  // belongs to tomorrow for anyone east of London, and should sit under it.
  const days = new Map();
  for (const e of list) {
    const key = day(e.at);
    if (!days.has(key)) days.set(key, []);
    days.get(key).push(e);
  }

  const today = new Date().toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });

  $('cal-list').innerHTML = [...days.entries()]
    .map(([label, rows]) => `
      <section class="news-cal-day">
        <h2 class="news-cal-date${label === today ? ' is-today' : ''}">${esc(label)}</h2>
        ${rows.map(calendarRow).join('')}
      </section>`)
    .join('');
}

function calendarRow(e) {
  const past = e.at && new Date(e.at) < Date.now();
  const cell = (label, value) =>
    `<span class="news-cell"><span class="news-cell-label">${label}</span>${esc(value || '—')}</span>`;

  const title = e.url
    ? `<a class="news-cal-title" href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}</a>`
    : `<span class="news-cal-title">${esc(e.title)}</span>`;

  return `
    <article class="news-cal-row${past ? ' is-past' : ''}">
      <span class="news-cal-time">${esc(clock(e.at))}</span>
      <span class="news-cur">${esc(e.currency)}</span>
      <span class="news-dot ${esc(e.impact)}" title="${esc(e.impact)} impact"></span>
      ${title}
      <span class="news-cal-figures">
        ${e.actual ? `<span class="news-cell news-actual"><span class="news-cell-label">actual</span>${esc(e.actual)}</span>` : ''}
        ${cell('forecast', e.forecast)}
        ${cell('previous', e.previous)}
      </span>
    </article>`;
}

/* ---------------- shell ---------------- */

/**
 * Three states per feed, and the middle one is the point: a source that did not
 * answer this time but whose headlines are still on screen is holding, not
 * dead, and saying "unavailable" under a list of its stories would be a lie.
 */
function renderFoot() {
  $('news-foot').innerHTML = feeds
    .map((f) => {
      const held = Boolean(f.error && f.count);
      const cls = f.error && !f.count ? ' broken' : held ? ' holding' : '';
      const note = f.error && !f.count ? '· unavailable' : held ? `· ${f.count} · held from ${ago(f.heldSince)}` : `· ${f.count}`;

      return `<span class="news-feed${cls}" title="${esc(f.error || f.url)}">${esc(f.name)} ${esc(note)}</span>`;
    })
    .join('');
}

function render() {
  $('panel-wire').hidden = tab !== 'wire';
  $('panel-calendar').hidden = tab !== 'calendar';

  // Both counts are stamped whichever tab is open, so the one you are not
  // looking at still tells you whether it has anything.
  $('count-wire').textContent = items.length || '';
  $('count-calendar').textContent = events.length || '';

  if (tab === 'wire') renderWire();
  else renderCalendar();

  renderFoot();
  tickStatus();
}

/* ---------------- events ---------------- */

$('news-tabs').addEventListener('click', (e) => {
  const button = e.target.closest('.news-tab');
  if (!button) return;

  tab = button.dataset.tab;
  for (const b of $('news-tabs').querySelectorAll('.news-tab')) {
    if (b === button) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  }
  render();
});

$('wire-search').addEventListener('input', (e) => {
  search = e.target.value.trim().toLowerCase();
  renderWire();
});

$('wire-sources').addEventListener('click', (e) => {
  const chip = e.target.closest('.news-chip');
  if (!chip) return;

  const name = chip.dataset.source;
  if (mutedSources.has(name)) mutedSources.delete(name);
  else mutedSources.add(name);

  chip.classList.toggle('on', !mutedSources.has(name));
  renderWire();
});

$('cal-impacts').addEventListener('click', (e) => {
  const chip = e.target.closest('.news-chip');
  if (!chip) return;

  const level = chip.dataset.impact;
  if (impacts.has(level)) impacts.delete(level);
  else impacts.add(level);

  chip.classList.toggle('on', impacts.has(level));
  renderCalendar();
});

$('cal-upcoming').addEventListener('change', (e) => {
  upcomingOnly = e.target.checked;
  renderCalendar();
});

$('news-refresh').addEventListener('click', () => load({ manual: true }));

/**
 * Polling stops with the tab. Nothing is being shown to anyone, and the feeds
 * would keep being asked anyway.
 */
function schedule() {
  clearInterval(timer);
  if (!document.hidden) timer = setInterval(load, REFRESH_MS);
}

document.addEventListener('visibilitychange', () => {
  schedule();
  if (!document.hidden) load();
});

/* ---------------- start ---------------- */

for (const chip of $('cal-impacts').querySelectorAll('.news-chip')) chip.classList.add('on');

// The relative stamps drift as the page sits; a second ticker keeps them honest
// without refetching anything.
setInterval(tickStatus, 15_000);

load();
schedule();
