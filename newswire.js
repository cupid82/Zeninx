/**
 * The headline wire — several forex/macro RSS feeds merged into one stream.
 *
 * This exists because Forex Factory's news half is not reliably fetchable from
 * a server. Its RSS was retired (rss.php 404s), the flex.php endpoint that
 * replaced it ignores every parameter and returns five fixed items, and the
 * /news page itself sits behind a Cloudflare managed challenge that answers a
 * scripted client with 403 (`cf-mitigated: challenge`). forexfactory.js still
 * tries it and still parses it when it answers, but a mode that goes blank the
 * moment someone else's bot wall twitches is not a mode you can trade off.
 *
 * So the wire is fed from sources that publish real, open RSS — and which are
 * largely the same wires Forex Factory itself aggregates, so the headlines
 * overlap heavily with what its front page shows:
 *
 *   ForexLive   news + central banks
 *   FXStreet    news + analysis
 *
 * Every feed here dates its items in RFC-822 with an explicit zone, which is
 * why these four and not others: Investing.com's feed stamps a bare
 * `2026-08-18 19:16:10` with no offset, and a wire sorted by time cannot be
 * built on a timestamp whose zone you have to infer.
 *
 * One slow or broken feed must not empty the stream, so each is fetched
 * independently and failures are reported per feed rather than thrown.
 */

const FEEDS = [
  { id: 'forexlive', name: 'ForexLive', url: 'https://www.forexlive.com/feed/news' },
  { id: 'forexlive-cb', name: 'ForexLive', section: 'Central banks', url: 'https://www.forexlive.com/feed/centralbank' },
  { id: 'fxstreet', name: 'FXStreet', url: 'https://www.fxstreet.com/rss/news' },
  { id: 'fxstreet-analysis', name: 'FXStreet', section: 'Analysis', url: 'https://www.fxstreet.com/rss/analysis' },
];

const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

/**
 * Generous, because the floor is not the server's think time. A TCP connect to
 * these hosts from a home line has been measured at eight seconds when the link
 * is having a bad minute, so a timeout tight enough to feel snappy would mostly
 * be measuring the last mile and reporting it as the feed being down.
 */
const FETCH_TIMEOUT_MS = 15_000;
const TTL_MS = 60_000;

/**
 * These feeds throttle. FXStreet in particular answers in two seconds most of
 * the time and then, with no pattern worth modelling, takes longer than any
 * reasonable timeout — and it does it to a fresh connection, so it is their
 * rate limiting rather than a stale socket. One retry converts most of that
 * into a slow success instead of a gap in the wire.
 */
const RETRIES = 1;
const RETRY_PAUSE_MS = 600;

/**
 * Last good copy of each feed, held separately.
 *
 * Caching the merged stream as one object looked simpler and was wrong: a poll
 * where three feeds answer and one times out would cache the partial result and
 * throw away the fuller copy it just replaced, so a single slow feed silently
 * deleted its own headlines from the page. Per feed, a timeout costs that feed
 * its freshness and nothing else.
 */
const feedCache = new Map(); // id -> { at, items }

let merged = null; // { at, value } — request coalescing, not resilience

/* ---------------- text ---------------- */

const NAMED = {
  amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ',
  hellip: '…', mdash: '—', ndash: '–', rsquo: '’',
  lsquo: '‘', ldquo: '“', rdquo: '”', middot: '·', bull: '•',
};

const decodeEntities = (text) =>
  String(text ?? '').replace(/&(?:#[xX]([0-9a-fA-F]+)|#(\d+)|([a-zA-Z]+));/g, (whole, hex, dec, name) => {
    if (hex) return String.fromCodePoint(parseInt(hex, 16));
    if (dec) return String.fromCodePoint(parseInt(dec, 10));
    return NAMED[name.toLowerCase()] ?? whole;
  });

const stripCdata = (value) =>
  String(value ?? '').replace(/^\s*<!\[CDATA\[/, '').replace(/\]\]>\s*$/, '').trim();

/** Descriptions are full HTML bodies in some feeds; the wire only wants a sentence. */
const asText = (value) =>
  decodeEntities(
    stripCdata(value)
      .replace(/<[^>]*>/g, ' ')
      .replace(/\s+/g, ' '),
  ).trim();

const tagValue = (block, name) => {
  const m = block.match(new RegExp(`<${name}(?:\\s[^>]*)?>([\\s\\S]*?)</${name}>`));
  return m ? m[1] : '';
};

/** `url="…"` off the first tag of its kind — enclosures and media:* both use it. */
const attrUrl = (block, name) => {
  const m = block.match(new RegExp(`<${name}[^>]*\\surl="([^"]+)"`));
  return m ? decodeEntities(m[1]) : '';
};

/**
 * Decode by the feed's own declaration rather than assuming UTF-8.
 * These four are UTF-8 today, but an XML prolog naming windows-1252 is common
 * enough in RSS that honouring it costs one line and prevents mojibake.
 */
function decodeBody(buffer, contentType = '') {
  const head = new TextDecoder('latin1').decode(buffer.slice(0, 200));
  const declared =
    (head.match(/encoding="([^"]+)"/i) || [])[1] || (contentType.match(/charset=([\w-]+)/i) || [])[1] || 'utf-8';

  try {
    return new TextDecoder(declared).decode(buffer);
  } catch {
    return new TextDecoder('utf-8').decode(buffer);
  }
}

/* ---------------- fetch + parse ---------------- */

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function fetchFeed(feed, attempt = 0) {
  try {
    const res = await fetch(feed.url, {
      headers: {
        'User-Agent': UA,
        Accept: 'application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
      },
      signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`${new URL(feed.url).host} returned ${res.status}`);

    const buffer = await res.arrayBuffer();
    return decodeBody(buffer, res.headers.get('content-type') || '');
  } catch (err) {
    if (attempt >= RETRIES) throw err;
    await pause(RETRY_PAUSE_MS);
    return fetchFeed(feed, attempt + 1);
  }
}

/** RSS 2.0 `<item>` and Atom `<entry>` both reduce to the same shape. */
function parseItems(xml, feed) {
  const blocks = [
    ...xml.split(/<item(?:\s[^>]*)?>/).slice(1).map((b) => b.split('</item>')[0]),
    ...xml.split(/<entry(?:\s[^>]*)?>/).slice(1).map((b) => b.split('</entry>')[0]),
  ];

  return blocks
    .map((block) => {
      const link =
        asText(tagValue(block, 'link')) ||
        (block.match(/<link[^>]*\shref="([^"]+)"/) || [])[1] ||
        asText(tagValue(block, 'guid'));

      const when = asText(tagValue(block, 'pubDate')) || asText(tagValue(block, 'updated')) || asText(tagValue(block, 'published'));
      const parsed = new Date(when);

      return {
        title: asText(tagValue(block, 'title')),
        // Trimmed here rather than in CSS so the payload stays small on a poll.
        preview: asText(tagValue(block, 'description') || tagValue(block, 'summary')).slice(0, 400),
        at: Number.isNaN(parsed.getTime()) ? null : parsed.toISOString(),
        url: decodeEntities(link).trim(),
        image: attrUrl(block, 'enclosure') || attrUrl(block, 'media:content') || attrUrl(block, 'media:thumbnail'),
        source: feed.name,
        section: feed.section || '',
        feed: feed.id,
      };
    })
    .filter((item) => item.title && item.url);
}

/**
 * Two feeds from the same publisher overlap — a central-bank story is also a
 * news story — so the same URL arriving twice keeps the first copy.
 */
const dedupe = (items) => {
  const byUrl = new Map();
  for (const item of items) {
    const key = item.url.replace(/[#?].*$/, '').replace(/\/+$/, '').toLowerCase();
    if (!byUrl.has(key)) byUrl.set(key, item);
  }
  return [...byUrl.values()];
};

/** Fetch one feed, falling back to its own last good copy rather than to nothing. */
async function loadFeed(feed) {
  try {
    const items = parseItems(await fetchFeed(feed), feed);
    if (!items.length) throw new Error('feed parsed to no items');

    feedCache.set(feed.id, { at: Date.now(), items });
    return { feed, items };
  } catch (err) {
    const held = feedCache.get(feed.id);
    if (held) return { feed, items: held.items, heldSince: held.at, error: err.message };
    return { feed, items: [], error: err.message };
  }
}

async function load() {
  const results = await Promise.all(FEEDS.map(loadFeed));
  const items = dedupe(results.flatMap((r) => r.items)).sort((a, b) => (b.at || '').localeCompare(a.at || ''));

  return {
    items,
    feeds: results.map((r) => ({
      id: r.feed.id,
      name: r.feed.name + (r.feed.section ? ` · ${r.feed.section}` : ''),
      url: r.feed.url,
      count: r.items.length,
      // Present only when this feed failed but its headlines are still showing,
      // so the page can distinguish "gone" from "not refreshed".
      ...(r.heldSince ? { heldSince: new Date(r.heldSince).toISOString() } : {}),
      ...(r.error ? { error: r.error } : {}),
    })),
  };
}

/**
 * The merged stream, refetched at most once a TTL.
 *
 * This cache is only about not doing four upstream fetches per poll per open
 * tab — surviving a failure is feedCache's job, one level down.
 */
async function wire() {
  if (merged && Date.now() - merged.at < TTL_MS) {
    return { ...merged.value, fetchedAt: new Date(merged.at).toISOString() };
  }

  let value;
  try {
    value = await load();
  } catch (err) {
    // load() guards each feed individually, so reaching here means something
    // outside those guards broke and there is nothing per-feed to report.
    value = { items: [], feeds: [], error: err.message };
  }

  // Any feed still holding an older copy makes the whole stream stale, which is
  // what the page's "updated" chip reads to decide whether to look worried.
  const stale = value.feeds.some((f) => f.heldSince);

  if (!value.items.length) {
    return {
      ...value,
      error: value.error || 'every feed came back empty',
      fetchedAt: new Date().toISOString(),
    };
  }

  merged = { at: Date.now(), value: { ...value, stale } };
  return { ...merged.value, fetchedAt: new Date().toISOString() };
}

module.exports = { wire, FEEDS };
