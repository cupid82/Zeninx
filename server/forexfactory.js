/**
 * Forex Factory — the wire and the calendar, fetched server-side.
 *
 * News mode needs two different things from the same site, and they arrive in
 * two very different shapes:
 *
 *   stories    https://www.forexfactory.com/news
 *   calendar   https://nfs.faireconomy.media/ff_calendar_thisweek.xml
 *
 * The calendar is a real XML feed and is parsed as one. The news is not: Forex
 * Factory retired its RSS (rss.php now 404s) and the flex.php ajax endpoint
 * that replaced it ignores every setting you pass and returns the same five
 * items. What it does still do is ship the full front page as JSON embedded in
 * the markup — each <hot-stories-component> and <news-block-component> carries
 * a `data-items` attribute holding the stories with every field already
 * separated: id, dateline, title, preview, source, impact, picture. So the
 * page is fetched and that attribute is read, rather than scraping the rendered
 * HTML. It is the same data the site's own client renders from, so it breaks
 * only if they change the payload, not if they restyle a headline.
 *
 * Fetching happens here rather than in the browser for the reason at the top of
 * server.js — the page only ever talks to its own origin, so no CORS grant from
 * forexfactory.com is needed and no key is involved.
 *
 * Both responses are windows-1252, and both double-escape: the JSON sits inside
 * an HTML attribute, so a bullet reaches us as `&amp;#x95;` and has to survive
 * two decode passes before it is a bullet again. decodeEntities() is applied
 * once to the attribute and once more to each text field it yields.
 *
 * Times: the XML calendar's clock carries no zone and is easy to misread — it
 * is UTC, not local and not New York. Anchored against releases whose clock is
 * fixed by the issuer (Crude Oil Inventories reads 2:30pm = 10:30am ET, FOMC
 * Minutes 6:00pm = 2:00pm ET), and confirmed by the JSON feed, which states the
 * offset outright. Every event leaves here as an ISO instant so the browser can
 * render it in whatever zone the reader is actually in.
 */

const NEWS_URL = 'https://www.forexfactory.com/news';

/**
 * The calendar ships in two formats and neither is a superset of the other, so
 * both are read and merged: the JSON carries a real offset-bearing timestamp
 * (`2026-08-16T18:30:00-04:00`), the XML carries the link to the event's page.
 * The JSON is the one that decides what time an event is at.
 */
const CALENDAR_JSON_URL = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json';
const CALENDAR_XML_URL = 'https://nfs.faireconomy.media/ff_calendar_thisweek.xml';

/**
 * Forex Factory serves a bot wall to obviously-scripted clients, so the request
 * looks like a browser. Nothing here is logged in — this is the same anonymous
 * page any visitor gets.
 */
const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

const FETCH_TIMEOUT_MS = 15_000;

/**
 * How long a fetched copy is served before going back to the source.
 *
 * The news page is ~260KB and the mode polls on a timer, so an uncached fetch
 * per poll per open tab would be a lot of traffic aimed at someone else's
 * server for data that changes every few minutes. The calendar is a static file
 * republished weekly; ten minutes is already generous for it.
 */
const STORIES_TTL_MS = 60_000;
const CALENDAR_TTL_MS = 600_000;

/** { at, value } per feed — `value` is kept on failure so the UI can go stale rather than blank. */
const cache = new Map();

/* ---------------- text ---------------- */

const decoder = new TextDecoder('windows-1252');

/** Bytes 0x80–0x9F are printable in windows-1252 and control codes in latin1. */
const cp1252 = (code) =>
  code >= 0x80 && code <= 0x9f ? decoder.decode(Uint8Array.of(code)) : String.fromCodePoint(code);

const NAMED = {
  amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ',
  hellip: '…', mdash: '—', ndash: '–', rsquo: '’',
  lsquo: '‘', ldquo: '“', rdquo: '”', trade: '™',
};

/**
 * One pass, deliberately. A second pass would turn a literal `&amp;quot;` — text
 * that is meant to read as `&quot;` — into a quote mark and corrupt the JSON
 * this is about to be parsed as.
 */
const decodeEntities = (text) =>
  String(text ?? '').replace(/&(?:#[xX]([0-9a-fA-F]+)|#(\d+)|([a-zA-Z]+));/g, (whole, hex, dec, name) => {
    if (hex) return cp1252(parseInt(hex, 16));
    if (dec) return cp1252(parseInt(dec, 10));
    return NAMED[name.toLowerCase()] ?? whole;
  });

/** Previews carry inline markup (`<span class="flexposts__storylabel">charts</span>`). */
const stripTags = (html) =>
  String(html ?? '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

/** Attribute -> entities -> tags -> entities again, in that order. */
const asText = (value) => decodeEntities(stripTags(decodeEntities(value)));

async function fetchDecoded(url) {
  const res = await fetch(url, {
    headers: {
      'User-Agent': UA,
      Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
      'Accept-Language': 'en-US,en;q=0.9',
    },
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
  });
  if (!res.ok) throw new Error(`${new URL(url).host} returned ${res.status}`);
  return decoder.decode(await res.arrayBuffer());
}

/**
 * Serve the cached copy while it is fresh, otherwise refetch.
 *
 * On a failed refetch the previous value is returned with `stale: true` rather
 * than an error: a wire that keeps showing the last headlines through a blip is
 * more useful than one that empties itself.
 */
async function cached(key, ttlMs, load) {
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < ttlMs) return { ...hit.value, fetchedAt: new Date(hit.at).toISOString() };

  try {
    const value = await load();
    cache.set(key, { at: Date.now(), value });
    return { ...value, fetchedAt: new Date().toISOString() };
  } catch (err) {
    if (hit) {
      return { ...hit.value, stale: true, error: err.message, fetchedAt: new Date(hit.at).toISOString() };
    }
    return { error: err.message, fetchedAt: new Date().toISOString() };
  }
}

/* ---------------- news ---------------- */

/** Absolute, so a link works from this origin. */
const absolute = (href) => {
  const path = String(href || '');
  if (!path) return '';
  return /^https?:\/\//.test(path) ? path : `https://www.forexfactory.com${path.startsWith('/') ? '' : '/'}${path}`;
};

/**
 * Pull every story out of the components' `data-items` payloads.
 *
 * The page carries the same story in more than one block — the hot list repeats
 * what is already in the headline list — so they are collected into a Map keyed
 * by id and the duplicates collapse.
 */
function parseStories(html) {
  const blocks = [...html.matchAll(/<[a-z-]+-component[^>]*?\sdata-items="([^"]*)"/g)];
  const byId = new Map();

  for (const [, raw] of blocks) {
    let items;
    try {
      items = JSON.parse(decodeEntities(raw));
    } catch {
      continue; // A block we cannot read should not cost us the ones we can.
    }
    if (!Array.isArray(items)) continue;

    for (const item of items) {
      // Hot stories wrap the story; the news blocks are the story.
      const story = item && item.story ? item.story : item;
      if (!story || !story.id) continue;
      if (!byId.has(story.id)) byId.set(story.id, story);
    }
  }

  return [...byId.values()]
    .map((s) => ({
      id: s.id,
      title: asText(s.title),
      preview: asText(s.preview),
      source: asText(s.source),
      // "" on an ordinary story; low | medium | high on one the calendar moves.
      impact: String(s.impact || '').toLowerCase(),
      at: Number.isFinite(s.dateline) ? new Date(s.dateline * 1000).toISOString() : null,
      url: absolute(s.url),
      // Where the story was actually published — FF's /hit redirects out to it.
      sourceUrl: absolute(s.hit_url),
      image: s.is_default_picture ? '' : String(s.picture_url || ''),
      comments: Number(s.comments) || 0,
      isVideo: Boolean(s.is_video),
      // FF ties these to a calendar release, which is what makes them tradable.
      calendarLinked: Boolean(s.calendar_linked),
    }))
    .sort((a, b) => (b.at || '').localeCompare(a.at || ''));
}

const stories = () =>
  cached('stories', STORIES_TTL_MS, async () => {
    const list = parseStories(await fetchDecoded(NEWS_URL));
    if (!list.length) throw new Error('no stories found in the news page');
    return { stories: list };
  });

/* ---------------- calendar ---------------- */

const stripCdata = (value) =>
  String(value ?? '').replace(/^\s*<!\[CDATA\[/, '').replace(/\]\]>\s*$/, '').trim();

/** `<forecast />` is common — an absent value, not an empty string to render. */
const tagValue = (block, name) => {
  const m = block.match(new RegExp(`<${name}>([\\s\\S]*?)</${name}>`));
  return m ? decodeEntities(stripCdata(m[1])) : '';
};

/**
 * `08-19-2026` + `2:30pm`, both UTC, to an instant.
 * Returns null for the rows that carry words instead — "All Day", "Tentative".
 */
function toInstant(date, time) {
  const d = String(date).match(/^(\d{2})-(\d{2})-(\d{4})$/);
  const t = String(time).match(/^(\d{1,2}):(\d{2})\s*(am|pm)$/i);
  if (!d || !t) return null;

  const [, month, day, year] = d;
  let hour = Number(t[1]) % 12;
  if (t[3].toLowerCase() === 'pm') hour += 12;

  return new Date(Date.UTC(Number(year), Number(month) - 1, Number(day), hour, Number(t[2]))).toISOString();
}

/**
 * Event links, keyed by identity rather than by position.
 *
 * The two feeds happen to list the same events, but nothing guarantees they are
 * generated in the same order, and pairing them off by index would silently
 * attach the wrong link the day that stops being true.
 */
const eventKey = (title, currency, at) => `${title}|${currency}|${at || ''}`.toLowerCase();

function parseCalendarXml(xml) {
  const urls = new Map();

  for (const block of xml.split('<event>').slice(1)) {
    const title = tagValue(block, 'title');
    const url = tagValue(block, 'url');
    if (!title || !url) continue;

    const at = toInstant(tagValue(block, 'date'), tagValue(block, 'time'));
    urls.set(eventKey(title, tagValue(block, 'country'), at), url);
  }

  return urls;
}

function parseCalendarJson(text, urls) {
  const events = JSON.parse(text);
  if (!Array.isArray(events)) throw new Error('calendar feed was not a list');

  return events
    .filter((e) => e && e.title)
    .map((e) => {
      // `date` states its own offset, so this is unambiguous without a guess.
      const parsed = new Date(e.date);
      const at = Number.isNaN(parsed.getTime()) ? null : parsed.toISOString();
      const title = decodeEntities(e.title);
      // FF labels the row with the currency, not the country — the useful one here.
      const currency = String(e.country || '');

      return {
        title,
        currency,
        impact: String(e.impact || '').toLowerCase(),
        at,
        forecast: decodeEntities(e.forecast || ''),
        previous: decodeEntities(e.previous || ''),
        // Only present once a release has printed; the week ahead has none.
        actual: decodeEntities(e.actual || ''),
        url: urls.get(eventKey(title, currency, at)) || '',
      };
    })
    .sort((a, b) => (a.at || '').localeCompare(b.at || ''));
}

const calendar = () =>
  cached('calendar', CALENDAR_TTL_MS, async () => {
    // The link half is optional: if the XML is unreachable the rows still
    // render, they just do not link out.
    const [json, xml] = await Promise.all([
      fetchDecoded(CALENDAR_JSON_URL),
      fetchDecoded(CALENDAR_XML_URL).catch(() => ''),
    ]);

    const events = parseCalendarJson(json, parseCalendarXml(xml));
    if (!events.length) throw new Error('no events found in the calendar feed');
    return { calendar: events };
  });

/* ---------------- both ---------------- */

/**
 * One request for the whole mode.
 *
 * Fetched together so a calendar outage cannot hide the news or the reverse —
 * each half carries its own `error`, and the page renders whichever half came
 * back.
 */
async function all() {
  const [news, cal] = await Promise.all([stories(), calendar()]);
  return {
    stories: news.stories || [],
    calendar: cal.calendar || [],
    fetchedAt: new Date().toISOString(),
    source: 'forexfactory.com',
    errors: {
      ...(news.error ? { stories: news.error } : {}),
      ...(cal.error ? { calendar: cal.error } : {}),
    },
    stale: Boolean(news.stale || cal.stale),
  };
}

module.exports = { all, stories, calendar, NEWS_URL, CALENDAR_JSON_URL, CALENDAR_XML_URL };
