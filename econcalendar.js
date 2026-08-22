/**
 * The economic calendar, with the numbers that actually printed.
 *
 * WHY THIS FILE EXISTS AT ALL. `forexfactory.js` already fetches a calendar and
 * it is a good one — the impact colours, the event pages, the link out. It has
 * one gap that happens to be fatal for scoring: the free weekly feed
 * (`ff_calendar_thisweek.json` / `.xml`) carries `forecast` and `previous` and
 * never carries `actual`. Checked at the source rather than assumed: every row
 * of a week already finished came back with the field absent. The site's own
 * calendar page does publish actuals, and it answers a scripted request with
 * 403 — it is behind a bot wall and is not to be worked around.
 *
 * A strength box cannot be built out of forecasts. "Actual against previous"
 * and "actual against forecast" are the two axes the whole method rests on, and
 * both start with a number that feed does not have. So this module reads
 * TradingView's economic calendar instead, which publishes actual, forecast,
 * previous and an importance rank in one JSON document, and which is the same
 * vendor whose charts this app already renders.
 *
 * WHAT IT IS NOT. It is not a replacement for `forexfactory.js`. News mode
 * still shows the Forex Factory wire and its calendar; this feeds the scoring
 * in `newsbias.js` and nothing else. Keeping them separate means a change to
 * how the news *reads* cannot quietly change what the dials *score*.
 *
 * TIMES. Every row leaves here as an ISO instant. TradingView's `date` is
 * already UTC with a `Z`, so there is no zone to guess at — the same discipline
 * `forexfactory.js` documents at length: store UTC, render local.
 *
 * IMPACT. TradingView ranks importance -1 / 0 / 1. Those are mapped to the
 * low / medium / high vocabulary the rest of the project already speaks, so a
 * scoring rule written against Forex Factory's colours means the same thing
 * here.
 */

const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

const ENDPOINT = 'https://economic-calendar.tradingview.com/events';

/** The majors, plus China — the export market AUD and NZD trade off. */
const COUNTRIES = ['US', 'EU', 'JP', 'GB', 'CH', 'CA', 'AU', 'NZ', 'CN'];

/**
 * How far back released events are read.
 *
 * A currency's label holds until its next high-impact release, capped at five
 * trading days by `newsbias.LABEL_MAX_AGE_H`. Reading a little further back
 * than the cap costs nothing and means the window is decided by the scoring
 * rules rather than by how much data happened to be fetched.
 */
const LOOKBACK_DAYS = 8;

/** Far enough ahead to see the next high-impact release for every currency. */
const LOOKAHEAD_DAYS = 8;

const FETCH_TIMEOUT_MS = 15_000;

/**
 * Ten minutes, matching `forexfactory.js`'s calendar TTL.
 *
 * A calendar changes when something prints, which is a handful of times a day;
 * polling it harder buys nothing and the dials are read on a button press.
 */
const CACHE_TTL_MS = 600_000;

let cache = null;

const IMPACT = { '-1': 'low', 0: 'medium', 1: 'high' };

/**
 * A number as it should be printed in the brief.
 *
 * The feed hands back real numbers, not the `"3.2%"` / `"187K"` strings Forex
 * Factory ships, so nothing here has to parse a suffix — but the unit and the
 * scale still have to be carried through, because "1.239" and "1.239M" are the
 * same reading and only one of them is legible.
 */
function display(value, unit, scale) {
  if (value === null || value === undefined) return '';
  const scaled = `${value}${scale || ''}`;
  return unit === '%' ? `${scaled}%` : `${scaled}${unit && unit !== '%' ? ` ${unit}` : ''}`;
}

function normalise(row) {
  const at = row.date ? new Date(row.date) : null;

  return {
    title: String(row.title || '').trim(),
    // The row's currency, not its country — a Chinese release is scored
    // against CNY and read for what it does to AUD, which is a different step.
    currency: String(row.currency || '').trim().toUpperCase(),
    country: String(row.country || '').trim(),
    impact: IMPACT[String(row.importance)] || '',
    at: at && !Number.isNaN(at.getTime()) ? at.toISOString() : null,
    period: String(row.period || ''),

    // Numbers for the arithmetic…
    actual: row.actual ?? null,
    forecast: row.forecast ?? null,
    previous: row.previous ?? null,

    // …and strings for the brief, so a reader sees "1.35M" and not 1.35.
    actualText: display(row.actual, row.unit, row.scale),
    forecastText: display(row.forecast, row.unit, row.scale),
    previousText: display(row.previous, row.unit, row.scale),

    unit: row.unit || '',
    source: row.source || '',
    id: String(row.id || ''),
  };
}

async function load() {
  const from = new Date(Date.now() - LOOKBACK_DAYS * 86_400_000).toISOString();
  const to = new Date(Date.now() + LOOKAHEAD_DAYS * 86_400_000).toISOString();
  const url = `${ENDPOINT}?from=${from}&to=${to}&countries=${COUNTRIES.join(',')}`;

  const res = await fetch(url, {
    headers: {
      'User-Agent': UA,
      Accept: 'application/json',
      // The endpoint is the one the public calendar page calls; it answers a
      // request that looks like it came from that page.
      Origin: 'https://www.tradingview.com',
      Referer: 'https://www.tradingview.com/',
    },
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
  });

  if (!res.ok) throw new Error(`economic-calendar.tradingview.com returned ${res.status}`);

  const body = await res.json();
  if (body.status && body.status !== 'ok') throw new Error(`calendar said "${body.status}"`);

  const events = (body.result || [])
    .map(normalise)
    .filter((e) => e.title && e.currency)
    .sort((a, b) => String(a.at).localeCompare(String(b.at)));

  if (!events.length) throw new Error('the calendar returned no events');

  return { events, source: 'TradingView economic calendar' };
}

/**
 * The calendar, cached.
 *
 * On a failed refetch the previous copy comes back marked `stale`, for the
 * reason `forexfactory.js` gives: a brief built on a ten-minute-old calendar
 * that says so is worth more than no brief at all. What must never happen is
 * stale data presented as live, which is why the flag rides all the way
 * through to the top of the printed brief.
 */
async function calendar() {
  if (cache && Date.now() - cache.at < CACHE_TTL_MS) {
    return { ...cache.value, stale: false, fetchedAt: new Date(cache.at).toISOString() };
  }

  try {
    const value = await load();
    cache = { at: Date.now(), value };
    return { ...value, stale: false, fetchedAt: new Date().toISOString() };
  } catch (err) {
    if (cache) {
      return {
        ...cache.value,
        stale: true,
        error: err.message,
        fetchedAt: new Date(cache.at).toISOString(),
      };
    }
    return { events: [], stale: false, error: err.message, fetchedAt: new Date().toISOString() };
  }
}

module.exports = { calendar, COUNTRIES, ENDPOINT, LOOKBACK_DAYS, LOOKAHEAD_DAYS };
