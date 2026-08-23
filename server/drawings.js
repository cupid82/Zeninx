/**
 * Qwen's drawing tools.
 *
 * The widget is a cross-origin iframe, so nothing here paints onto the chart —
 * and per note 16b §10 that turns out not to matter, because every drawing tool
 * has an exact computable equivalent and the note is explicit that a mark which
 * cannot become a number cannot be tested. So the model draws in numbers: a ray
 * is a constant price valid from a bar onward, a zone is an interval, a
 * trendline is `price = a + b × bar`. Each is re-evaluated against live candles
 * every run and reported back as a distance.
 *
 * Three rules from 16b §8 are enforced here rather than merely stated, because
 * a model asked politely to keep a tidy chart will not:
 *   - at most 8 objects per symbol (§8 "every object is a claim")
 *   - every object must be named (§8 "if you cannot name it, delete it")
 *   - rays, not infinite lines (§2) — objects carry a birth bar and are only
 *     valid forward of it
 */

const fs = require('fs/promises');
const path = require('path');
const { ROOT } = require('./paths');
const prices = require('./prices');

const FILE = path.join(ROOT, 'qwen-drawings.json');
const MAX_PER_SYMBOL = 8;
const FIB_LEVELS = [0.236, 0.382, 0.5, 0.618, 0.786];

const TYPES = new Set(['ray', 'zone', 'trendline', 'fib']);

let queue = Promise.resolve();

async function load() {
  try {
    const parsed = JSON.parse(await fs.readFile(FILE, 'utf8'));
    return { version: 1, objects: [], ...parsed, objects: parsed.objects || [] };
  } catch (err) {
    if (err.code !== 'ENOENT') throw new Error(`qwen-drawings.json unreadable: ${err.message}`);
    const fresh = { version: 1, created: new Date().toISOString(), objects: [] };
    await fs.writeFile(FILE, `${JSON.stringify(fresh, null, 2)}\n`, 'utf8');
    return fresh;
  }
}

function transaction(fn) {
  queue = queue.then(async () => {
    const store = await load();
    const result = await fn(store);
    await fs.writeFile(FILE, `${JSON.stringify(store, null, 2)}\n`, 'utf8');
    return result;
  });
  return queue;
}

const newId = () => `d_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

/**
 * Turn "N bars ago" into a candle timestamp. The model reasons in bars because
 * it is reading a candle tape; storage is in time so the object survives a
 * timeframe change.
 */
function barsAgoToTime(candles, barsAgo) {
  const index = Math.max(0, Math.min(candles.length - 1, candles.length - 1 - Math.round(barsAgo)));
  return candles[index].time;
}

/* ---------------- creating ---------------- */

/**
 * @param {object} raw       the model's proposed object
 * @param {object} context   { symbol, interval, candles }
 */
async function add(raw, context) {
  return transaction((store) => {
    const { symbol, interval, candles } = context;
    const display = prices.route(symbol).display;
    const reject = (reason) => ({ ok: false, reason });

    const type = String(raw?.type || '').toLowerCase();
    if (!TYPES.has(type)) return reject(`unknown drawing type "${raw?.type}" — use ray, zone, trendline or fib`);

    // 16b §8 — if you cannot name it, delete it.
    const name = String(raw.name || '').trim().slice(0, 40);
    if (name.length < 2) {
      return reject('every object needs a name ("PDH", "London open", "range top") — an unnamed object gets deleted');
    }

    const mine = store.objects.filter((o) => o.symbol === display);
    if (mine.length >= MAX_PER_SYMBOL) {
      return reject(
        `${display} already has ${mine.length} objects, the maximum. Delete one first — ` +
        'every object is a claim, and a cluttered chart guarantees price is always "at" something.',
      );
    }

    const object = {
      id: newId(),
      at: new Date().toISOString(),
      symbol: display,
      timeframe: interval,
      type,
      name,
      note: String(raw.note || '').slice(0, 200),
      // 16b §2 — a level has a birth date and did not exist before it formed.
      from: candles?.length ? barsAgoToTime(candles, Number(raw.from_bars_ago) || 0) : Date.now(),
    };

    if (type === 'ray') {
      const price = Number(raw.price);
      if (!Number.isFinite(price)) return reject('a ray needs a price');
      object.price = price;
    }

    if (type === 'zone') {
      const low = Number(raw.low);
      const high = Number(raw.high);
      if (!Number.isFinite(low) || !Number.isFinite(high)) return reject('a zone needs low and high');
      if (high <= low) return reject('zone high must be above low');
      object.low = low;
      object.high = high;
    }

    if (type === 'trendline') {
      const p0 = Number(raw.from_price);
      const p1 = Number(raw.to_price);
      if (!Number.isFinite(p0) || !Number.isFinite(p1)) {
        return reject('a trendline needs from_price and to_price');
      }
      if (!candles?.length) return reject('no candles to anchor a trendline against');

      const t0 = barsAgoToTime(candles, Number(raw.from_bars_ago));
      const t1 = barsAgoToTime(candles, Number(raw.to_bars_ago) || 0);
      if (t1 === t0) return reject('trendline anchors are on the same bar');

      object.t0 = t0;
      object.p0 = p0;
      object.t1 = t1;
      object.p1 = p1;
      object.from = Math.min(t0, t1);
      object.touches = 2; // 16b §3.1 — two points define any line; the third is evidence
    }

    if (type === 'fib') {
      const high = Number(raw.high);
      const low = Number(raw.low);
      if (!Number.isFinite(high) || !Number.isFinite(low)) return reject('a fib needs the swing high and low');
      if (high <= low) return reject('fib high must be above low');
      object.high = high;
      object.low = low;
      object.direction = raw.direction === 'down' ? 'down' : 'up';
    }

    store.objects.push(object);
    return { ok: true, object };
  });
}

async function remove(id) {
  return transaction((store) => {
    const at = store.objects.findIndex((o) => o.id === id);
    if (at === -1) return { ok: false, reason: `no drawing ${id}` };
    return { ok: true, removed: store.objects.splice(at, 1)[0] };
  });
}

async function list(symbol) {
  const { objects } = await load();
  if (!symbol) return objects;
  const display = prices.route(symbol).display;
  return objects.filter((o) => o.symbol === display);
}

/* ---------------- evaluating ---------------- */

/** Price of a two-point trendline at time `t`. 16b §10. */
function trendlineAt(object, t) {
  if (object.t1 === object.t0) return object.p0;
  const slope = (object.p1 - object.p0) / (object.t1 - object.t0);
  return object.p0 + slope * (t - object.t0);
}

/**
 * Every object measured against where price actually is.
 *
 * Distances are reported in ATR as well as currency, because "12 away" means
 * nothing without knowing whether a bar moves 2 or 200.
 */
function evaluate(objects, { price, atr, candles }) {
  const now = candles?.length ? candles[candles.length - 1].time : Date.now();
  const inAtr = (distance) => (Number.isFinite(atr) && atr > 0 ? distance / atr : null);

  return objects.map((object) => {
    const out = { id: object.id, type: object.type, name: object.name, note: object.note };

    if (object.type === 'ray') {
      const distance = price - object.price;
      out.level = object.price;
      out.side = distance > 0 ? 'below price' : 'above price';
      out.distance = Number(Math.abs(distance).toFixed(8));
      out.distanceAtr = inAtr(Math.abs(distance));
    }

    if (object.type === 'zone') {
      const inside = price >= object.low && price <= object.high;
      out.low = object.low;
      out.high = object.high;
      out.inside = inside;
      if (!inside) {
        const distance = price < object.low ? object.low - price : price - object.high;
        out.side = price < object.low ? 'above price' : 'below price';
        out.distance = Number(distance.toFixed(8));
        out.distanceAtr = inAtr(distance);
      }
    }

    if (object.type === 'trendline') {
      const value = trendlineAt(object, now);
      const distance = price - value;
      out.valueNow = Number(value.toFixed(8));
      out.side = distance > 0 ? 'below price' : 'above price';
      out.distance = Number(Math.abs(distance).toFixed(8));
      out.distanceAtr = inAtr(Math.abs(distance));
      out.touches = object.touches || 2;
    }

    if (object.type === 'fib') {
      const span = object.high - object.low;
      out.levels = FIB_LEVELS.map((ratio) => ({
        ratio,
        // Retracement of an up-move comes down from the high; of a down-move, up from the low.
        price: Number(
          (object.direction === 'up' ? object.high - ratio * span : object.low + ratio * span).toFixed(8),
        ),
      }));
      const nearest = out.levels.reduce((best, l) =>
        Math.abs(l.price - price) < Math.abs(best.price - price) ? l : best,
      );
      out.nearest = nearest;
      out.distanceAtr = inAtr(Math.abs(nearest.price - price));
    }

    // 16b §8 — a broken level left on the chart pollutes every future read.
    if (out.distanceAtr !== null && out.distanceAtr > 4) {
      out.stale = `price is ${out.distanceAtr.toFixed(1)} ATR away — consider deleting`;
    }

    return out;
  });
}

/** The drawings block for the prompt. */
function format(evaluated, symbol) {
  if (!evaluated.length) {
    return `YOUR DRAWINGS on ${symbol}: none. You may draw up to ${MAX_PER_SYMBOL} objects.`;
  }

  const fmt = (v) => (Number.isFinite(v) ? prices.formatPrice(v) : 'n/a');
  const atr = (v) => (v === null || v === undefined ? '' : ` (${v.toFixed(1)} ATR)`);

  const lines = [`YOUR DRAWINGS on ${symbol} — ${evaluated.length}/${MAX_PER_SYMBOL} objects, measured against price now:`];

  for (const o of evaluated) {
    if (o.type === 'ray') {
      lines.push(`  [${o.id}] RAY "${o.name}" at ${fmt(o.level)} — ${o.side}, ${fmt(o.distance)} away${atr(o.distanceAtr)}`);
    }
    if (o.type === 'zone') {
      lines.push(
        `  [${o.id}] ZONE "${o.name}" ${fmt(o.low)}–${fmt(o.high)} — ` +
        (o.inside ? 'PRICE IS INSIDE THIS ZONE' : `${o.side}, ${fmt(o.distance)} away${atr(o.distanceAtr)}`),
      );
    }
    if (o.type === 'trendline') {
      lines.push(
        `  [${o.id}] TRENDLINE "${o.name}" — worth ${fmt(o.valueNow)} at the current bar, ` +
        `${o.side}, ${fmt(o.distance)} away${atr(o.distanceAtr)}, ${o.touches} touches`,
      );
    }
    if (o.type === 'fib') {
      lines.push(
        `  [${o.id}] FIB "${o.name}" — ${o.levels.map((l) => `${l.ratio}=${fmt(l.price)}`).join(' ')} ` +
        `· nearest ${o.nearest.ratio} at ${fmt(o.nearest.price)}${atr(o.distanceAtr)}`,
      );
    }
    if (o.note) lines.push(`         note: ${o.note}`);
    if (o.stale) lines.push(`         ⚠ ${o.stale}`);
  }

  return lines.join('\n');
}

module.exports = { FILE, MAX_PER_SYMBOL, add, remove, list, evaluate, format, trendlineAt };
