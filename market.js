/**
 * Candles and technical indicators — the chart, as numbers.
 *
 * The TradingView widget is a cross-origin iframe: the page cannot read a single
 * price, candle or drawing out of it. So Auto mode does not try. It re-fetches
 * the same series server-side and computes the indicators itself, which gives
 * the model something far more useful than a screenshot anyway — the actual
 * values, at the same interval the user is looking at.
 *
 *   crypto            Binance klines
 *   forex / metals    Yahoo Finance chart endpoint
 *   stocks / indices  Yahoo Finance chart endpoint
 *
 * Anything Yahoo does not serve natively (4h) is aggregated up from 1h here.
 */

const prices = require('./prices');

const CANDLES = 400; // 200 for the EMA to be meaningful, and 200 more for it to have a history
// Raised from 200 when the dials arrived: a dial that needs 200 bars of warm-up
// abstains forever on a 200-bar series, which looked exactly like a strategy
// with no opinion rather than one that was never given enough chart to read.
const FETCH_TIMEOUT_MS = 10_000;
const CACHE_TTL_MS = 20_000;
const UA = 'Mozilla/5.0 (charts-qwen)';

/** `${ticker}:${interval}` -> { at, candles } */
const cache = new Map();

/** TradingView interval code -> what each provider calls it. */
const INTERVALS = {
  '1': { label: '1m', binance: '1m', yahoo: '1m', range: '5d', minutes: 1 },
  '5': { label: '5m', binance: '5m', yahoo: '5m', range: '5d', minutes: 5 },
  '15': { label: '15m', binance: '15m', yahoo: '15m', range: '1mo', minutes: 15 },
  '30': { label: '30m', binance: '30m', yahoo: '30m', range: '1mo', minutes: 30 },
  '60': { label: '1h', binance: '1h', yahoo: '60m', range: '3mo', minutes: 60 },
  // Yahoo has no 4h bar — fetch 1h and fold every 4 together.
  '240': { label: '4h', binance: '4h', yahoo: '60m', range: '1y', minutes: 240, foldFrom: 4 },
  D: { label: '1D', binance: '1d', yahoo: '1d', range: '2y', minutes: 1440 },
  W: { label: '1W', binance: '1w', yahoo: '1wk', range: '10y', minutes: 10080 },
};

function intervalSpec(interval) {
  return INTERVALS[String(interval).toUpperCase()] || INTERVALS[String(interval)] || INTERVALS['15'];
}

/**
 * Label back to code ("1h" -> "60"). Positions record the label they were
 * opened on, and re-marking them later needs the code again.
 */
function codeForLabel(label) {
  const found = Object.entries(INTERVALS).find(([, spec]) => spec.label === label);
  return found ? found[0] : String(label);
}

async function getJson(url) {
  const res = await fetch(url, {
    headers: { 'User-Agent': UA, Accept: 'application/json' },
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
  });
  if (!res.ok) throw new Error(`${new URL(url).host} returned ${res.status}`);
  return res.json();
}

/* ---------------- candle sources ---------------- */

async function candlesFromBinance(route, spec) {
  const url =
    `https://api.binance.com/api/v3/klines?symbol=${route.ticker}` +
    `&interval=${spec.binance}&limit=${CANDLES}`;

  return (await getJson(url)).map((k) => ({
    time: k[0],
    open: Number(k[1]),
    high: Number(k[2]),
    low: Number(k[3]),
    close: Number(k[4]),
    volume: Number(k[5]),
  }));
}

async function candlesFromYahoo(ticker, spec) {
  const url =
    `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}` +
    `?interval=${spec.yahoo}&range=${spec.range}`;

  const result = (await getJson(url))?.chart?.result?.[0];
  const stamps = result?.timestamp;
  const q = result?.indicators?.quote?.[0];
  if (!stamps?.length || !q) throw new Error(`yahoo: no series for ${ticker}`);

  const out = [];
  for (let i = 0; i < stamps.length; i++) {
    // Yahoo pads the series with nulls where the market was closed.
    if (q.close[i] == null || q.open[i] == null) continue;
    out.push({
      time: stamps[i] * 1000,
      open: Number(q.open[i]),
      high: Number(q.high[i]),
      low: Number(q.low[i]),
      close: Number(q.close[i]),
      volume: Number(q.volume?.[i] ?? 0),
    });
  }
  if (!out.length) throw new Error(`yahoo: empty series for ${ticker}`);
  return out;
}

/** Fold n consecutive candles into one — used to build 4h bars out of 1h. */
function fold(candles, n) {
  const out = [];
  for (let i = candles.length % n; i < candles.length; i += n) {
    const group = candles.slice(i, i + n);
    if (group.length < n) break;
    out.push({
      time: group[0].time,
      open: group[0].open,
      high: Math.max(...group.map((c) => c.high)),
      low: Math.min(...group.map((c) => c.low)),
      close: group[group.length - 1].close,
      volume: group.reduce((s, c) => s + c.volume, 0),
    });
  }
  return out;
}

/**
 * Which Yahoo ticker stands in for a symbol that has no native candle feed.
 *
 * Metals are the awkward case: Yahoo serves no spot XAUUSD series (`XAUUSD=X`
 * 404s), so candles come from the COMEX futures contract instead. Futures carry
 * a basis over spot — usually a few dollars on gold — so the structure and
 * levels are right but the absolute prices sit slightly above the spot quote.
 * `proxy` below is what makes that mismatch visible to the model rather than
 * something it silently averages over.
 */
const METAL_FUTURES = {
  XAU: { ticker: 'GC=F', name: 'COMEX gold futures' },
  XAG: { ticker: 'SI=F', name: 'COMEX silver futures' },
};

function yahooTicker(route) {
  if (route.kind === 'metal') return METAL_FUTURES[route.ticker]?.ticker || `${route.ticker}USD=X`;
  return route.ticker; // forex arrives as EURUSD=X already
}

/**
 * OHLCV for a symbol at a TradingView interval, oldest first.
 * @returns {Promise<{candles: Array, source: string, interval: string, symbol: string}>}
 */
async function getCandles(symbol, interval) {
  const route = prices.route(symbol);
  const spec = intervalSpec(interval);
  const key = `${route.kind}:${route.ticker}:${spec.label}`;

  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) return hit.value;

  let candles;
  let source;
  if (route.kind === 'crypto') {
    try {
      candles = await candlesFromBinance(route, spec);
      source = 'Binance';
    } catch {
      candles = await candlesFromYahoo(`${route.base}-USD`, spec);
      source = 'Yahoo Finance';
    }
  } else {
    candles = await candlesFromYahoo(yahooTicker(route), spec);
    source = 'Yahoo Finance';
  }

  if (spec.foldFrom && source === 'Yahoo Finance') candles = fold(candles, spec.foldFrom);
  candles = candles.slice(-CANDLES);

  const value = {
    candles,
    source,
    interval: spec.label,
    symbol: route.display,
    name: route.name,
    // Set only when the candles are not the instrument itself.
    proxy: route.kind === 'metal' ? METAL_FUTURES[route.ticker]?.name : undefined,
  };
  cache.set(key, { at: Date.now(), value });
  return value;
}

/* ---------------- indicator math ---------------- */

const last = (a) => a[a.length - 1];

function sma(values, period) {
  if (values.length < period) return undefined;
  let sum = 0;
  for (let i = values.length - period; i < values.length; i++) sum += values[i];
  return sum / period;
}

/** Full EMA series, seeded with the SMA of the first `period` values. */
function emaSeries(values, period) {
  if (values.length < period) return [];
  const k = 2 / (period + 1);
  const out = [values.slice(0, period).reduce((a, b) => a + b, 0) / period];
  for (let i = period; i < values.length; i++) out.push(values[i] * k + last(out) * (1 - k));
  return out;
}

function ema(values, period) {
  return last(emaSeries(values, period));
}

/** Wilder's RSI. */
function rsi(closes, period = 14) {
  if (closes.length < period + 1) return undefined;

  let gain = 0;
  let loss = 0;
  for (let i = 1; i <= period; i++) {
    const d = closes[i] - closes[i - 1];
    if (d >= 0) gain += d;
    else loss -= d;
  }
  gain /= period;
  loss /= period;

  for (let i = period + 1; i < closes.length; i++) {
    const d = closes[i] - closes[i - 1];
    gain = (gain * (period - 1) + Math.max(d, 0)) / period;
    loss = (loss * (period - 1) + Math.max(-d, 0)) / period;
  }

  if (loss === 0) return 100;
  return 100 - 100 / (1 + gain / loss);
}

function macd(closes, fast = 12, slow = 26, signalPeriod = 9) {
  const fastSeries = emaSeries(closes, fast);
  const slowSeries = emaSeries(closes, slow);
  if (!fastSeries.length || !slowSeries.length) return undefined;

  // The two series start at different offsets; align them on the right.
  const n = Math.min(fastSeries.length, slowSeries.length);
  const line = [];
  for (let i = 0; i < n; i++) {
    line.push(fastSeries[fastSeries.length - n + i] - slowSeries[slowSeries.length - n + i]);
  }

  const signalSeries = emaSeries(line, signalPeriod);
  if (!signalSeries.length) return undefined;

  const macdLine = last(line);
  const signal = last(signalSeries);
  return { macd: macdLine, signal, histogram: macdLine - signal };
}

function bollinger(closes, period = 20, mult = 2) {
  if (closes.length < period) return undefined;
  const slice = closes.slice(-period);
  const mid = slice.reduce((a, b) => a + b, 0) / period;
  const variance = slice.reduce((s, v) => s + (v - mid) ** 2, 0) / period;
  const sd = Math.sqrt(variance);
  return { upper: mid + mult * sd, middle: mid, lower: mid - mult * sd, width: (2 * mult * sd) / mid };
}

/** Wilder's ATR — the volatility number stop distances are usually sized off. */
function atr(candles, period = 14) {
  if (candles.length < period + 1) return undefined;

  const tr = [];
  for (let i = 1; i < candles.length; i++) {
    const c = candles[i];
    const prev = candles[i - 1].close;
    tr.push(Math.max(c.high - c.low, Math.abs(c.high - prev), Math.abs(c.low - prev)));
  }

  let value = tr.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < tr.length; i++) value = (value * (period - 1) + tr[i]) / period;
  return value;
}

function stochastic(candles, period = 14, smooth = 3) {
  if (candles.length < period + smooth) return undefined;

  const ks = [];
  for (let i = candles.length - smooth; i < candles.length; i++) {
    const window = candles.slice(i - period + 1, i + 1);
    const high = Math.max(...window.map((c) => c.high));
    const low = Math.min(...window.map((c) => c.low));
    ks.push(high === low ? 50 : ((candles[i].close - low) / (high - low)) * 100);
  }

  return { k: last(ks), d: ks.reduce((a, b) => a + b, 0) / ks.length };
}

/* ---- the rest of the indicator families (notes 12–16) ---- */

/** Wilder's ADX with +DI/−DI. Trend *strength*, direction-agnostic. */
function adx(candles, period = 14) {
  if (candles.length < period * 2 + 1) return undefined;

  const plus = [];
  const minus = [];
  const tr = [];

  for (let i = 1; i < candles.length; i++) {
    const c = candles[i];
    const p = candles[i - 1];
    const up = c.high - p.high;
    const down = p.low - c.low;

    plus.push(up > down && up > 0 ? up : 0);
    minus.push(down > up && down > 0 ? down : 0);
    tr.push(Math.max(c.high - c.low, Math.abs(c.high - p.close), Math.abs(c.low - p.close)));
  }

  // Wilder smoothing on all three series.
  const smooth = (series) => {
    let value = series.slice(0, period).reduce((a, b) => a + b, 0);
    const out = [value];
    for (let i = period; i < series.length; i++) {
      value = value - value / period + series[i];
      out.push(value);
    }
    return out;
  };

  const trS = smooth(tr);
  const plusS = smooth(plus);
  const minusS = smooth(minus);

  const dx = [];
  for (let i = 0; i < trS.length; i++) {
    if (!trS[i]) continue;
    const pdi = (plusS[i] / trS[i]) * 100;
    const mdi = (minusS[i] / trS[i]) * 100;
    const sum = pdi + mdi;
    dx.push(sum ? (Math.abs(pdi - mdi) / sum) * 100 : 0);
  }
  if (dx.length < period) return undefined;

  let value = dx.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < dx.length; i++) value = (value * (period - 1) + dx[i]) / period;

  const i = trS.length - 1;
  return {
    adx: value,
    plusDi: trS[i] ? (plusS[i] / trS[i]) * 100 : 0,
    minusDi: trS[i] ? (minusS[i] / trS[i]) * 100 : 0,
  };
}

function cci(candles, period = 20) {
  if (candles.length < period) return undefined;
  const tp = candles.slice(-period).map((c) => (c.high + c.low + c.close) / 3);
  const mean = tp.reduce((a, b) => a + b, 0) / period;
  const deviation = tp.reduce((s, v) => s + Math.abs(v - mean), 0) / period;
  return deviation ? (last(tp) - mean) / (0.015 * deviation) : 0;
}

function williamsR(candles, period = 14) {
  if (candles.length < period) return undefined;
  const window = candles.slice(-period);
  const high = Math.max(...window.map((c) => c.high));
  const low = Math.min(...window.map((c) => c.low));
  return high === low ? -50 : ((high - last(candles).close) / (high - low)) * -100;
}

function roc(closes, period = 12) {
  if (closes.length < period + 1) return undefined;
  const then = closes[closes.length - 1 - period];
  return then ? ((last(closes) - then) / then) * 100 : undefined;
}

/** StochRSI — the stochastic of RSI, not of price. Note 13. */
function stochRsi(closes, period = 14) {
  if (closes.length < period * 2 + 1) return undefined;

  const series = [];
  for (let i = period + 1; i <= closes.length; i++) {
    const value = rsi(closes.slice(0, i), period);
    if (Number.isFinite(value)) series.push(value);
  }
  if (series.length < period) return undefined;

  const window = series.slice(-period);
  const high = Math.max(...window);
  const low = Math.min(...window);
  return high === low ? 50 : ((last(series) - low) / (high - low)) * 100;
}

/** Keltner: EMA centre, ATR bands. Compare with Bollinger for the squeeze. */
function keltner(candles, closes, period = 20, mult = 2) {
  const middle = ema(closes, period);
  const range = atr(candles, period);
  if (!Number.isFinite(middle) || !Number.isFinite(range)) return undefined;
  return { upper: middle + mult * range, middle, lower: middle - mult * range };
}

function donchian(candles, period = 20) {
  if (candles.length < period) return undefined;
  const window = candles.slice(-period);
  const upper = Math.max(...window.map((c) => c.high));
  const lower = Math.min(...window.map((c) => c.low));
  return { upper, lower, middle: (upper + lower) / 2 };
}

function obv(candles) {
  if (candles.length < 2) return undefined;
  let value = 0;
  for (let i = 1; i < candles.length; i++) {
    if (candles[i].close > candles[i - 1].close) value += candles[i].volume;
    else if (candles[i].close < candles[i - 1].close) value -= candles[i].volume;
  }
  return value;
}

/** Money Flow Index — RSI weighted by volume. Note 15. */
function mfi(candles, period = 14) {
  if (candles.length < period + 1) return undefined;

  let positive = 0;
  let negative = 0;
  const window = candles.slice(-(period + 1));

  for (let i = 1; i < window.length; i++) {
    const tp = (window[i].high + window[i].low + window[i].close) / 3;
    const prev = (window[i - 1].high + window[i - 1].low + window[i - 1].close) / 3;
    const flow = tp * window[i].volume;
    if (tp > prev) positive += flow;
    else if (tp < prev) negative += flow;
  }

  if (!negative) return positive ? 100 : 50;
  return 100 - 100 / (1 + positive / negative);
}

/** VWAP anchored to the start of the current UTC day. Note 16 §3. */
function vwap(candles) {
  const day = new Date(last(candles).time).toISOString().slice(0, 10);
  const session = candles.filter((c) => new Date(c.time).toISOString().slice(0, 10) === day);
  if (session.length < 2) return undefined;

  let pv = 0;
  let volume = 0;
  for (const c of session) {
    const tp = (c.high + c.low + c.close) / 3;
    pv += tp * (c.volume || 1);
    volume += c.volume || 1;
  }
  return volume ? { value: pv / volume, bars: session.length, anchor: `${day} 00:00 UTC` } : undefined;
}

/** Classic floor pivots from the last complete UTC day. Note 16 §2. */
function floorPivots(candles) {
  const byDay = new Map();
  for (const c of candles) {
    const day = new Date(c.time).toISOString().slice(0, 10);
    const bucket = byDay.get(day) || { high: -Infinity, low: Infinity, close: null };
    bucket.high = Math.max(bucket.high, c.high);
    bucket.low = Math.min(bucket.low, c.low);
    bucket.close = c.close;
    byDay.set(day, bucket);
  }

  const days = [...byDay.keys()].sort();
  if (days.length < 2) return undefined;

  const prev = byDay.get(days[days.length - 2]);
  const p = (prev.high + prev.low + prev.close) / 3;
  const range = prev.high - prev.low;

  return {
    day: days[days.length - 2],
    pivot: p,
    r1: 2 * p - prev.low,
    s1: 2 * p - prev.high,
    r2: p + range,
    s2: p - range,
    prevHigh: prev.high,
    prevLow: prev.low,
    prevClose: prev.close,
  };
}

/**
 * Least-squares regression channel — note 16b §3.3 calls this the objective
 * version of a trendline, because a bar range determines it uniquely with no
 * anchor to argue about. R² says whether a straight line describes the move at
 * all, which a hand-drawn trendline never tells you.
 */
function regression(closes, period = 60, k = 2) {
  if (closes.length < period) return undefined;

  const y = closes.slice(-period);
  const n = y.length;
  const sumX = (n * (n - 1)) / 2;
  const sumXX = ((n - 1) * n * (2 * n - 1)) / 6;
  const sumY = y.reduce((a, b) => a + b, 0);
  const sumXY = y.reduce((s, v, i) => s + i * v, 0);

  const denominator = n * sumXX - sumX * sumX;
  if (!denominator) return undefined;

  const slope = (n * sumXY - sumX * sumY) / denominator;
  const intercept = (sumY - slope * sumX) / n;

  const meanY = sumY / n;
  let ssRes = 0;
  let ssTot = 0;
  for (let i = 0; i < n; i++) {
    const fitted = intercept + slope * i;
    ssRes += (y[i] - fitted) ** 2;
    ssTot += (y[i] - meanY) ** 2;
  }

  const sigma = Math.sqrt(ssRes / n);
  const end = intercept + slope * (n - 1);

  return {
    period,
    slopePerBar: slope,
    value: end,
    upper: end + k * sigma,
    lower: end - k * sigma,
    r2: ssTot ? 1 - ssRes / ssTot : 0,
  };
}

/** Supertrend — ATR bands that flip. Note 12. */
function supertrend(candles, period = 10, mult = 3) {
  const range = atr(candles, period);
  if (!Number.isFinite(range)) return undefined;

  const c = last(candles);
  const mid = (c.high + c.low) / 2;
  const upper = mid + mult * range;
  const lower = mid - mult * range;

  return {
    upper,
    lower,
    // Direction from which band price is currently outside.
    direction: c.close > lower ? 'up' : 'down',
    stop: c.close > lower ? lower : upper,
  };
}

/** Ichimoku, the five lines. Note 12. */
function ichimoku(candles) {
  if (candles.length < 52) return undefined;

  const mid = (n) => {
    const window = candles.slice(-n);
    return (Math.max(...window.map((c) => c.high)) + Math.min(...window.map((c) => c.low))) / 2;
  };

  const tenkan = mid(9);
  const kijun = mid(26);
  return {
    tenkan,
    kijun,
    senkouA: (tenkan + kijun) / 2,
    senkouB: mid(52),
    chikou: last(candles).close,
  };
}

/**
 * Swing pivots: a high with `span` lower highs either side, and the mirror for
 * lows. These are the horizontal levels a person would draw on the chart.
 */
function pivots(candles, span = 3) {
  const highs = [];
  const lows = [];

  for (let i = span; i < candles.length - span; i++) {
    const window = candles.slice(i - span, i + span + 1);
    if (candles[i].high === Math.max(...window.map((c) => c.high))) {
      highs.push({ price: candles[i].high, time: candles[i].time });
    }
    if (candles[i].low === Math.min(...window.map((c) => c.low))) {
      lows.push({ price: candles[i].low, time: candles[i].time });
    }
  }

  return { highs, lows };
}

/**
 * Collapse pivots into levels, keeping the ones nearest to price and merging
 * anything within `tolerance` of a level already kept (a level touched three
 * times is one level, not three).
 */
function levelsFrom(pivotList, price, tolerance, keep = 4) {
  const sorted = [...pivotList].sort(
    (a, b) => Math.abs(a.price - price) - Math.abs(b.price - price),
  );

  const out = [];
  for (const p of sorted) {
    const near = out.find((l) => Math.abs(l.price - p.price) <= tolerance);
    if (near) {
      near.touches++;
      continue;
    }
    out.push({ price: p.price, touches: 1, time: p.time });
    if (out.length >= keep) break;
  }
  return out;
}

/** Higher-highs / lower-lows read on the recent swings. */
function structure(pv) {
  const h = pv.highs.slice(-3).map((p) => p.price);
  const l = pv.lows.slice(-3).map((p) => p.price);
  if (h.length < 2 || l.length < 2) return 'unclear (too few swings)';

  const risingHighs = h[h.length - 1] > h[h.length - 2];
  const risingLows = l[l.length - 1] > l[l.length - 2];

  if (risingHighs && risingLows) return 'uptrend (higher highs, higher lows)';
  if (!risingHighs && !risingLows) return 'downtrend (lower highs, lower lows)';
  if (risingLows && !risingHighs) return 'contracting (lower highs, higher lows) — coiling';
  return 'expanding (higher highs, lower lows) — choppy';
}

/* ---------------- the read ---------------- */

/**
 * Everything computable about a symbol at one interval.
 *
 * `wanted` is the list of indicators switched on in the toolbar, so what the
 * model reads matches what the user is looking at. Structure, levels and the
 * candle tape are always included — they are the chart itself, not an overlay.
 */
async function analyze(symbol, interval, wanted = [], { all = false } = {}) {
  const { candles, source, interval: label, symbol: display, name, proxy } =
    await getCandles(symbol, interval);
  if (candles.length < 30) throw new Error(`only ${candles.length} candles for ${display}`);

  const closes = candles.map((c) => c.close);
  const price = last(closes);
  // `all` is what Autotrade uses: the toolbar decides what is *drawn*, but a
  // model deciding whether to risk money should not be reading a deliberately
  // partial chart.
  const on = { has: (id) => all || wanted.map((w) => String(w).toLowerCase()).includes(id) };
  const atrValue = atr(candles);
  const pv = pivots(candles);

  // Level tolerance scales with volatility, so it means the same thing on gold
  // as it does on SHIB.
  const tolerance = (atrValue || price * 0.004) * 0.75;

  const indicators = {};
  if (on.has('ema')) {
    indicators.ema = {
      9: ema(closes, 9), 21: ema(closes, 21), 50: ema(closes, 50), 200: ema(closes, 200),
    };
  }
  if (on.has('sma')) indicators.sma = { 20: sma(closes, 20), 50: sma(closes, 50) };
  if (on.has('rsi')) indicators.rsi = rsi(closes);
  if (on.has('macd')) indicators.macd = macd(closes);
  if (on.has('bb')) indicators.bollinger = bollinger(closes);
  if (on.has('atr')) indicators.atr = atrValue;
  if (on.has('stoch')) indicators.stochastic = stochastic(candles);
  if (on.has('volume')) {
    const vols = candles.map((c) => c.volume);
    const avg = sma(vols, 20);
    indicators.volume = { last: last(vols), avg20: avg, ratio: avg ? last(vols) / avg : undefined };
  }

  // The rest are Autotrade-only — the toolbar has no chips for them because
  // the hosted widget cannot draw several of them anyway.
  if (all) {
    indicators.adx = adx(candles);
    indicators.cci = cci(candles);
    indicators.williamsR = williamsR(candles);
    indicators.roc = roc(closes);
    indicators.stochRsi = stochRsi(closes);
    indicators.keltner = keltner(candles, closes);
    indicators.donchian = donchian(candles);
    indicators.obv = obv(candles);
    indicators.mfi = mfi(candles);
    indicators.vwap = vwap(candles);
    indicators.pivots = floorPivots(candles);
    indicators.regression = regression(closes);
    indicators.supertrend = supertrend(candles);
    indicators.ichimoku = ichimoku(candles);
  }

  const recent = candles.slice(-60);
  return {
    symbol: display,
    name,
    interval: label,
    source,
    proxy,
    asOf: new Date(last(candles).time).toISOString(),
    candleCount: candles.length,
    price,
    changePct: ((price - closes[closes.length - 2]) / closes[closes.length - 2]) * 100,
    session: {
      high: Math.max(...recent.map((c) => c.high)),
      low: Math.min(...recent.map((c) => c.low)),
      range: Math.max(...recent.map((c) => c.high)) - Math.min(...recent.map((c) => c.low)),
    },
    structure: structure(pv),
    resistance: levelsFrom(pv.highs.filter((p) => p.price > price), price, tolerance),
    support: levelsFrom(pv.lows.filter((p) => p.price < price), price, tolerance),
    indicators,
    tape: candles.slice(-12),
    // Handed out so paper.js can mark positions and drawings.js can anchor
    // objects without re-fetching the same series.
    candles,
  };
}

/* ---------------- prompt formatting ---------------- */

const fmt = (v) => (Number.isFinite(v) ? prices.formatPrice(v) : 'n/a');
const pct = (v) => (Number.isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` : 'n/a');

/** The analysis as the compact text block the model actually reads. */
function formatAnalysis(a) {
  const lines = [
    `SYMBOL: ${a.symbol}${a.name && a.name !== a.symbol ? ` (${a.name})` : ''}  TIMEFRAME: ${a.interval}`,
    `LAST CANDLE CLOSE: ${fmt(a.price)}  (${pct(a.changePct)} vs previous candle)`,
    `RANGE, LAST 60 CANDLES: ${fmt(a.session.low)} – ${fmt(a.session.high)}`,
    `MARKET STRUCTURE: ${a.structure}`,
  ];

  if (a.resistance.length) {
    lines.push(
      `RESISTANCE ABOVE: ${a.resistance.map((l) => `${fmt(l.price)} (${l.touches}x)`).join(', ')}`,
    );
  }
  if (a.support.length) {
    lines.push(
      `SUPPORT BELOW: ${a.support.map((l) => `${fmt(l.price)} (${l.touches}x)`).join(', ')}`,
    );
  }

  const ind = a.indicators;
  if (ind.ema) {
    lines.push(
      `EMA: 9=${fmt(ind.ema[9])} 21=${fmt(ind.ema[21])} 50=${fmt(ind.ema[50])} 200=${fmt(ind.ema[200])}`,
    );
  }
  if (ind.sma) lines.push(`SMA: 20=${fmt(ind.sma[20])} 50=${fmt(ind.sma[50])}`);
  if (Number.isFinite(ind.rsi)) lines.push(`RSI(14): ${ind.rsi.toFixed(1)}`);
  if (ind.macd) {
    lines.push(
      `MACD(12,26,9): line=${ind.macd.macd.toFixed(6)} signal=${ind.macd.signal.toFixed(6)} ` +
      `histogram=${ind.macd.histogram.toFixed(6)}`,
    );
  }
  if (ind.bollinger) {
    lines.push(
      `BOLLINGER(20,2): upper=${fmt(ind.bollinger.upper)} mid=${fmt(ind.bollinger.middle)} ` +
      `lower=${fmt(ind.bollinger.lower)} width=${(ind.bollinger.width * 100).toFixed(2)}%`,
    );
  }
  if (Number.isFinite(ind.atr)) lines.push(`ATR(14): ${fmt(ind.atr)}`);
  if (ind.stochastic) {
    lines.push(`STOCH(14,3): %K=${ind.stochastic.k.toFixed(1)} %D=${ind.stochastic.d.toFixed(1)}`);
  }
  if (ind.volume) {
    lines.push(
      `VOLUME: last=${fmt(ind.volume.last)} 20-avg=${fmt(ind.volume.avg20)}` +
      (Number.isFinite(ind.volume.ratio) ? ` (${ind.volume.ratio.toFixed(2)}x average)` : ''),
    );
  }
  if (ind.adx) {
    lines.push(
      `ADX(14): ${ind.adx.adx.toFixed(1)} (+DI ${ind.adx.plusDi.toFixed(1)}, −DI ${ind.adx.minusDi.toFixed(1)}) ` +
      `— below 20 is no trend, above 25 is trending`,
    );
  }
  if (Number.isFinite(ind.cci)) lines.push(`CCI(20): ${ind.cci.toFixed(1)}`);
  if (Number.isFinite(ind.williamsR)) lines.push(`WILLIAMS %R(14): ${ind.williamsR.toFixed(1)}`);
  if (Number.isFinite(ind.roc)) lines.push(`ROC(12): ${ind.roc.toFixed(2)}%`);
  if (Number.isFinite(ind.stochRsi)) lines.push(`STOCH RSI(14): ${ind.stochRsi.toFixed(1)}`);
  if (ind.keltner) {
    lines.push(
      `KELTNER(20,2): upper=${fmt(ind.keltner.upper)} mid=${fmt(ind.keltner.middle)} lower=${fmt(ind.keltner.lower)}`,
    );
  }
  if (ind.donchian) {
    lines.push(
      `DONCHIAN(20): upper=${fmt(ind.donchian.upper)} mid=${fmt(ind.donchian.middle)} lower=${fmt(ind.donchian.lower)}`,
    );
  }
  if (Number.isFinite(ind.mfi)) lines.push(`MFI(14): ${ind.mfi.toFixed(1)}`);
  if (Number.isFinite(ind.obv)) lines.push(`OBV (cumulative over the window): ${fmt(ind.obv)}`);
  if (ind.vwap) {
    lines.push(`VWAP (session, anchored ${ind.vwap.anchor}, ${ind.vwap.bars} bars): ${fmt(ind.vwap.value)}`);
  }
  if (ind.pivots) {
    lines.push(
      `FLOOR PIVOTS from ${ind.pivots.day} (prev day H ${fmt(ind.pivots.prevHigh)} L ${fmt(ind.pivots.prevLow)} ` +
      `C ${fmt(ind.pivots.prevClose)}): R2 ${fmt(ind.pivots.r2)} R1 ${fmt(ind.pivots.r1)} ` +
      `P ${fmt(ind.pivots.pivot)} S1 ${fmt(ind.pivots.s1)} S2 ${fmt(ind.pivots.s2)}`,
    );
  }
  if (ind.regression) {
    lines.push(
      `REGRESSION CHANNEL(${ind.regression.period}): value=${fmt(ind.regression.value)} ` +
      `upper=${fmt(ind.regression.upper)} lower=${fmt(ind.regression.lower)} ` +
      `slope=${ind.regression.slopePerBar.toFixed(6)}/bar R²=${ind.regression.r2.toFixed(2)} ` +
      `— R² below ~0.3 means a straight line does not describe this move`,
    );
  }
  if (ind.supertrend) {
    lines.push(
      `SUPERTREND(10,3): ${ind.supertrend.direction}, flip level ${fmt(ind.supertrend.stop)}`,
    );
  }
  if (ind.ichimoku) {
    lines.push(
      `ICHIMOKU: tenkan=${fmt(ind.ichimoku.tenkan)} kijun=${fmt(ind.ichimoku.kijun)} ` +
      `senkouA=${fmt(ind.ichimoku.senkouA)} senkouB=${fmt(ind.ichimoku.senkouB)}`,
    );
  }

  lines.push(
    '',
    'LAST 12 CANDLES (oldest first) — time, open, high, low, close:',
    ...a.tape.map(
      (c) =>
        `  ${new Date(c.time).toISOString().replace(/\.\d{3}Z$/, 'Z')}  ` +
        `O ${fmt(c.open)}  H ${fmt(c.high)}  L ${fmt(c.low)}  C ${fmt(c.close)}`,
    ),
    '',
    `Data from ${a.source}, last candle opened ${a.asOf.replace(/\.\d{3}Z$/, 'Z')}.`,
  );

  if (a.proxy) {
    lines.push(
      `NOTE: no spot candle feed exists for ${a.symbol}, so these candles are ${a.proxy}. ` +
      'Structure, levels and indicators are valid, but the prices carry a futures basis and sit ' +
      'above the spot quote in LIVE MARKET DATA — the two are different instruments.\n' +
      'Compare levels, support and resistance ONLY against the candle prices above. Never measure ' +
      'a distance between the spot quote and a level taken from these candles: that number is the ' +
      'basis, not a move, and it is meaningless. Quote spot only when asked what it is trading at, ' +
      'and say which of the two you mean.',
    );
  }

  return lines.join('\n');
}

module.exports = {
  getCandles,
  analyze,
  formatAnalysis,
  codeForLabel,
  INTERVALS,

  /**
   * The raw indicator functions, exposed for one reason: brain/indicators.py
   * reimplements these in Python so a backtest can compute them bar by bar, and
   * two implementations of RSI that disagree produce a study of a system that
   * does not exist. `python -m brain parity` runs both over the same candles
   * and fails on any disagreement. Nothing in the app reads this — analyze()
   * remains the way to get a chart read.
   */
  __indicators: { sma, ema, emaSeries, rsi, atr, adx, bollinger, donchian, macd, stochastic },
};
