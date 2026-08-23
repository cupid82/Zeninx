/**
 * The news engine: an economic calendar, scored into currency strength.
 *
 * Built to the contract in the vault note "QWEN SPEC — News Engine for zenin2",
 * which is itself three video extractions reconciled into one method:
 *
 *     regime   JeaFx            which way is this central bank going    weeks
 *     label    Solomon King     is this currency strong or weak now     days
 *     event    Finding Forex    what are the fields, what just printed  minutes
 *
 * THE ARCHITECTURAL RULE, AND IT IS THE WHOLE POINT. Qwen does not do this
 * arithmetic. Scoring a strength box is sign comparison across forty calendar
 * rows, a 4B model will get some of those signs wrong, and it will get them
 * wrong silently and confidently. Worse, the inverted events — where a LOWER
 * number is bullish — are among the most watched releases on the calendar, so
 * the errors land exactly where they cost most. Every label, delta and score in
 * this file is computed deterministically here, and the model is handed a
 * finished brief to read. That is the same division `analyst.js` already draws:
 * the model states intent, the engines decide what is allowed.
 *
 * EVERYTHING HERE IS PURE. `score()` takes a calendar array and a clock and
 * returns an object. No fetching, no files, no Date.now() buried three calls
 * down — the caller passes `now`. That is what makes the fifteen worked
 * examples in the spec runnable as tests without a network, a model or a chart,
 * and `newsbias.test.js` runs them.
 *
 * TWO AXES, NEVER COLLAPSED. `actual vs previous` answers "where is this
 * economy heading" and `actual vs forecast` answers "what did the market not
 * already know". The sources disagree about which one to trade and neither is
 * provably right, so both are computed, both are stored, and the strength box
 * is built from the first with the second reported alongside it. Collapsing
 * them would delete the evidence needed to ever settle the question.
 *
 * THE CONSTANTS ARE OURS. No source gives a number for "weak", "strong",
 * "shocker" or "roughly equal". Every threshold below is therefore ours, named,
 * and documented as ours — the same convention `brain/patterns.py` uses for
 * DISPLACEMENT_ATR. A backtest that is sensitive to one of these has told you
 * the edge was in the constant and not in the method.
 *
 * WHAT THIS DELIBERATELY DOES NOT DO: no entry, stop, target or size; no
 * scoring of free-text headlines; no central bank language reading. Each is a
 * different and harder problem, and doing any of them badly here would poison a
 * signal that works.
 */

/* ==================== the constants, all of them ours ==================== */

/**
 * Solomon King keeps medium and high impact; Finding Forex keeps high only.
 * Both positions are represented here: medium is ingested but cannot label a
 * currency on its own. 3:1 encodes the gap he describes between "a very strong
 * economic news" and a routine PMI but never implements in his own scoring.
 */
const IMPACT_WEIGHT = { high: 3, medium: 1, low: 0, '': 0 };

/**
 * Two agreeing medium prints stand in for one high one — our tie-break on the
 * filter dispute above. Implemented as a bonus rather than a reweighting so
 * that a single medium print still cannot reach LABEL_DEADBAND alone, which is
 * the half of the rule that actually matters.
 */
const MEDIUM_PAIR_BONUS = IMPACT_WEIGHT.high - 2 * IMPACT_WEIGHT.medium;

/**
 * Below this the evidence is too thin to call. Set just under one high-impact
 * print, so a single high event always labels and a single medium one never
 * does. No source gives a threshold at all.
 */
const LABEL_DEADBAND = 2.5;

/**
 * "you don't expect any move from this particular news because it is going to
 * be around one place" — Solomon King, with no epsilon given. 2% of the
 * previous value is a starting guess and nothing more.
 */
const NO_MOVE_EPSILON_PCT = 0.02;

/**
 * "it came out as a shocker... it will move massively weaker" — magnitude
 * never quantified. 2x is a placeholder chosen to be visible in a backtest,
 * not a measured effect.
 */
const SHOCKER_MULTIPLIER = 2.0;

/**
 * A label holds until that currency's next high-impact release, which is
 * unbounded in the source. Capped at five trading days so a currency with a
 * quiet calendar cannot carry a stale label for weeks — a failure mode the
 * video never addresses.
 */
const LABEL_MAX_AGE_H = 120;

/** ~1 year of monthly releases, for the surprise z-score. Ours entirely. */
const SURPRISE_HISTORY_N = 12;

/** |z| above this is called a large surprise in the brief's wording. */
const SURPRISE_Z_LARGE = 1.5;

/**
 * The no-new-entries window around a high-impact release. From the vault's own
 * `00-no-trade-gates.md` and JeaFx's "a 5, 10 or 20 pip stop gets wiped out by
 * the spikes". Neither figure is stated anywhere; both are conservative.
 */
const BLACKOUT_BEFORE_MIN = 15;
const BLACKOUT_AFTER_MIN = 30;

/** How far ahead the brief bothers to look for the next release. */
const UPCOMING_HOURS = 72;

/* ==================== direction conventions ==================== */

/**
 * Events where a LOWER actual is bullish for the currency.
 *
 * Matched case-insensitively as substrings of the event title, longest first,
 * and the list carries both vocabularies on purpose: Forex Factory says
 * "Unemployment Claims" where TradingView says "Initial Jobless Claims", and
 * the same release must invert whichever feed it arrived from.
 *
 * Forex Factory's own per-event "Usual Effect" string is the authority when it
 * is available. This list is the fallback for events not yet fetched — and if
 * the site and this table ever disagree, the site wins.
 */
const INVERTED = [
  'unemployment rate',
  'unemployment claims',
  'initial jobless claims',
  'jobless claims',
  'continuing claims',
  'continuing jobless claims',
  'claimant count change',
  'challenger job cuts',
  'crude oil inventories',
  'eia crude oil stocks change',
  'api crude oil stock change',
  'crude oil stocks change',
  'natural gas storage',
  'natural gas stocks change',
  'jobless claims 4-week average',
];

/**
 * Events whose sign is context-dependent, and which are therefore never
 * auto-scored.
 *
 * A trade deficit shrinking from −70B to −60B is bullish while the number
 * itself stays negative, so the sign of the print is not the signal and the
 * direction of the change is only sometimes one. Scoring these would be
 * inventing a convention nobody stated; they are reported and excluded.
 */
const AMBIGUOUS = [
  'trade balance',
  'current account',
  'inventories',
  'business inventories',
  'wholesale inventories',
  'budget balance',
  'government budget',
  'net long-term tic flows',
  // Refined petroleum stocks move with refinery runs and demand together, and
  // the two point opposite ways. The crude number above has a convention; this
  // one does not.
  'gasoline stocks change',
  'distillate stocks change',
  // A consumer borrowing rate, not a policy rate. Higher is not bullish the
  // way an Official Bank Rate is, and it is not bearish either.
  'mortgage rate',
  'mba mortgage applications',
];

const lower = (value) => String(value || '').toLowerCase();

/**
 * Both lists, longest term first.
 *
 * One list rather than two checked in turn, and that is the fix for a real
 * bug: "Crude Oil Inventories" contains "inventories", so checking the
 * ambiguous list first made an inverted event ambiguous and dropped it out of
 * the scoring entirely. Longest match first means the specific term wins over
 * the general one whichever list it came from — which is what "longest match
 * first" was always supposed to mean.
 */
const TERMS = [
  ...INVERTED.map((term) => ({ term, kind: 'inverted' })),
  ...AMBIGUOUS.map((term) => ({ term, kind: 'ambiguous' })),
].sort((a, b) => b.term.length - a.term.length);

/**
 * How this event's number maps to its currency.
 *
 * `usualEffect` is Forex Factory's own string for the event when the caller has
 * it — "Actual less than Forecast is good for currency" — and it outranks the
 * tables above, because it is the publisher stating the convention rather than
 * us inferring it.
 */
function convention(title, usualEffect = '') {
  const effect = lower(usualEffect);
  if (effect.includes('less than forecast is good')) {
    return { inverted: true, ambiguous: false, why: 'Usual Effect: lower is good' };
  }
  if (effect.includes('greater than forecast is good')) {
    return { inverted: false, ambiguous: false, why: 'Usual Effect: higher is good' };
  }

  const name = lower(title);
  const match = TERMS.find((entry) => name.includes(entry.term));
  if (!match) return { inverted: false, ambiguous: false, why: '' };

  return match.kind === 'inverted'
    ? { inverted: true, ambiguous: false, why: `${match.term} — lower is bullish` }
    : { inverted: false, ambiguous: true, why: `${match.term} is context-dependent` };
}

/* ==================== value parsing ==================== */

/**
 * A feed value as a number: "3.2%" → 3.2, "187K" → 187000, "-0.3%" → -0.3.
 *
 * Returns null and never 0 when the value is absent or unparseable — a missing
 * forecast is not a forecast of zero, and treating it as one would manufacture
 * a surprise out of nothing.
 *
 * The sign is the field this whole engine is most exposed to. An auto-caption
 * in one of the source videos drops a minus sign and inverts an entire worked
 * example, which is regression test #9 in the spec and the reason this function
 * has tests before it has callers.
 */
function parseValue(raw) {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'number') return Number.isFinite(raw) ? raw : null;

  let text = String(raw).trim();
  if (!text) return null;

  // "<0.1" and ">2%" appear on a few rows; the bound is the number.
  text = text.replace(/^[<>~≈]+/, '').trim();
  text = text.replace(/,/g, '').replace(/%/g, '').replace(/\s+/g, '');
  if (!text) return null;

  const suffix = text.slice(-1).toUpperCase();
  const scale = { K: 1e3, M: 1e6, B: 1e9, T: 1e12 }[suffix];
  if (scale) text = text.slice(0, -1);

  const value = Number(text);
  if (!Number.isFinite(value)) return null;

  return scale ? value * scale : value;
}

const sign = (value) => (value > 0 ? 1 : value < 0 ? -1 : 0);

/* ==================== one event ==================== */

const HOUR_MS = 3_600_000;

/**
 * Everything derivable from a single calendar row.
 *
 * `history` is the optional store of past surprises for this event, keyed
 * `title|currency`, used to turn a raw miss into a z-score. Without it the
 * relative surprise is the fallback, which is scale-free enough to be worth
 * printing and not scale-free enough to compare CPI against payrolls.
 */
function readEvent(raw, { history = null } = {}) {
  const actual = parseValue(raw.actual);
  const forecast = parseValue(raw.forecast);
  const previous = parseValue(raw.previous);

  const { inverted, ambiguous, why } = convention(raw.title, raw.usualEffect);
  const impact = lower(raw.impact);
  const weight = IMPACT_WEIGHT[impact] ?? 0;

  const event = {
    ...raw,
    impact,
    actual,
    forecast,
    previous,
    inverted,
    ambiguous,
    conventionNote: why,
    weight,
    // `actual` arrives empty until a release prints. That, not a comparison
    // against the clock, is what makes an event released — a row can be an
    // hour past its time and still be waiting for the number.
    released: actual !== null,
    trend: null,
    surprise: null,
    shocker: false,
    noMove: false,
    surpriseRel: null,
    surpriseZ: null,
  };

  if (!event.released) return event;

  // AXIS 1 — direction. Where is this economy heading?
  if (previous !== null) {
    const delta = actual - previous;
    event.trendDelta = delta;
    event.trend = inverted ? -sign(delta) : sign(delta);
  }

  // AXIS 2 — surprise. What did the market not already know?
  if (forecast !== null) {
    const delta = actual - forecast;
    event.surpriseDelta = delta;
    event.surprise = inverted ? -sign(delta) : sign(delta);
    event.surpriseRel = forecast !== 0 ? delta / Math.abs(forecast) : null;

    const past = history?.[`${lower(raw.title)}|${lower(raw.currency)}`];
    if (Array.isArray(past) && past.length >= 4) {
      const sample = past.slice(-SURPRISE_HISTORY_N);
      const mean = sample.reduce((a, b) => a + b, 0) / sample.length;
      const variance =
        sample.reduce((s, v) => s + (v - mean) ** 2, 0) / (sample.length - 1);
      const sd = Math.sqrt(variance);
      if (sd > 0) event.surpriseZ = (delta - mean) / sd;
    }
  }

  // SHOCKER — reality went the opposite way to the expectation.
  if (forecast !== null && previous !== null) {
    const expected = sign(forecast - previous);
    const happened = sign(actual - previous);
    event.shocker = expected !== 0 && happened !== 0 && expected !== happened;

    // …and the opposite case: nothing moved at all, so nothing is expected to.
    const scale = Math.abs(previous) * NO_MOVE_EPSILON_PCT;
    event.noMove =
      Math.abs(actual - previous) <= scale && Math.abs(forecast - previous) <= scale;
  }

  // An ambiguous event is read and reported, never scored.
  if (ambiguous) event.trend = null;

  return event;
}

/* ==================== the strength box ==================== */

/**
 * One currency's label from its recent releases.
 *
 * The guards run in the order the spec sets out, and the order is the rule:
 * a mixed reading outranks a large score, because two high-impact releases
 * pointing opposite ways is chop whatever they sum to.
 */
function labelCurrency(currency, events, now) {
  const released = events.filter((e) => e.released && e.at);
  if (!released.length) {
    return { currency, label: 'none', score: 0, evidence: [], why: 'no releases in the window' };
  }

  // The persistence window. A label holds until that currency's next
  // high-impact release — which is a statement about when it stops being
  // current, NOT about where the evidence starts. The evidence is everything
  // released inside the cap, so three prints across three days can outvote one
  // another; starting the window at the last high-impact release instead would
  // mean a currency could never have more than one high-impact print's worth
  // of evidence, and the majority rule would be unreachable.
  const windowStart = now - LABEL_MAX_AGE_H * HOUR_MS;

  const inWindow = released.filter((e) => Date.parse(e.at) >= windowStart && Date.parse(e.at) <= now);
  const scoring = inWindow.filter((e) => e.weight > 0 && e.trend !== null && !e.ambiguous);

  if (!scoring.length) {
    return {
      currency,
      label: 'none',
      score: 0,
      evidence: inWindow,
      since: new Date(windowStart).toISOString(),
      why: inWindow.length ? 'nothing scoreable in the window' : 'no releases in the window',
    };
  }

  // Guard 1 — every print landed on top of its own previous value.
  if (scoring.every((e) => e.noMove)) {
    return {
      currency,
      label: 'none',
      score: 0,
      evidence: scoring,
      since: new Date(windowStart).toISOString(),
      why: 'every release printed in line with the previous value',
    };
  }

  // Guard 2 — two high-impact releases printing AT THE SAME INSTANT and
  // disagreeing. This is Solomon King's mixed sentiment, and it outranks the
  // arithmetic below.
  //
  // The spec says "same day" and this says "same instant", deliberately. What
  // the source is describing is the simultaneous-print problem: Non-Farm
  // Payrolls, Average Hourly Earnings and the Unemployment Rate all land on
  // the same tick and frequently contradict each other, and there is no way to
  // trade a number that arrived in three conflicting versions at once. Two
  // releases six hours apart are not that — they are two pieces of evidence,
  // and the majority rule below is what the source uses on those. Reading the
  // guard as "same day" makes the majority rule unreachable, because any day
  // with three prints and one dissenter would be called chop.
  const highs = scoring.filter((e) => e.impact === 'high' && e.trend !== 0);
  for (let a = 0; a < highs.length; a++) {
    for (let b = a + 1; b < highs.length; b++) {
      if (highs[a].trend !== highs[b].trend && highs[a].at === highs[b].at) {
        return {
          currency,
          label: 'mixed',
          score: 0,
          evidence: scoring,
          since: new Date(windowStart).toISOString(),
          why: `${highs[a].title} and ${highs[b].title} disagree, both high impact`,
        };
      }
    }
  }

  let score = 0;
  for (const event of scoring) {
    if (event.noMove) continue;
    score += event.trend * event.weight * (event.shocker ? SHOCKER_MULTIPLIER : 1);
  }

  // Two agreeing mediums stand in for one high — see MEDIUM_PAIR_BONUS.
  const mediums = scoring.filter((e) => e.impact === 'medium' && e.trend !== 0 && !e.noMove);
  for (const direction of [1, -1]) {
    const agreeing = mediums.filter((e) => e.trend === direction).length;
    score += direction * Math.floor(agreeing / 2) * MEDIUM_PAIR_BONUS;
  }

  const label = Math.abs(score) < LABEL_DEADBAND ? 'none' : score > 0 ? 'strong' : 'weak';

  return {
    currency,
    label,
    score: Number(score.toFixed(2)),
    evidence: scoring,
    since: new Date(windowStart).toISOString(),
    why:
      label === 'none'
        ? `score ${score.toFixed(1)} is inside the ±${LABEL_DEADBAND} deadband`
        : `${scoring.length} release(s) since ${new Date(windowStart).toISOString().slice(0, 16)}Z`,
  };
}

/**
 * Which pairs the box says are worth looking at.
 *
 * A pair moves on the DIFFERENCE between two currencies, so two strong legs is
 * not a trade however strong each is — the rule the video is most insistent
 * about and the one most often broken. `mixed` on either leg disqualifies the
 * pair outright.
 */
function tradable(box, base, quote) {
  const a = box[base]?.label || 'none';
  const b = box[quote]?.label || 'none';

  if (a === 'mixed' || b === 'mixed') return { ok: false, why: 'mixed sentiment on one leg' };
  if (a === b) return { ok: false, why: a === 'none' ? 'neither leg is labelled' : `both legs are ${a}` };

  const direction =
    a === 'strong' || b === 'weak' ? 'long' : a === 'weak' || b === 'strong' ? 'short' : null;
  if (!direction) return { ok: false, why: 'no direction between the legs' };

  const quality = a !== 'none' && b !== 'none' ? 'both legs labelled' : 'one leg labelled';
  return { ok: true, direction, quality, why: `${base} ${a} / ${quote} ${b}` };
}

/* ==================== the timed gates ==================== */

/**
 * High-impact releases whose blackout window covers `now`, for these currencies.
 *
 * Events with no clock — "All Day", "Tentative" — carry a null instant and are
 * excluded here rather than defaulted to midnight, which is the failure this
 * check exists to avoid.
 */
function blackouts(events, now, currencies = null) {
  return events.filter((e) => {
    if (e.impact !== 'high' || !e.at) return false;
    if (currencies && !currencies.includes(e.currency)) return false;
    const at = Date.parse(e.at);
    if (!Number.isFinite(at)) return false;
    return now >= at - BLACKOUT_BEFORE_MIN * 60_000 && now <= at + BLACKOUT_AFTER_MIN * 60_000;
  });
}

function upcoming(events, now, currencies = null, hours = UPCOMING_HOURS) {
  return events
    .filter((e) => {
      if (!e.at || e.released) return false;
      if (currencies && !currencies.includes(e.currency)) return false;
      const at = Date.parse(e.at);
      return Number.isFinite(at) && at > now && at <= now + hours * HOUR_MS;
    })
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}

/* ==================== the whole reading ==================== */

/**
 * Score a calendar into the state everything else reads.
 *
 * @param {Array} calendar rows as `econcalendar.js` normalises them
 * @param {{now?: number, history?: object, stale?: boolean}} options
 */
function score(calendar, { now = Date.now(), history = null, stale = false, source = '' } = {}) {
  const events = (calendar || []).map((row) => readEvent(row, { history }));

  const currencies = [...new Set(events.map((e) => e.currency).filter(Boolean))].sort();

  const box = {};
  for (const currency of currencies) {
    box[currency] = labelCurrency(
      currency,
      events.filter((e) => e.currency === currency),
      now,
    );

    // When does this label stop being current? The next high-impact print.
    const next = upcoming(events, now, [currency], LABEL_MAX_AGE_H).find((e) => e.impact === 'high');
    box[currency].until = next ? next.at : null;
    box[currency].untilTitle = next ? next.title : '';
  }

  return {
    at: new Date(now).toISOString(),
    now,
    stale: Boolean(stale),
    source,
    events,
    currencies,
    box,
    released: events.filter((e) => e.released).length,
    blackout: blackouts(events, now),
    upcoming: upcoming(events, now),
  };
}

/* ==================== symbols ==================== */

/**
 * The two currencies a symbol is quoted in.
 *
 * "OANDA:XAUUSD" → XAU / USD. The exchange prefix is dropped, and anything that
 * is not two three-letter halves is refused rather than guessed at — a wrong
 * split would score the wrong economy against the chart, which is worse than
 * having no news dial at all.
 */
function legs(symbol) {
  const ticker = String(symbol || '').split(':').pop().toUpperCase().replace(/[^A-Z]/g, '');
  if (ticker.length !== 6) return null;
  return { base: ticker.slice(0, 3), quote: ticker.slice(3) };
}

/** Currencies with a calendar in the feed — everything else has no news to read. */
const hasCalendar = (state, currency) => Boolean(state.box[currency]);

/* ==================== the dials ==================== */

const LABEL_SCALE = 6; // two high-impact prints agreeing — as convinced as this gets

/**
 * The News category of the dial deck.
 *
 * These are the same shape as the dials `brain/dials.py` produces — a name, a
 * direction, a strength and a note — because by the time the page sees them
 * there is no reason for a news dial and a chart dial to be different objects.
 * What is different is where they come from: a chart dial is a function of the
 * candle array, and none of these are.
 *
 * A dial reads the PAIR, not the currency. A strong quote is a short on the
 * pair, and getting that the wrong way round is the same class of error as
 * inverting an unemployment print — so the inversion happens once, here, and
 * every dial below states which leg it read.
 */
function dials(symbol, state) {
  const pair = legs(symbol);
  const out = [];

  // The direction owns the sign and the strength owns only the magnitude —
  // the same rule `dials.Vote.value` enforces on the Python side, for the same
  // reason: a read that returns the wrong sign on its conviction should not be
  // able to invert its own vote.
  const push = (name, group, description, vote) => {
    const polarity = { buy: 1, sell: -1 }[vote.direction] ?? 0;
    out.push({
      name,
      category: 'News',
      group,
      description,
      direction: vote.direction,
      score: polarity,
      strength: Number((Math.min(1, Math.abs(vote.strength ?? 1)) * polarity).toFixed(4)),
      note: vote.note || '',
    });
  };

  const abstain = (name, group, description, reason) =>
    out.push({
      name,
      category: 'News',
      group,
      description,
      direction: null,
      score: null,
      strength: null,
      note: '',
      reason,
    });

  if (!pair) {
    for (const [name, group, description] of DIAL_SHAPES) {
      abstain(name, group, description, `${symbol} is not a currency pair`);
    }
    return out;
  }

  const { base, quote } = pair;
  const baseBox = state.box[base];
  const quoteBox = state.box[quote];
  const pairCurrencies = [base, quote];

  // -- 1. the base leg ------------------------------------------------------
  if (!hasCalendar(state, base)) {
    abstain(...DIAL_SHAPES[0], `${base} has no economic calendar`);
  } else if (baseBox.label === 'none') {
    abstain(...DIAL_SHAPES[0], `${base}: ${baseBox.why}`);
  } else if (baseBox.label === 'mixed') {
    push(...DIAL_SHAPES[0], { direction: 'neutral', note: `${base} mixed — ${baseBox.why}` });
  } else {
    const strong = baseBox.label === 'strong';
    push(...DIAL_SHAPES[0], {
      direction: strong ? 'buy' : 'sell',
      strength: Math.min(1, Math.abs(baseBox.score) / LABEL_SCALE),
      note: `${base} ${baseBox.label} (score ${baseBox.score >= 0 ? '+' : ''}${baseBox.score}) — the base leg`,
    });
  }

  // -- 2. the quote leg -----------------------------------------------------
  if (!hasCalendar(state, quote)) {
    abstain(...DIAL_SHAPES[1], `${quote} has no economic calendar`);
  } else if (quoteBox.label === 'none') {
    abstain(...DIAL_SHAPES[1], `${quote}: ${quoteBox.why}`);
  } else if (quoteBox.label === 'mixed') {
    push(...DIAL_SHAPES[1], { direction: 'neutral', note: `${quote} mixed — ${quoteBox.why}` });
  } else {
    // Inverted on purpose: a strong quote currency is a SHORT on the pair.
    const strong = quoteBox.label === 'strong';
    push(...DIAL_SHAPES[1], {
      direction: strong ? 'sell' : 'buy',
      strength: Math.min(1, Math.abs(quoteBox.score) / LABEL_SCALE),
      note: `${quote} ${quoteBox.label} (score ${quoteBox.score >= 0 ? '+' : ''}${quoteBox.score}) — the quote leg, so the pair reads the other way`,
    });
  }

  // -- 3. the pairing rule --------------------------------------------------
  if (!hasCalendar(state, base) && !hasCalendar(state, quote)) {
    abstain(...DIAL_SHAPES[2], 'neither leg has a calendar');
  } else {
    const verdict = tradable(state.box, base, quote);
    if (!verdict.ok) {
      push(...DIAL_SHAPES[2], { direction: 'neutral', note: `not a strength-box pair — ${verdict.why}` });
    } else {
      const net = (baseBox?.score || 0) - (quoteBox?.score || 0);
      push(...DIAL_SHAPES[2], {
        direction: verdict.direction === 'long' ? 'buy' : 'sell',
        strength: Math.min(1, Math.abs(net) / (LABEL_SCALE * 1.5)),
        note: `${verdict.why} — ${verdict.quality}`,
      });
    }
  }

  // -- 4. the last surprise -------------------------------------------------
  const surprises = state.events
    .filter(
      (e) =>
        e.released &&
        e.at &&
        pairCurrencies.includes(e.currency) &&
        e.surprise !== null &&
        e.surprise !== 0 &&
        e.weight > 0 &&
        Date.parse(e.at) <= state.now &&
        Date.parse(e.at) >= state.now - LABEL_MAX_AGE_H * HOUR_MS,
    )
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at));

  if (!surprises.length) {
    abstain(...DIAL_SHAPES[3], 'no scoreable surprise in the window');
  } else {
    const latest = surprises[0];
    const forPair = latest.currency === base ? latest.surprise : -latest.surprise;
    const ageH = (state.now - Date.parse(latest.at)) / HOUR_MS;
    // A surprise is a shock, and a shock decays. Half of it is gone after a
    // day; what is left after five is the strength label's business, not this
    // dial's.
    const freshness = Math.max(0.1, 1 - ageH / 48);
    const size = latest.surpriseZ !== null
      ? Math.min(1, Math.abs(latest.surpriseZ) / SURPRISE_Z_LARGE)
      : latest.surpriseRel !== null
        ? Math.min(1, Math.abs(latest.surpriseRel) / 0.5)
        : 0.5;

    push(...DIAL_SHAPES[3], {
      direction: forPair > 0 ? 'buy' : 'sell',
      strength: Math.max(0.1, size * freshness * (latest.shocker ? 1 : 0.8)),
      note:
        `${latest.currency} ${latest.title} ${latest.actualText || latest.actual} vs ` +
        `${latest.forecastText || latest.forecast} forecast` +
        `${latest.shocker ? ', SHOCKER' : ''}${latest.inverted ? ', INVERTED' : ''}` +
        `, ${ageH < 1 ? `${Math.round(ageH * 60)} min` : `${ageH.toFixed(0)} h`} ago`,
    });
  }

  // -- 5. what is expected next --------------------------------------------
  const ahead = upcoming(state.events, state.now, pairCurrencies).filter(
    (e) => e.weight > 0 && e.forecast !== null && e.previous !== null && !e.ambiguous,
  );

  if (!ahead.length) {
    abstain(...DIAL_SHAPES[4], 'nothing scoreable on the calendar ahead');
  } else {
    let pressure = 0;
    for (const event of ahead.slice(0, 8)) {
      const expected = sign(event.forecast - event.previous);
      const direction = event.inverted ? -expected : expected;
      const forPair = event.currency === base ? direction : -direction;
      pressure += forPair * event.weight;
    }

    if (pressure === 0) {
      push(...DIAL_SHAPES[4], { direction: 'neutral', note: `${ahead.length} release(s) ahead, forecasts cancel out` });
    } else {
      push(...DIAL_SHAPES[4], {
        direction: pressure > 0 ? 'buy' : 'sell',
        strength: Math.min(1, Math.abs(pressure) / 6),
        note:
          `forecasts on the next ${Math.min(ahead.length, 8)} release(s) lean ` +
          `${pressure > 0 ? 'toward' : 'against'} ${base} — this is what is expected, not what printed`,
      });
    }
  }

  // -- 6. the gate ----------------------------------------------------------
  const active = blackouts(state.events, state.now, pairCurrencies);
  if (!active.length) {
    abstain(...DIAL_SHAPES[5], 'no high-impact release inside the blackout window');
  } else {
    const event = active[0];
    push(...DIAL_SHAPES[5], {
      direction: 'neutral',
      note:
        `BLACKOUT — ${event.currency} ${event.title} at ${String(event.at).slice(11, 16)}Z. ` +
        `No new entries from ${BLACKOUT_BEFORE_MIN} min before to ${BLACKOUT_AFTER_MIN} min after`,
    });
  }

  return out;
}

/**
 * The six news dials, as (name, group, description).
 *
 * Declared once and in one order so that a dial keeps its identity whether it
 * voted, abstained or was never applicable — the page stores a switch per name
 * and a deck that renamed its dials between readings would lose them.
 */
const DIAL_SHAPES = [
  ['base-strength', 'Strength', 'The strength box label for the base currency.'],
  ['quote-strength', 'Strength', 'The strength box label for the quote currency, read as the pair.'],
  ['pair-bias', 'Strength', 'The strength box pairing rule: strong against weak, never same-side.'],
  ['surprise-pulse', 'Releases', 'The most recent release that missed its forecast, decayed by age.'],
  ['calendar-pressure', 'Calendar', 'What the forecasts ahead imply, before any of them print.'],
  ['event-risk', 'Risk', 'Whether a high-impact release is inside its no-entry window.'],
];

/* ==================== the brief ==================== */

const pad = (text, width) => String(text).padEnd(width);

function describeEvent(event) {
  const bits = [
    `${event.currency} ${event.title}`,
    `${event.actualText || event.actual}`,
    event.forecast !== null ? `vs ${event.forecastText || event.forecast} fcst` : 'fcst n/a',
    event.previous !== null ? `${event.previousText || event.previous} prev` : '',
  ].filter(Boolean);

  const tags = [
    event.impact,
    event.shocker ? 'SHOCKER' : '',
    event.inverted ? 'INVERTED: lower is bullish' : '',
    event.ambiguous ? 'AMBIGUOUS: not scored' : '',
    event.surpriseZ !== null ? `z=${event.surpriseZ >= 0 ? '+' : ''}${event.surpriseZ.toFixed(1)}` : '',
  ].filter(Boolean);

  return `${bits.join(' ')} [${tags.join(', ')}]`;
}

/**
 * The NEWS BRIEF block, in the style `analyst.js` already uses.
 *
 * Every number in it is computed. The model's job is to read it, and the
 * wording rules exist so that it can be audited line by line: no label without
 * the evidence that produced it, INVERTED marked inline every time, SHOCKER
 * said out loud because it maps to a real multiplier, and a missing forecast
 * printed as "fcst n/a" rather than silently treated as zero.
 */
function brief(state, symbol = '') {
  if (!state.events.length) {
    return 'NEWS BRIEF — unavailable. The economic calendar could not be read; do not describe the news as quiet, because it has not been looked at.';
  }

  const lines = [`NEWS BRIEF — ${state.at}${state.stale ? '  (STALE: the calendar could not be refreshed)' : ''}`];
  const pair = legs(symbol);

  lines.push('');
  lines.push('STRENGTH BOX          (a label holds until that currency\'s next high-impact release)');

  const labelled = state.currencies.filter((c) => state.box[c].label !== 'none');
  if (!labelled.length) {
    lines.push('  nothing labelled — no currency has cleared the evidence threshold this cycle');
  }
  for (const currency of labelled) {
    const entry = state.box[currency];
    const head = `  ${pad(entry.label.toUpperCase(), 8)}${pad(currency, 5)}score ${entry.score >= 0 ? '+' : ''}${entry.score}`;
    lines.push(head);
    for (const event of entry.evidence.slice(-4)) {
      lines.push(`      ← ${describeEvent(event)}`);
    }
    if (entry.until) lines.push(`      holds until ${entry.until} (${entry.untilTitle})`);
  }

  const quiet = state.currencies.filter((c) => state.box[c].label === 'none');
  if (quiet.length) lines.push(`  NONE     ${quiet.join(', ')}`);

  if (pair) {
    lines.push('');
    lines.push(`THIS PAIR             ${pair.base}/${pair.quote}`);
    const verdict = tradable(state.box, pair.base, pair.quote);
    lines.push(
      verdict.ok
        ? `  ${verdict.direction.toUpperCase()}  ${verdict.why} — ${verdict.quality}`
        : `  NOT A STRENGTH-BOX PAIR — ${verdict.why}`,
    );
  }

  const ahead = upcoming(state.events, state.now, pair ? [pair.base, pair.quote] : null)
    .filter((e) => e.impact === 'high')
    .slice(0, 4);

  lines.push('');
  lines.push('NEXT HIGH-IMPACT');
  if (!ahead.length) {
    lines.push('  nothing high-impact scheduled in the next 72 hours');
  }
  for (const event of ahead) {
    const inH = (Date.parse(event.at) - state.now) / HOUR_MS;
    lines.push(
      `  in ${inH < 1 ? `${Math.round(inH * 60)} min` : `${inH.toFixed(0)} h`}  ` +
        `${event.currency} ${event.title}  ` +
        `fcst ${event.forecastText || (event.forecast === null ? 'n/a' : event.forecast)}  ` +
        `prev ${event.previousText || (event.previous === null ? 'n/a' : event.previous)}` +
        `${event.inverted ? '  [INVERTED: lower is bullish]' : ''}`,
    );
  }

  const active = blackouts(state.events, state.now, pair ? [pair.base, pair.quote] : null);
  lines.push('');
  lines.push('BLACKOUT');
  lines.push(
    active.length
      ? `  ACTIVE — ${active
          .map((e) => `${e.currency} ${e.title} at ${e.at}`)
          .join('; ')}. No new entries in that window, whatever the chart shows.`
      : '  none active',
  );

  return lines.join('\n');
}

/**
 * The paragraph of standing instructions that goes with the brief.
 *
 * Kept next to the renderer rather than in the page, because it is a statement
 * about what these numbers mean, and it has to change when they do.
 */
const INSTRUCTIONS =
  'NEWS BRIEF: currency strength derived from the economic calendar, computed server-side. ' +
  'The labels, scores and surprise figures are already calculated — read them, do not recompute ' +
  'them. A label holds until that currency\'s next high-impact release.\n' +
  '- STRONG/WEAK is a directional bias for that currency, not a trade.\n' +
  '- MIXED means two high-impact releases disagreed. Expect chop.\n' +
  '- NONE means no recent evidence, or the release landed in line with expectations.\n' +
  '- SHOCKER means the number went against what the market expected.\n' +
  '- INVERTED means a LOWER number is bullish for that currency.\n' +
  '- BLACKOUT ACTIVE means no new entries in that window, whatever the chart shows.\n' +
  'Never state a data value that is not in the brief.';

module.exports = {
  // the engine
  parseValue,
  convention,
  readEvent,
  labelCurrency,
  tradable,
  blackouts,
  upcoming,
  score,
  legs,

  // what the app reads
  dials,
  brief,
  INSTRUCTIONS,
  DIAL_SHAPES,

  // the constants, exported so a sensitivity sweep can move one
  IMPACT_WEIGHT,
  MEDIUM_PAIR_BONUS,
  LABEL_DEADBAND,
  NO_MOVE_EPSILON_PCT,
  SHOCKER_MULTIPLIER,
  LABEL_MAX_AGE_H,
  SURPRISE_HISTORY_N,
  SURPRISE_Z_LARGE,
  BLACKOUT_BEFORE_MIN,
  BLACKOUT_AFTER_MIN,
  INVERTED,
  AMBIGUOUS,
};
