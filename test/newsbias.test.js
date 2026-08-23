/**
 * The news engine's regression set.
 *
 *     node --test newsbias.test.js
 *
 * Fifteen of these come free from the source videos: Solomon King walks real
 * prints and states the outcome he expects, which is a verification set that
 * costs nothing to encode and that pins the engine to the method rather than to
 * whatever it happened to do the day it was written. They are numbered here as
 * they are numbered in the vault's spec note §7.
 *
 * Case 9 is the one that matters most. It is the release where an auto-caption
 * in the source drops a minus sign and teaches the model backwards; if this
 * suite ever returns CAD = strong there, a sign has inverted somewhere and
 * everything downstream of it is confidently wrong.
 *
 * Everything here runs without a network, a model or a chart, which is the
 * whole reason the scoring lives in a pure module.
 */

const test = require('node:test');
const assert = require('node:assert');

const nb = require('../server/newsbias.js');

const NOW = Date.parse('2026-08-19T12:00:00Z');
const hoursAgo = (h) => new Date(NOW - h * 3_600_000).toISOString();
const minutesAhead = (m) => new Date(NOW + m * 60_000).toISOString();

/** One calendar row, with the fields a real feed always carries. */
const row = (over = {}) => ({
  title: 'CPI m/m',
  currency: 'USD',
  impact: 'high',
  at: hoursAgo(2),
  actual: '',
  forecast: '',
  previous: '',
  ...over,
});

const labelOf = (rows, currency, now = NOW) => nb.score(rows, { now }).box[currency].label;

/* ---------------- 13, 14: value parsing ---------------- */

test('13 — a thousands suffix is scaled, not stripped', () => {
  assert.strictEqual(nb.parseValue('187K'), 187000);
  assert.strictEqual(nb.parseValue('1.2M'), 1200000);
  assert.strictEqual(nb.parseValue('3.4B'), 3400000000);
});

test('14 — the sign survives parsing', () => {
  assert.strictEqual(nb.parseValue('-0.3%'), -0.3);
  assert.strictEqual(nb.parseValue('0.3%'), 0.3);
  assert.strictEqual(nb.parseValue('-1,250'), -1250);
});

test('a missing value is null and never zero', () => {
  // A forecast of zero and no forecast at all are different states, and the
  // difference is an entire surprise axis.
  assert.strictEqual(nb.parseValue(''), null);
  assert.strictEqual(nb.parseValue(null), null);
  assert.strictEqual(nb.parseValue('n/a'), null);
  assert.strictEqual(nb.parseValue(0), 0);
});

/* ---------------- 1, 3, 4: the CHF walkthrough ---------------- */

test('1 — a high-impact print below both forecast and previous labels the currency weak', () => {
  const rows = [row({ currency: 'CHF', previous: '0.3%', forecast: '0.2%', actual: '0.1%' })];

  assert.strictEqual(labelOf(rows, 'CHF'), 'weak');
});

test('3 — a print that goes the opposite way to the forecast is a shocker', () => {
  const event = nb.readEvent(row({ currency: 'CHF', previous: '0.3%', forecast: '0.5%', actual: '-0.3%' }));

  assert.strictEqual(event.shocker, true);
  assert.strictEqual(event.trend, -1);
  assert.strictEqual(labelOf([row({ currency: 'CHF', previous: '0.3%', forecast: '0.5%', actual: '-0.3%' })], 'CHF'), 'weak');
});

test('4 — a print that misses but keeps the expected direction is not a shocker', () => {
  const event = nb.readEvent(row({ currency: 'CHF', previous: '0.3%', forecast: '0.2%', actual: '0.1%' }));

  assert.strictEqual(event.shocker, false, '"in the same line" — the fall was already expected');
  assert.strictEqual(event.trend, -1);
});

test('the shocker multiplier is applied, and it is visible in the score', () => {
  const plain = nb.score([row({ currency: 'CHF', previous: '0.3', forecast: '0.2', actual: '0.1' })], { now: NOW });
  const shock = nb.score([row({ currency: 'CHF', previous: '0.3', forecast: '0.5', actual: '-0.3' })], { now: NOW });

  assert.strictEqual(plain.box.CHF.score, -3);
  assert.strictEqual(shock.box.CHF.score, -6);
});

/* ---------------- 2: medium impact cannot label alone ---------------- */

test('2 — one medium-impact print is evidence but cannot label a currency', () => {
  const rows = [row({ currency: 'USD', impact: 'medium', title: 'ISM Manufacturing PMI', previous: '52', actual: '50' })];
  const state = nb.score(rows, { now: NOW });

  assert.strictEqual(state.box.USD.score, -1, 'it still counts');
  assert.strictEqual(state.box.USD.label, 'none', 'and it still cannot call it');
});

test('two agreeing medium prints stand in for one high one', () => {
  const rows = [
    row({ currency: 'USD', impact: 'medium', title: 'ISM Manufacturing PMI', previous: '52', actual: '50' }),
    row({ currency: 'USD', impact: 'medium', title: 'Retail Sales m/m', previous: '0.4', actual: '0.1' }),
  ];

  assert.strictEqual(labelOf(rows, 'USD'), 'weak');
});

/* ---------------- 5: the no-move guard ---------------- */

test('5 — previous, forecast and actual all in one place is no reading', () => {
  const rows = [row({ currency: 'AUD', title: 'Cash Rate', previous: '4.35%', forecast: '4.35%', actual: '4.35%' })];
  const state = nb.score(rows, { now: NOW });

  assert.strictEqual(state.events[0].noMove, true);
  assert.strictEqual(state.box.AUD.label, 'none');
});

/* ---------------- 6, 7: several prints at once ---------------- */

test('6 — two high-impact releases the same day pointing opposite ways is mixed', () => {
  const rows = [
    // Unemployment Rate is inverted, so a rise is bearish…
    row({ currency: 'USD', title: 'Unemployment Rate', previous: '4.1%', actual: '4.3%', at: hoursAgo(3) }),
    // …while Employment Change rising is bullish. They disagree.
    row({ currency: 'USD', title: 'Employment Change', previous: '120K', actual: '180K', at: hoursAgo(3) }),
  ];

  assert.strictEqual(labelOf(rows, 'USD'), 'mixed');
});

test('mixed outranks the arithmetic, however big the score', () => {
  const rows = [
    row({ currency: 'USD', title: 'Non-Farm Employment Change', previous: '100K', forecast: '90K', actual: '300K', at: hoursAgo(3) }),
    row({ currency: 'USD', title: 'Unemployment Rate', previous: '4.0%', forecast: '4.0%', actual: '4.6%', at: hoursAgo(3) }),
  ];
  const state = nb.score(rows, { now: NOW });

  assert.strictEqual(state.box.USD.label, 'mixed');
  assert.strictEqual(state.box.USD.score, 0, 'a mixed reading reports no score to lean on');
});

test('7 — two agreeing against one disagreeing takes the majority', () => {
  const rows = [
    row({ currency: 'USD', title: 'CPI m/m', previous: '0.2', actual: '0.4', at: hoursAgo(5) }),
    row({ currency: 'USD', title: 'Core PCE Price Index m/m', previous: '0.1', actual: '0.3', at: hoursAgo(4) }),
    row({ currency: 'USD', title: 'Retail Sales m/m', previous: '0.5', actual: '0.2', at: hoursAgo(3) }),
  ];

  // Different days on purpose: same-day disagreement is the mixed guard, and
  // this case is about the sum rather than about chop.
  assert.strictEqual(labelOf(rows, 'USD'), 'strong');
});

/* ---------------- 9, 10: the inverted set ---------------- */

test('9 — REGRESSION: a CPI print below a negative forecast is weak, not strong', () => {
  // Canada CPI m/m, August 2022: actual -0.3%, forecast -0.1%, previous +0.1%.
  // The auto-caption of the source video drops the minus sign on the actual and
  // teaches this backwards. If this ever returns "strong", a sign has inverted.
  const rows = [row({ currency: 'CAD', title: 'CPI m/m', previous: '0.1%', forecast: '-0.1%', actual: '-0.3%' })];
  const state = nb.score(rows, { now: NOW });

  assert.strictEqual(state.events[0].trend, -1);
  assert.strictEqual(state.events[0].surprise, -1);
  assert.strictEqual(state.box.CAD.label, 'weak');
});

test('10 — unemployment claims above forecast is weak, because the event is inverted', () => {
  const event = nb.readEvent(
    row({ currency: 'USD', title: 'Unemployment Claims', previous: '220K', forecast: '225K', actual: '260K' }),
  );

  assert.strictEqual(event.inverted, true);
  assert.strictEqual(event.surprise, -1, 'more people filing is bearish for the dollar');
  assert.strictEqual(event.trend, -1);
});

test('the inverted set covers both feeds\' names for the same release', () => {
  assert.strictEqual(nb.convention('Initial Jobless Claims').inverted, true);
  assert.strictEqual(nb.convention('Unemployment Claims').inverted, true);
  assert.strictEqual(nb.convention('Unemployment Rate').inverted, true);
  assert.strictEqual(nb.convention('Claimant Count Change').inverted, true);
  assert.strictEqual(nb.convention('Crude Oil Inventories').inverted, true);
  assert.strictEqual(nb.convention('CPI m/m').inverted, false);
});

test('an event name that contains a shorter term is read as the longer one', () => {
  // "Crude Oil Inventories" contains "inventories", which is on the ambiguous
  // list. Checking the two lists in turn instead of matching longest-first made
  // an inverted event ambiguous and dropped it out of the scoring entirely.
  assert.strictEqual(nb.convention('Crude Oil Inventories').inverted, true);
  assert.strictEqual(nb.convention('EIA Crude Oil Stocks Change').inverted, true);
  assert.strictEqual(nb.convention('Business Inventories').ambiguous, true);
});

test('the live feed\'s own event names land where they should', () => {
  // Names taken from the calendar as it actually arrives, not from the notes.
  // The table is a fallback for events whose published convention we do not
  // have, so it is worth knowing it covers what turns up.
  const kind = (title) => {
    const c = nb.convention(title);
    return c.inverted ? 'inverted' : c.ambiguous ? 'ambiguous' : 'plain';
  };

  assert.strictEqual(kind('Initial Jobless Claims'), 'inverted');
  assert.strictEqual(kind('Unemployment Rate'), 'inverted');
  assert.strictEqual(kind('Net Long-term TIC Flows'), 'ambiguous');
  assert.strictEqual(kind('EIA Gasoline Stocks Change'), 'ambiguous');
  assert.strictEqual(kind('MBA 30-Year Mortgage Rate'), 'ambiguous');
  assert.strictEqual(kind('Core PCE Price Index MoM'), 'plain');
  assert.strictEqual(kind('Non-Farm Payrolls'), 'plain');
  assert.strictEqual(kind('ISM Services PMI'), 'plain');
});

test("the site's own Usual Effect outranks our table", () => {
  // If the publisher and the fallback list disagree, the publisher wins.
  const said = nb.convention('CPI m/m', 'Actual less than Forecast is good for currency');

  assert.strictEqual(said.inverted, true);
});

test('an ambiguous event is read and reported but never scored', () => {
  const rows = [row({ currency: 'USD', title: 'Trade Balance', previous: '-70B', actual: '-60B' })];
  const state = nb.score(rows, { now: NOW });

  assert.strictEqual(state.events[0].ambiguous, true);
  assert.strictEqual(state.events[0].trend, null);
  assert.strictEqual(state.box.USD.label, 'none');
});

/* ---------------- 11, 12: the field realities ---------------- */

test('11 — a missing forecast kills the surprise axis and leaves the trend axis alone', () => {
  const event = nb.readEvent(row({ currency: 'GBP', previous: '0.2%', forecast: '', actual: '0.5%' }));

  assert.strictEqual(event.surprise, null);
  assert.strictEqual(event.shocker, false);
  assert.strictEqual(event.trend, 1);
});

test('12 — an event with no clock is excluded from every timed rule', () => {
  const rows = [row({ currency: 'USD', title: 'Bank Holiday', impact: 'high', at: null, actual: '' })];
  const state = nb.score(rows, { now: NOW });

  assert.deepStrictEqual(state.blackout, []);
  assert.deepStrictEqual(state.upcoming, []);
});

test('an event is released when the number is there, not when the clock has passed', () => {
  const waiting = nb.readEvent(row({ at: hoursAgo(4), actual: '', forecast: '0.2' }));
  const printed = nb.readEvent(row({ at: minutesAhead(30), actual: '0.3', previous: '0.2' }));

  assert.strictEqual(waiting.released, false, 'an hour late is still not published');
  assert.strictEqual(printed.released, true);
});

/* ---------------- 15: the blackout ---------------- */

test('15 — a high-impact release ten minutes out puts the blackout on', () => {
  const rows = [row({ currency: 'USD', title: 'FOMC Statement', at: minutesAhead(10), actual: '' })];
  const state = nb.score(rows, { now: NOW });

  assert.strictEqual(state.blackout.length, 1);
});

test('the blackout opens before the release and closes after it', () => {
  const at = (m) => nb.score([row({ at: minutesAhead(m), actual: '' })], { now: NOW }).blackout.length;

  assert.strictEqual(at(20), 0, '20 minutes out is outside the 15-minute approach');
  assert.strictEqual(at(10), 1);
  assert.strictEqual(at(-20), 1, '20 minutes after the print is still inside it');
  assert.strictEqual(at(-45), 0);
});

test('a medium-impact release does not black anything out', () => {
  const rows = [row({ impact: 'medium', at: minutesAhead(5), actual: '' })];

  assert.strictEqual(nb.score(rows, { now: NOW }).blackout.length, 0);
});

/* ---------------- 8: pairing ---------------- */

test('8 — two legs with the same label is not a pair', () => {
  const box = { CHF: { label: 'weak' }, JPY: { label: 'weak' } };

  assert.strictEqual(nb.tradable(box, 'CHF', 'JPY').ok, false);
});

test('strong against weak is the tradable case, and it has a direction', () => {
  const box = { USD: { label: 'strong' }, CHF: { label: 'weak' } };

  assert.deepStrictEqual(nb.tradable(box, 'USD', 'CHF').direction, 'long');
  assert.deepStrictEqual(nb.tradable(box, 'CHF', 'USD').direction, 'short');
});

test('a labelled leg against an unlabelled one is tradable, at lower quality', () => {
  const box = { USD: { label: 'strong' }, JPY: { label: 'none' } };
  const verdict = nb.tradable(box, 'USD', 'JPY');

  assert.strictEqual(verdict.ok, true);
  assert.strictEqual(verdict.quality, 'one leg labelled');
});

test('mixed on either leg disqualifies the pair', () => {
  const box = { EUR: { label: 'mixed' }, USD: { label: 'strong' } };

  assert.strictEqual(nb.tradable(box, 'EUR', 'USD').ok, false);
});

/* ---------------- the persistence window ---------------- */

test('a label expires once it is older than the cap', () => {
  const stale = [row({ currency: 'CHF', previous: '0.3', actual: '0.1', at: hoursAgo(nb.LABEL_MAX_AGE_H + 5) })];
  const fresh = [row({ currency: 'CHF', previous: '0.3', actual: '0.1', at: hoursAgo(4) })];

  assert.strictEqual(labelOf(stale, 'CHF'), 'none');
  assert.strictEqual(labelOf(fresh, 'CHF'), 'weak');
});

test('the evidence spans the whole window, not just since the last high-impact print', () => {
  // Two weak prints earlier in the week against one strong one this morning.
  // The window is the cap, so all three are weighed — starting it at the
  // newest high-impact release would mean a currency never carries more than
  // one high-impact print's worth of evidence and the majority rule could
  // never fire.
  const rows = [
    row({ currency: 'USD', title: 'Retail Sales m/m', previous: '0.4', actual: '0.1', at: hoursAgo(50) }),
    row({ currency: 'USD', title: 'CPI m/m', previous: '0.4', actual: '0.1', at: hoursAgo(40) }),
    row({ currency: 'USD', title: 'Core CPI m/m', previous: '0.1', actual: '0.5', at: hoursAgo(3) }),
  ];

  assert.strictEqual(labelOf(rows, 'USD'), 'weak');
});

test('the next high-impact release is what the label holds until', () => {
  const rows = [
    row({ currency: 'USD', title: 'CPI m/m', previous: '0.2', actual: '0.5', at: hoursAgo(3) }),
    row({ currency: 'USD', title: 'FOMC Statement', at: minutesAhead(600), actual: '' }),
  ];
  const box = nb.score(rows, { now: NOW }).box.USD;

  assert.strictEqual(box.label, 'strong');
  assert.strictEqual(box.untilTitle, 'FOMC Statement');
});

/* ---------------- the dials ---------------- */

const strongUsdWeakChf = [
  row({ currency: 'USD', title: 'CPI m/m', previous: '0.2', forecast: '0.2', actual: '0.5', at: hoursAgo(3) }),
  row({ currency: 'CHF', title: 'CPI m/m', previous: '0.3', forecast: '0.2', actual: '0.1', at: hoursAgo(4) }),
];

test('a symbol that is not a currency pair still produces every dial', () => {
  // The page stores a switch per dial name. A deck that dropped its dials on a
  // crypto chart would lose the reader's switches with them.
  const state = nb.score(strongUsdWeakChf, { now: NOW });
  const names = nb.dials('CRYPTO:BTCUSD', state).map((d) => d.name);

  assert.deepStrictEqual(names, nb.DIAL_SHAPES.map(([name]) => name));
});

test('every dial is present whether it read anything or not', () => {
  const state = nb.score([], { now: NOW });
  const names = nb.dials('FX:EURUSD', state).map((d) => d.name);

  assert.deepStrictEqual(names, nb.DIAL_SHAPES.map(([name]) => name));
});

test('a strong quote currency reads as a SELL on the pair', () => {
  const state = nb.score(strongUsdWeakChf, { now: NOW });
  const byName = Object.fromEntries(nb.dials('FX:CHFUSD', state).map((d) => [d.name, d]));

  assert.strictEqual(byName['quote-strength'].direction, 'sell', 'USD strong is CHFUSD down');
  assert.strictEqual(byName['base-strength'].direction, 'sell', 'CHF weak is CHFUSD down');
});

test('the same box read from the other side flips every leg', () => {
  const state = nb.score(strongUsdWeakChf, { now: NOW });
  const byName = Object.fromEntries(nb.dials('FX:USDCHF', state).map((d) => [d.name, d]));

  assert.strictEqual(byName['base-strength'].direction, 'buy');
  assert.strictEqual(byName['quote-strength'].direction, 'buy');
  assert.strictEqual(byName['pair-bias'].direction, 'buy');
});

test('a dial strength never exceeds a full deflection', () => {
  const rows = Array.from({ length: 12 }, (_, n) =>
    row({ currency: 'USD', title: `CPI m/m ${n}`, previous: '0.1', forecast: '0.1', actual: '0.9', at: hoursAgo(3) }),
  );
  const state = nb.score(rows, { now: NOW });

  for (const dial of nb.dials('FX:EURUSD', state)) {
    if (dial.strength === null) continue;
    assert.ok(Math.abs(dial.strength) <= 1, `${dial.name} deflected to ${dial.strength}`);
  }
});

test('the strength carries the magnitude and the direction carries the sign', () => {
  const state = nb.score(strongUsdWeakChf, { now: NOW });

  for (const dial of nb.dials('FX:USDCHF', state)) {
    if (dial.direction === 'buy') assert.ok(dial.strength > 0, `${dial.name} is a buy with ${dial.strength}`);
    if (dial.direction === 'sell') assert.ok(dial.strength < 0, `${dial.name} is a sell with ${dial.strength}`);
    if (dial.direction === 'neutral') assert.strictEqual(dial.strength, 0);
  }
});

test('the blackout dial votes neutral rather than picking a side', () => {
  // It is a gate, not an opinion: it says do not enter, not which way.
  const rows = [row({ currency: 'USD', title: 'FOMC Statement', at: minutesAhead(5), actual: '' })];
  const state = nb.score(rows, { now: NOW });
  const gate = nb.dials('FX:EURUSD', state).find((d) => d.name === 'event-risk');

  assert.strictEqual(gate.direction, 'neutral');
  assert.match(gate.note, /BLACKOUT/);
});

/* ---------------- the brief ---------------- */

test('the brief marks inverted events inline', () => {
  const rows = [
    row({ currency: 'USD', title: 'Unemployment Claims', previous: '220K', forecast: '225K', actual: '260K', at: hoursAgo(2) }),
  ];
  const text = nb.brief(nb.score(rows, { now: NOW }), 'FX:EURUSD');

  assert.match(text, /INVERTED/);
});

test('the brief says a missing forecast is missing rather than printing a zero', () => {
  const rows = [row({ currency: 'USD', previous: '0.2', forecast: '', actual: '0.6', at: hoursAgo(2) })];
  const text = nb.brief(nb.score(rows, { now: NOW }), 'FX:EURUSD');

  assert.match(text, /fcst n\/a/);
});

test('a stale calendar says so at the top', () => {
  const state = nb.score([row({ actual: '0.3', previous: '0.2' })], { now: NOW, stale: true });

  assert.match(nb.brief(state).split('\n')[0], /STALE/);
});

test('an unread calendar is never described as quiet', () => {
  // The failure this exists to prevent: an outage reading as "no news today".
  const text = nb.brief(nb.score([], { now: NOW }), 'FX:EURUSD');

  assert.match(text, /unavailable/);
  assert.doesNotMatch(text, /STRENGTH BOX/);
});

/* ---------------- symbols ---------------- */

test('a symbol splits into its two legs, or into nothing', () => {
  assert.deepStrictEqual(nb.legs('OANDA:XAUUSD'), { base: 'XAU', quote: 'USD' });
  assert.deepStrictEqual(nb.legs('FX:EURUSD'), { base: 'EUR', quote: 'USD' });
  assert.deepStrictEqual(nb.legs('FX_IDC:USDINR'), { base: 'USD', quote: 'INR' });
  assert.strictEqual(nb.legs('CRYPTO:SHIBUSD'), null, 'four-letter bases are not split by guessing');
  assert.strictEqual(nb.legs(''), null);
});

/* ---------------- the surprise z-score ---------------- */

test('a surprise is measured against that event\'s own history when there is one', () => {
  const history = { 'cpi m/m|usd': [0.0, 0.1, -0.1, 0.0, 0.1, -0.1] };
  const event = nb.readEvent(row({ previous: '0.2', forecast: '0.2', actual: '0.5' }), { history });

  assert.ok(event.surpriseZ > 2, `a 0.3 miss on a ±0.1 event is large, got z=${event.surpriseZ}`);
});

test('with no history the relative surprise stands in, and z stays null', () => {
  const event = nb.readEvent(row({ previous: '0.2', forecast: '0.2', actual: '0.5' }));

  assert.strictEqual(event.surpriseZ, null);
  assert.ok(Math.abs(event.surpriseRel - 1.5) < 1e-9);
});
