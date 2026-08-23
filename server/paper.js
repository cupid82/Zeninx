/**
 * The paper trading account — positions, fills, journal, metrics.
 *
 * Built to the spec in the vault rather than invented: the journal fields are
 * note 23b §7, the sizing and R arithmetic are note 22 §1–5, the cost and fill
 * assumptions are 23b §3 and §6. Where the vault says a simulator flatters you,
 * this one is deliberately pessimistic instead:
 *
 *   - fills need price to trade THROUGH a level, not touch it (23b §3)
 *   - stop exits pay slippage of 0.5 × spread (23b §6)
 *   - the full spread is charged across the round trip
 *   - a candle that hits stop and target both is assumed to have hit the stop
 *
 * The model never chooses size. It states a direction, a stop and a target, and
 * the engine computes size from the account's fixed risk fraction — note 22 §4:
 * "stop first, size second". That single split is what stops a model that wants
 * a bigger position from quietly widening its own risk.
 */

const fs = require('fs/promises');
const path = require('path');
const { ROOT } = require('./paths');
const prices = require('./prices');

const FILE = path.join(ROOT, 'paper-account.json');

/** Serialises writes so a mark and an open cannot interleave. */
let queue = Promise.resolve();

const DEFAULTS = {
  // 23b §6: "starting balance = your real intended capital. Not a round number,
  // not the default." 2000 is a placeholder the user is meant to change.
  startingBalance: 2000,
  riskPct: 0.01,          // note 22 §2 — 1% is standard
  maxOpenRiskPct: 0.06,   // note 22 §8 — total open risk ceiling
  maxPerSymbolRiskPct: 0.02,
  maxOpenPositions: 3,
  maxPendingOrders: 4,
  dailyLossLimitR: -3,    // note 22 §8
  minStopAtr: 0.5,        // note 22 §4 — below this the stop is inside noise
  commissionPerSide: 0,   // set to your broker's, in account currency per trade
};

/* ---------------- instrument mechanics ---------------- */

/**
 * What one point of price movement is worth, and what the round trip costs.
 *
 * Forex is the case that actually needs care: a unit of EURUSD makes its P&L in
 * USD directly, but a unit of USDJPY makes it in JPY, which is worth 1/price
 * USD. Getting this backwards silently scales every JPY result by ~150.
 */
function instrument(symbol, price) {
  const route = prices.route(symbol);
  const bare = route.display;

  if (route.kind === 'forex') {
    const base = bare.slice(0, 3);
    const quote = bare.slice(3);
    const jpy = quote === 'JPY';

    return {
      kind: 'forex',
      display: bare,
      // Quoted in USD (EURUSD) → 1. Based in USD (USDJPY) → 1/price. Anything
      // else is a cross and would need a third rate; flagged rather than faked.
      valuePerPoint: quote === 'USD' ? 1 : base === 'USD' ? 1 / price : 1,
      approximate: quote !== 'USD' && base !== 'USD',
      pip: jpy ? 0.01 : 0.0001,
      spread: jpy ? 0.01 : 0.0001, // ~1 pip, retail major
      sizeStep: 100, // units of base currency
      unit: 'units',
    };
  }

  if (route.kind === 'metal') {
    return {
      kind: 'metal', display: bare, valuePerPoint: 1, pip: 0.01,
      spread: 0.3, sizeStep: 0.01, unit: 'oz',
    };
  }

  if (route.kind === 'crypto') {
    return {
      kind: 'crypto', display: bare, valuePerPoint: 1, pip: price * 0.0001,
      spread: price * 0.0002, // 2 bps, typical taker book on a major pair
      sizeStep: 0.00001, unit: 'coins',
    };
  }

  return {
    kind: 'equity', display: bare, valuePerPoint: 1, pip: 0.01,
    spread: price * 0.0005, sizeStep: 1, unit: 'shares',
  };
}

const roundTo = (value, step) => Math.round(value / step) * step;

/* ---------------- store ---------------- */

const EMPTY = {
  version: 1,
  config: { ...DEFAULTS },
  balance: DEFAULTS.startingBalance,
  openedAt: null,
  positions: [],
  /** Resting limit and stop entry orders, note 04 §3. */
  orders: [],
  journal: [],
  /** Balance after every close, oldest first — the account's shape over time. */
  equity_curve: [],
  /** Archived journals from any restart, so a reset never erases a record. */
  archives: [],
  nextId: 1,
  nextOrderId: 1,
};

async function load() {
  try {
    const parsed = JSON.parse(await fs.readFile(FILE, 'utf8'));
    return {
      ...EMPTY,
      ...parsed,
      config: { ...DEFAULTS, ...(parsed.config || {}) },
      positions: parsed.positions || [],
      orders: parsed.orders || [],
      journal: parsed.journal || [],
      equity_curve: parsed.equity_curve || [],
      archives: parsed.archives || [],
      nextOrderId: parsed.nextOrderId || 1,
    };
  } catch (err) {
    if (err.code !== 'ENOENT') throw new Error(`paper-account.json unreadable: ${err.message}`);
    const fresh = { ...EMPTY, openedAt: new Date().toISOString() };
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

/* ---------------- opening ---------------- */

/**
 * Turn an entry decision into a position: validate it, size it, run the risk
 * gates, and push it into the store. Mutates `store`.
 *
 * Shared by market orders and by pending orders that fill later, so the gates
 * are applied at the moment risk is actually taken rather than when the order
 * was written. Equity moves between the two.
 *
 * Every rejection returns a reason in plain language, because that reason is
 * fed back to the model on the next run. A refused trade that explains itself
 * is the most direct teaching signal in the whole system.
 */
function createPosition(store, request, context) {
  const { symbol, interval, atr, fillPrice, entryRef, openedAt, orderId, orderType } = context;
  const direction = request.direction === 'short' ? 'short' : 'long';
  const stop = Number(request.stop);
  const target = Number(request.target);

  const reject = (reason) => ({ ok: false, reason });

  if (!Number.isFinite(stop)) return reject('no stop price given — a trade without a stop is not a trade');
  if (!Number.isFinite(fillPrice)) return reject('no price available to fill against');

  // The stop must be on the losing side of entry, or it is not a stop.
  if (direction === 'long' && stop >= entryRef) {
    return reject(`long stop ${stop} is at or above entry ${entryRef} — a long stop goes below`);
  }
  if (direction === 'short' && stop <= entryRef) {
    return reject(`short stop ${stop} is at or below entry ${entryRef} — a short stop goes above`);
  }
  if (Number.isFinite(target)) {
    if (direction === 'long' && target <= entryRef) return reject('long target must be above entry');
    if (direction === 'short' && target >= entryRef) return reject('short target must be below entry');
  }

  const stopDistance = Math.abs(entryRef - stop);
  if (stopDistance <= 0) return reject('stop distance is zero');

  // Note 22 §4 — a stop inside normal bar noise will not survive.
  if (Number.isFinite(atr) && atr > 0 && stopDistance / atr < store.config.minStopAtr) {
    return reject(
      `stop is ${(stopDistance / atr).toFixed(2)} × ATR from entry, inside normal noise ` +
      `(minimum ${store.config.minStopAtr} × ATR = ${(atr * store.config.minStopAtr).toFixed(5)})`,
    );
  }

  const equity = store.balance;
  const spec = instrument(symbol, entryRef);

  // Note 22 §3.1 — the universal formula. Size is derived, never requested.
  const riskAmount = equity * store.config.riskPct;
  const rawSize = riskAmount / (stopDistance * spec.valuePerPoint);
  const size = roundTo(rawSize, spec.sizeStep);

  if (!(size > 0)) {
    return reject(
      `computed size rounds to zero — ${spec.display} trades in steps of ${spec.sizeStep} ` +
      `${spec.unit} and $${riskAmount.toFixed(2)} of risk over a ${stopDistance} stop does not reach one step`,
    );
  }

  // Actual risk after rounding, which is what the gates below must use.
  const risk = size * stopDistance * spec.valuePerPoint;

  if (store.positions.length >= store.config.maxOpenPositions) {
    return reject(`already at the ${store.config.maxOpenPositions}-position limit`);
  }
  if (store.positions.some((p) => p.symbol === spec.display && p.direction === direction)) {
    return reject(`already ${direction} ${spec.display} — adding to it is a separate decision, not a new trade`);
  }

  // Resting orders commit risk too, so they count against the caps.
  const committed = (extra) =>
    store.positions.reduce((sum, p) => sum + p.risk_currency, 0) +
    store.orders.filter(extra).reduce((sum, o) => sum + (o.intended_risk || 0), 0);

  const openRisk = committed((o) => o.id !== orderId);
  if (openRisk + risk > equity * store.config.maxOpenRiskPct) {
    return reject(
      `total open risk would be $${(openRisk + risk).toFixed(2)}, over the ` +
      `${(store.config.maxOpenRiskPct * 100).toFixed(0)}% cap of $${(equity * store.config.maxOpenRiskPct).toFixed(2)}`,
    );
  }

  const symbolRisk =
    store.positions.filter((p) => p.symbol === spec.display).reduce((sum, p) => sum + p.risk_currency, 0) +
    store.orders
      .filter((o) => o.symbol === spec.display && o.id !== orderId)
      .reduce((sum, o) => sum + (o.intended_risk || 0), 0);

  if (symbolRisk + risk > equity * store.config.maxPerSymbolRiskPct) {
    return reject(`would exceed the ${(store.config.maxPerSymbolRiskPct * 100).toFixed(0)}% per-symbol risk cap on ${spec.display}`);
  }

  // Note 22 §8 — stop trading for the day at −3R.
  const today = new Date().toISOString().slice(0, 10);
  const todayR = store.journal
    .filter((t) => t.datetime_utc.slice(0, 10) === today)
    .reduce((sum, t) => sum + t.r_multiple, 0);
  if (todayR <= store.config.dailyLossLimitR) {
    return reject(
      `daily loss limit reached (${todayR.toFixed(2)}R today, limit ${store.config.dailyLossLimitR}R). ` +
      'No more trades today.',
    );
  }

  const position = {
    id: `t${store.nextId++}`,
    datetime_utc: openedAt || new Date().toISOString(),
    symbol: spec.display,
    timeframe: interval,
    direction,
    entry_price: Number(fillPrice.toFixed(8)),
    requested_entry: entryRef,
    entry_type: orderType || 'market',
    from_order: orderId || null,
    stop_price: stop,
    target_price: Number.isFinite(target) ? target : null,
    size,
    unit: spec.unit,
    value_per_point: spec.valuePerPoint,
    spread: spec.spread,
    risk_currency: Number(risk.toFixed(2)),
    planned_rr: Number.isFinite(target)
      ? Number((Math.abs(target - entryRef) / stopDistance).toFixed(2))
      : null,
    stop_atr_multiple: Number.isFinite(atr) && atr > 0 ? Number((stopDistance / atr).toFixed(2)) : null,
    setup_tag: String(request.setup_tag || 'unspecified').slice(0, 40),
    note: String(request.reason || '').slice(0, 300),
    followed_rules: request.followed_rules !== false,
    // Excursions, tracked in currency and reported in R (23b §7).
    mae: 0,
    mfe: 0,
    marked_to: null,
    commission: store.config.commissionPerSide,
  };

  store.positions.push(position);
  return { ok: true, position };
}

/** Open at market, right now. */
async function open(request, context) {
  return transaction((store) => {
    const { symbol, price, atr, interval } = context;
    if (!Number.isFinite(price)) return { ok: false, reason: 'no current price available to fill against' };

    const direction = request.direction === 'short' ? 'short' : 'long';
    const spec = instrument(symbol, price);

    // Note 04 §1 — you buy at the ask and sell at the bid, never at the last.
    const fillPrice = direction === 'long' ? price + spec.spread / 2 : price - spec.spread / 2;

    return createPosition(store, request, {
      symbol, interval, atr, fillPrice, entryRef: price, orderType: 'market',
    });
  });
}

/* ---------------- pending orders (note 04 §3) ---------------- */

/**
 * Place a resting order.
 *
 * The four placements in note 04 §3.1–3.2 are enforced rather than assumed,
 * because getting one backwards is the "wrong side" failure in §9 and it is
 * silent — a buy limit above market simply fills instantly at a worse price
 * than intended and looks like a normal trade afterwards.
 *
 *   BUY LIMIT   below market   waiting for price to fall to you
 *   SELL LIMIT  above market   waiting for price to rise to you
 *   BUY STOP    above market   breakout entry
 *   SELL STOP   below market   breakdown entry
 */
async function placeOrder(request, context) {
  return transaction((store) => {
    const { symbol, interval, price, atr } = context;
    const reject = (reason) => ({ ok: false, reason });

    const direction = request.direction === 'short' ? 'short' : 'long';
    const type = String(request.type || 'market').toLowerCase();
    const entry = Number(request.entry);
    const stop = Number(request.stop);
    const target = Number(request.target);

    if (!['limit', 'stop'].includes(type)) {
      return reject(`order type "${type}" is not a resting order — use limit or stop, or open at market`);
    }
    if (!Number.isFinite(entry)) return reject('a resting order needs an entry price');
    if (!Number.isFinite(stop)) return reject('a resting order needs a stop — brackets go on at placement, not later');
    if (!Number.isFinite(price)) return reject('no current price to place relative to');

    const side = direction === 'long' ? 'buy' : 'sell';

    // The four placements. Getting one backwards is note 04 §9's "wrong side".
    if (type === 'limit' && side === 'buy' && entry >= price) {
      return reject(`a BUY LIMIT rests BELOW market — ${entry} is at or above the current ${prices.formatPrice(price)}. Use a buy stop for a breakout.`);
    }
    if (type === 'limit' && side === 'sell' && entry <= price) {
      return reject(`a SELL LIMIT rests ABOVE market — ${entry} is at or below the current ${prices.formatPrice(price)}. Use a sell stop for a breakdown.`);
    }
    if (type === 'stop' && side === 'buy' && entry <= price) {
      return reject(`a BUY STOP rests ABOVE market — ${entry} is at or below the current ${prices.formatPrice(price)}. Use a buy limit to wait for a pullback.`);
    }
    if (type === 'stop' && side === 'sell' && entry >= price) {
      return reject(`a SELL STOP rests BELOW market — ${entry} is at or above the current ${prices.formatPrice(price)}. Use a sell limit to wait for a bounce.`);
    }

    // Same stop checks as a live entry, applied now so a bad order never rests.
    if (direction === 'long' && stop >= entry) return reject(`long stop ${stop} is at or above the entry ${entry}`);
    if (direction === 'short' && stop <= entry) return reject(`short stop ${stop} is at or below the entry ${entry}`);

    const stopDistance = Math.abs(entry - stop);
    if (Number.isFinite(atr) && atr > 0 && stopDistance / atr < store.config.minStopAtr) {
      return reject(
        `stop is ${(stopDistance / atr).toFixed(2)} × ATR from the entry, inside normal noise ` +
        `(minimum ${store.config.minStopAtr} × ATR)`,
      );
    }

    if (store.orders.length >= store.config.maxPendingOrders) {
      return reject(`already ${store.orders.length} orders resting, the limit. Cancel one first.`);
    }

    const spec = instrument(symbol, entry);
    const intendedRisk =
      roundTo((store.balance * store.config.riskPct) / (stopDistance * spec.valuePerPoint), spec.sizeStep) *
      stopDistance *
      spec.valuePerPoint;

    const order = {
      id: `o${store.nextOrderId++}`,
      at: new Date().toISOString(),
      symbol: spec.display,
      timeframe: interval,
      side,
      direction,
      type,
      entry,
      stop_price: stop,
      target_price: Number.isFinite(target) ? target : null,
      // Note 04 §3.3 — GTD. A breakout order still resting a day later is not
      // the trade that was reasoned about.
      expires_bars: Math.max(1, Math.min(200, Number(request.expires_bars) || 12)),
      bars_waited: 0,
      intended_risk: Number(intendedRisk.toFixed(2)),
      planned_rr: Number.isFinite(target)
        ? Number((Math.abs(target - entry) / stopDistance).toFixed(2))
        : null,
      setup_tag: String(request.setup_tag || 'unspecified').slice(0, 40),
      note: String(request.reason || '').slice(0, 300),
      followed_rules: request.followed_rules !== false,
      placed_price: price,
    };

    store.orders.push(order);
    return { ok: true, order };
  });
}

async function cancelOrder(id, reason = 'cancelled') {
  return transaction((store) => {
    const at = store.orders.findIndex((o) => o.id === id);
    if (at === -1) return { ok: false, reason: `no resting order ${id}` };
    const [order] = store.orders.splice(at, 1);
    return { ok: true, order, why: reason };
  });
}

/* ---------------- marking to market ---------------- */

/** Close a position and write the journal row. Mutates `store`. */
function settle(store, position, exitPrice, reason, exitTime) {
  const spec = { valuePerPoint: position.value_per_point, spread: position.spread };

  // Exit crosses the spread the other way.
  const fill = position.direction === 'long'
    ? exitPrice - spec.spread / 2
    : exitPrice + spec.spread / 2;

  const gross =
    (position.direction === 'long' ? fill - position.entry_price : position.entry_price - fill) *
    position.size *
    spec.valuePerPoint;

  const commission = (position.commission || 0) * 2;
  const pnl = gross - commission;

  const row = {
    id: position.id,
    datetime_utc: position.datetime_utc,
    closed_utc: exitTime || new Date().toISOString(),
    symbol: position.symbol,
    timeframe: position.timeframe,
    direction: position.direction,
    entry_price: position.entry_price,
    stop_price: position.stop_price,
    target_price: position.target_price,
    size: position.size,
    risk_currency: position.risk_currency,
    planned_rr: position.planned_rr,
    exit_price: Number(fill.toFixed(8)),
    exit_reason: reason,
    pnl_currency: Number(pnl.toFixed(2)),
    r_multiple: Number((pnl / position.risk_currency).toFixed(3)),
    mae: Number((-position.mae / position.risk_currency).toFixed(2)),
    mfe: Number((position.mfe / position.risk_currency).toFixed(2)),
    setup_tag: position.setup_tag,
    followed_rules: position.followed_rules,
    error_tag: position.error_tag || '',
    note: position.note,
  };

  store.balance = Number((store.balance + pnl).toFixed(2));
  store.journal.push(row);
  store.positions = store.positions.filter((p) => p.id !== position.id);

  // The balance after every close, kept on disk. The equity number on screen is
  // a single figure that says nothing about how it got there; this is the shape
  // of the account over time, and it survives a restart.
  store.equity_curve = store.equity_curve || [];
  store.equity_curve.push({
    at: row.closed_utc,
    trade: row.id,
    balance: store.balance,
    pnl: row.pnl_currency,
    r: row.r_multiple,
  });
  if (store.equity_curve.length > 500) store.equity_curve.shift();

  return row;
}

/**
 * Walk new candles and resolve anything that filled.
 *
 * A candle only says where price went, not in what order, so when a bar spans
 * both the stop and the target the stop is assumed to have gone first. That is
 * the pessimistic reading, and 23b §3 is explicit that every unmodelled detail
 * in a simulator runs in the flattering direction.
 *
 * @param {Array} candles OHLC, oldest first
 */
/**
 * Would this candle have filled the order, and at what price?
 *
 * A limit needs price to trade through it by the spread, not merely touch it:
 * note 04 §1 is explicit that charts are drawn from the bid, so a chart low of
 * X was never buyable at X — it was buyable at X plus the spread. A stop
 * triggers and becomes a market order, so it pays both the spread and slippage.
 */
function orderFill(order, candle, spec) {
  const half = spec.spread / 2;
  const slip = spec.spread * 0.5;

  if (order.type === 'limit') {
    if (order.side === 'buy' && candle.low < order.entry - half) return order.entry;
    if (order.side === 'sell' && candle.high > order.entry + half) return order.entry;
    return null;
  }

  // Stop: triggers on touch, then fills as a market order — worse, not better.
  if (order.side === 'buy' && candle.high > order.entry) return order.entry + half + slip;
  if (order.side === 'sell' && candle.low < order.entry) return order.entry - half - slip;
  return null;
}

async function mark(symbol, candles) {
  return transaction((store) => {
    const closed = [];
    const filled = [];
    const expired = [];
    const display = prices.route(symbol).display;

    if (!candles?.length) return { closed, filled, expired, marked: 0 };

    /* --- resting orders first: an order that fills becomes a position that
           the same batch of candles must then be marked against --- */
    for (const order of store.orders.filter((o) => o.symbol === display)) {
      const since = order.marked_to || new Date(order.at).getTime();
      const fresh = candles.filter((c) => c.time >= since);
      if (!fresh.length) continue;

      const spec = instrument(symbol, order.entry);
      let done = false;

      for (const candle of fresh) {
        const fillPrice = orderFill(order, candle, spec);
        if (fillPrice === null) {
          order.bars_waited++;
          if (order.bars_waited > order.expires_bars) {
            expired.push(order);
            done = true;
            break;
          }
          continue;
        }

        const result = createPosition(
          store,
          {
            direction: order.direction,
            stop: order.stop_price,
            target: order.target_price,
            setup_tag: order.setup_tag,
            reason: order.note,
            followed_rules: order.followed_rules,
          },
          {
            symbol,
            interval: order.timeframe,
            atr: undefined, // already checked at placement
            fillPrice,
            entryRef: order.entry,
            openedAt: new Date(candle.time).toISOString(),
            orderId: order.id,
            orderType: order.type,
          },
        );

        filled.push(
          result.ok
            ? { order, position: result.position }
            : { order, rejected: result.reason },
        );
        done = true;
        break;
      }

      if (!done) order.marked_to = fresh[fresh.length - 1].time;
      else order.consumed = true;
    }

    store.orders = store.orders.filter((o) => !o.consumed && !expired.includes(o));

    const relevant = store.positions.filter((p) => p.symbol === display);
    if (!relevant.length) return { closed, filled, expired, marked: 0 };

    for (const position of relevant) {
      const since = position.marked_to || new Date(position.datetime_utc).getTime();
      const fresh = candles.filter((c) => c.time >= since);
      if (!fresh.length) continue;

      const long = position.direction === 'long';
      let settled = false;

      for (const candle of fresh) {
        const perPoint = position.size * position.value_per_point;

        // Excursions in currency, from the extremes of the bar.
        const best = long ? candle.high - position.entry_price : position.entry_price - candle.low;
        const worst = long ? position.entry_price - candle.low : candle.high - position.entry_price;
        position.mfe = Math.max(position.mfe, best * perPoint);
        position.mae = Math.max(position.mae, worst * perPoint);

        // Through the level, not merely touching it.
        const stopHit = long ? candle.low < position.stop_price : candle.high > position.stop_price;
        const targetHit = position.target_price != null &&
          (long ? candle.high > position.target_price : candle.low < position.target_price);

        if (stopHit) {
          // 23b §6 — assume slippage of half a spread past the stop.
          const slip = position.spread * 0.5;
          const fill = long ? position.stop_price - slip : position.stop_price + slip;
          closed.push(settle(store, position, fill, 'stop', new Date(candle.time).toISOString()));
          settled = true;
          break;
        }
        if (targetHit) {
          closed.push(settle(store, position, position.target_price, 'target', new Date(candle.time).toISOString()));
          settled = true;
          break;
        }
      }

      if (!settled) position.marked_to = fresh[fresh.length - 1].time;
    }

    return { closed, filled, expired, marked: relevant.length };
  });
}

/** Close by hand — the model's own decision, or the user's. */
async function close(id, price, reason = 'manual') {
  return transaction((store) => {
    const position = store.positions.find((p) => p.id === id);
    if (!position) return { ok: false, reason: `no open position ${id}` };
    if (!Number.isFinite(price)) return { ok: false, reason: 'no price to close against' };
    return { ok: true, row: settle(store, position, price, reason) };
  });
}

/**
 * Move a stop. Note 22 §11 forbids moving a stop against yourself, so this only
 * accepts a stop that reduces risk — the direction a trailing stop moves.
 */
async function adjust(id, stop) {
  return transaction((store) => {
    const position = store.positions.find((p) => p.id === id);
    if (!position) return { ok: false, reason: `no open position ${id}` };
    if (!Number.isFinite(Number(stop))) return { ok: false, reason: 'no stop price given' };

    const next = Number(stop);
    const better = position.direction === 'long' ? next > position.stop_price : next < position.stop_price;
    if (!better) {
      return {
        ok: false,
        reason:
          `that moves the stop against you (${position.stop_price} → ${next} on a ${position.direction}). ` +
          'A stop only ever moves in the direction that reduces risk.',
      };
    }

    position.stop_price = next;
    position.stop_moved = (position.stop_moved || 0) + 1;
    return { ok: true, position };
  });
}

/* ---------------- metrics ---------------- */

/** Note 23b §8 and note 22 §5–6. All in R, because currency depends on size. */
function metrics(journal, config, balance) {
  const n = journal.length;
  const rs = journal.map((t) => t.r_multiple);
  const wins = rs.filter((r) => r > 0);
  const losses = rs.filter((r) => r < 0);

  const sum = (a) => a.reduce((x, y) => x + y, 0);
  const mean = (a) => (a.length ? sum(a) / a.length : 0);

  // Max drawdown of the cumulative R curve.
  let peak = 0;
  let cumulative = 0;
  let maxDrawdown = 0;
  for (const r of rs) {
    cumulative += r;
    peak = Math.max(peak, cumulative);
    maxDrawdown = Math.min(maxDrawdown, cumulative - peak);
  }

  const grossWin = sum(wins);
  const grossLoss = Math.abs(sum(losses));

  return {
    trades: n,
    balance,
    startingBalance: config.startingBalance,
    returnPct: config.startingBalance
      ? Number((((balance - config.startingBalance) / config.startingBalance) * 100).toFixed(2))
      : 0,
    winRate: n ? Number(((wins.length / n) * 100).toFixed(1)) : null,
    avgWinR: wins.length ? Number(mean(wins).toFixed(2)) : null,
    avgLossR: losses.length ? Number(mean(losses).toFixed(2)) : null,
    expectancyR: n ? Number(mean(rs).toFixed(3)) : null,
    totalR: Number(sum(rs).toFixed(2)),
    profitFactor: grossLoss ? Number((grossWin / grossLoss).toFixed(2)) : null,
    maxDrawdownR: Number(maxDrawdown.toFixed(2)),
    adherence: n
      ? Number(((journal.filter((t) => t.followed_rules).length / n) * 100).toFixed(1))
      : null,
    avgMae: n ? Number(mean(journal.map((t) => t.mae)).toFixed(2)) : null,
    avgMfe: n ? Number(mean(journal.map((t) => t.mfe)).toFixed(2)) : null,
    // 23b §8 — what this sample size actually licenses you to say.
    verdict:
      n < 30
        ? 'Under 30 trades. Nothing can be concluded — this is noise.'
        : n < 100
          ? 'Enough to see whether the process is followed. Not enough for expectancy.'
          : n < 300
            ? 'Rough expectancy estimate, wide confidence interval.'
            : 'Usable expectancy estimate.',
  };
}

/* ---------------- reading ---------------- */

/** Unrealised P&L of open positions at the given prices. */
function unrealised(positions, priceBySymbol) {
  return positions.reduce((sum, p) => {
    const price = priceBySymbol[p.symbol];
    if (!Number.isFinite(price)) return sum;
    const move = p.direction === 'long' ? price - p.entry_price : p.entry_price - price;
    return sum + move * p.size * p.value_per_point;
  }, 0);
}

async function state(priceBySymbol = {}) {
  const store = await load();
  const open = store.positions.map((p) => {
    const price = priceBySymbol[p.symbol];
    const move = Number.isFinite(price)
      ? (p.direction === 'long' ? price - p.entry_price : p.entry_price - price)
      : null;

    return {
      ...p,
      current_price: Number.isFinite(price) ? price : null,
      open_pnl: move === null ? null : Number((move * p.size * p.value_per_point).toFixed(2)),
      open_r: move === null ? null : Number(((move * p.size * p.value_per_point) / p.risk_currency).toFixed(2)),
      mae_r: Number((-p.mae / p.risk_currency).toFixed(2)),
      mfe_r: Number((p.mfe / p.risk_currency).toFixed(2)),
    };
  });

  const float = unrealised(store.positions, priceBySymbol);

  const orders = store.orders.map((o) => {
    const price = priceBySymbol[o.symbol];
    return {
      ...o,
      current_price: Number.isFinite(price) ? price : null,
      // How far price still has to travel to reach this order.
      distance: Number.isFinite(price) ? Number((o.entry - price).toFixed(8)) : null,
      bars_left: Math.max(0, o.expires_bars - o.bars_waited),
    };
  });

  return {
    config: store.config,
    balance: store.balance,
    equity: Number((store.balance + float).toFixed(2)),
    unrealised: Number(float.toFixed(2)),
    openRisk: Number(store.positions.reduce((s, p) => s + p.risk_currency, 0).toFixed(2)),
    pendingRisk: Number(store.orders.reduce((s, o) => s + (o.intended_risk || 0), 0).toFixed(2)),
    openedAt: store.openedAt,
    positions: open,
    orders,
    journal: store.journal.slice(-200).reverse(),
    equityCurve: (store.equity_curve || []).slice(-200),
    metrics: metrics(store.journal, store.config, store.balance),
    archived: store.archives.length,
  };
}

/** The block the model reads its account off. */
function formatAccount(s) {
  const m = s.metrics;
  const lines = [
    `PAPER ACCOUNT — equity $${s.equity} (balance $${s.balance}, unrealised $${s.unrealised})`,
    `Risk per trade: ${(s.config.riskPct * 100).toFixed(2)}% = $${(s.balance * s.config.riskPct).toFixed(2)} per trade. ` +
    `Open risk $${s.openRisk} of $${(s.balance * s.config.maxOpenRiskPct).toFixed(2)} allowed.`,
  ];

  if (s.positions.length) {
    lines.push('', 'OPEN POSITIONS:');
    for (const p of s.positions) {
      lines.push(
        `  [${p.id}] ${p.direction.toUpperCase()} ${p.size} ${p.unit} ${p.symbol} ${p.timeframe} ` +
        `· entry ${p.entry_price} · stop ${p.stop_price}` +
        (p.target_price ? ` · target ${p.target_price} (${p.planned_rr}R)` : ' · no target') +
        (p.open_r !== null ? ` · now ${p.open_r >= 0 ? '+' : ''}${p.open_r}R` : '') +
        ` · MAE ${p.mae_r}R MFE ${p.mfe_r}R · "${p.setup_tag}"`,
      );
    }
  } else {
    lines.push('', 'OPEN POSITIONS: none.');
  }

  if (s.orders.length) {
    lines.push('', 'RESTING ORDERS (not filled yet):');
    for (const o of s.orders) {
      lines.push(
        `  [${o.id}] ${o.side.toUpperCase()} ${o.type.toUpperCase()} ${o.symbol} at ${o.entry} ` +
        `· stop ${o.stop_price}${o.target_price ? ` · target ${o.target_price} (${o.planned_rr}R)` : ''} ` +
        `· expires in ${o.bars_left} bars · "${o.setup_tag}"`,
      );
    }
  }

  lines.push(
    '',
    `RECORD: ${m.trades} closed trades` +
    (m.trades
      ? ` · expectancy ${m.expectancyR >= 0 ? '+' : ''}${m.expectancyR}R · win rate ${m.winRate}% ` +
        `· avg win ${m.avgWinR}R · avg loss ${m.avgLossR}R · profit factor ${m.profitFactor ?? 'n/a'} ` +
        `· max drawdown ${m.maxDrawdownR}R · rule adherence ${m.adherence}%`
      : ' — no trades yet'),
    m.verdict,
  );

  return lines.join('\n');
}

/* ---------------- configuration ---------------- */

async function configure(changes) {
  return transaction((store) => {
    const next = { ...store.config };
    const numeric = [
      'startingBalance', 'riskPct', 'maxOpenRiskPct', 'maxPerSymbolRiskPct',
      'maxOpenPositions', 'dailyLossLimitR', 'minStopAtr', 'commissionPerSide',
    ];

    for (const key of numeric) {
      if (changes[key] === undefined) continue;
      const value = Number(changes[key]);
      if (Number.isFinite(value)) next[key] = value;
    }

    // Changing the starting balance only makes sense before the first trade.
    if (
      changes.startingBalance !== undefined &&
      !store.journal.length &&
      !store.positions.length
    ) {
      store.balance = Number(changes.startingBalance);
    }

    store.config = next;
    return store.config;
  });
}

/**
 * 23b §11 lists resetting the account as a mistake that "removes consequence,
 * the only thing being simulated". So this archives rather than erases — the
 * old journal stays in the file and stays counted in `archived`.
 */
async function restart(reason = '') {
  return transaction((store) => {
    if (!store.journal.length && !store.positions.length) {
      return { ok: false, reason: 'nothing to archive — the account has no history' };
    }

    store.archives.push({
      archivedAt: new Date().toISOString(),
      reason: String(reason).slice(0, 200),
      endingBalance: store.balance,
      trades: store.journal.length,
      journal: store.journal,
    });

    store.journal = [];
    store.positions = [];
    store.orders = [];
    store.balance = store.config.startingBalance;
    store.openedAt = new Date().toISOString();
    return { ok: true, archived: store.archives.length };
  });
}

module.exports = {
  FILE, DEFAULTS,
  open, placeOrder, cancelOrder, close, adjust, mark,
  state, formatAccount, metrics, configure, restart, instrument,
};
