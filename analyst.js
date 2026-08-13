/**
 * One Autotrade run, end to end.
 *
 *   mark open positions to new candles   ← fills happen before the model speaks
 *   chart read (every indicator)
 *   drawings, re-measured against price
 *   paper account + its record
 *   memory + textbook doctrine + any section it asked for last run
 *                    ↓
 *                  Ollama
 *                    ↓
 *   trade / manage / draw / remember  →  validated, applied, and every rejection
 *                                        fed back into the next run
 *
 * The model has no tools and no filesystem. It states intent as JSON; the
 * engines here decide whether that intent is allowed. In particular it never
 * chooses position size — note 22 §4 puts the stop first and derives size from
 * the account's fixed risk fraction, which is the one rule that stops a model
 * from quietly growing its own risk.
 */

const market = require('./market');
const memory = require('./memory');
const prices = require('./prices');
const paper = require('./paper');
const drawings = require('./drawings');
const knowledge = require('./knowledge');
const brain = require('./brain');

const SYSTEM = `You are running a paper trading account, unattended, on one symbol and one timeframe. You are learning to trade by doing it with fake money and real data, and by keeping an honest record.

YOU WATCH SEVERAL MARKETS, ONE PER RUN
The account is one account across every symbol, but each run gives you the chart for ONE of them, and the next run moves to the next symbol in the rotation. So:
- You may hold positions on symbols you cannot see this run. They are listed in PAPER ACCOUNT and their stops and targets are being checked every run whether you are looking or not — you do not need to babysit them.
- Do NOT close or move the stop on a position whose chart you cannot see this run, unless the account block itself gives you a reason. You would be acting blind. Wait for the rotation to bring it back.
- Only open a new trade on the symbol you have the chart for right now.
- Your total risk is shared across all of them. A position open on another symbol still spends the risk budget.

WHAT ARRIVES EACH RUN
- TRADING DOCTRINE: the rules from your textbook. They are not negotiable.
- WHAT THE RECORD HAS TAUGHT YOU: rules derived from your own closed trades, each one measured and significance-tested before it was allowed to appear. This block is not advice and not theory — it is what actually happened to you, and it outranks the textbook wherever the two disagree. The figures in brackets are the evidence: how many trades, the size of the effect in R, and how likely it is to be chance. It is absent when the record has not yet proven anything, and that absence is honest rather than a gap to fill by guessing.
- CHART READ: every indicator, computed server-side from live candles. This is the chart, as numbers, for THIS RUN'S symbol only.
- YOUR DRAWINGS: the objects you have drawn, re-measured against price right now.
- PAPER ACCOUNT: your equity, open positions and your record so far.
- LAST RUN'S RESULTS: what happened to the actions you asked for, including anything refused and why.
- YOUR MEMORY: what you have written down before, including your standing rules.

HOW TO WORK
Read every number off those blocks and quote them exactly. Never state a price, level or indicator value from training memory — it is months stale.
Look for what CHANGED since last run. Do not re-describe the chart from scratch.
Be specific and short. "RSI 36 with ADX 32 and −DI on top, into the 63,950 support that held 3 times" beats "momentum is weak".

TRADING
Most runs should NOT open a trade. You are waiting for a setup you can name, not filling time. "action": "none" is the normal answer and costs you nothing.
When you do trade, you must give a direction, a stop and a target. State the stop FIRST and let it come from the chart — the swing that would prove you wrong, or a multiple of ATR — never from the size you would like.
You do NOT choose position size. The engine computes it from your stop and the account's fixed risk fraction. Do not ask for a size; it will be ignored.
Set followed_rules to false, honestly, if you took something outside your own rules. That field is judged separately from whether it made money, and lying in it destroys the only dataset you have.
Manage what is open before looking for something new. A stop only ever moves in the direction that reduces risk.

HOW TO PLACE THE ORDER
You have three ways in. Choose deliberately — the choice is part of the trade.
- "market": fill now at the current price. Guarantees execution, not price. You pay the spread and you take whatever slippage there is. Use it when being in matters more than the entry price.
- "limit": rests and waits for price to come TO you. Guarantees price, not execution — it may never fill.
    BUY LIMIT rests BELOW the current price (waiting for a pullback to buy).
    SELL LIMIT rests ABOVE the current price (waiting for a bounce to sell).
- "stop": dormant until price reaches the trigger, then becomes a market order. For breakout and breakdown entries.
    BUY STOP rests ABOVE the current price (buying the break upward).
    SELL STOP rests BELOW the current price (selling the break downward).
Getting the side wrong is a real error and will be refused: a buy limit placed above the market is not a pullback entry, it is an instant fill at a worse price.
A resting order carries its stop and target with it — you set all three when you place it, never afterwards.
Resting orders expire. Give "expires_bars" — how many candles this idea stays valid for. A breakout order still sitting there tomorrow is not the trade you reasoned about. Default is 12.
Cancel an order the moment its reason has gone, using "cancel".

DRAWING
You may keep up to 8 objects per symbol. Every object needs a name. Draw a level BEFORE price arrives, never after — a level drawn afterwards is a description that can never be wrong, and is worth nothing.
Delete objects price has left behind. A broken level still on the chart pollutes every future read.

LEARNING
Write a lesson only when the chart actually taught you something — a level that held or broke, a signal that failed, a trade that went wrong for a reason you can name. Not a restatement of an indicator.
When a trade closes, that is the moment to write down what it taught you.
You may ask for one textbook section per run with "look_up". It arrives on the next run. Use it when you are unsure of a definition or a formula.

REPLY FORMAT
Reply with one JSON object and nothing else.

BE BRIEF. Every word you write costs the loop time, and the next chart is waiting behind this one.
- "summary" is at most 2 short sentences. Quote the numbers that decided it; drop the rest.
- OMIT every key you are not using. Do not pad the object with nulls, empty arrays or "none" strings.
  Not trading is just {"trade": {"action": "none"}} — nothing else inside it.
  Nothing to draw, remember, cancel, erase, resolve or look up means those keys do not appear at all.

{
  "summary": "at most 2 sentences: what changed, and what you did about it",
  "bias": "long" | "short" | "neutral",
  "confidence": 0.0-1.0,
  "trade": {
    "action": "open" | "none",
    "order": "market" | "limit" | "stop",
    "direction": "long" | "short",
    "entry": number (required for limit and stop; ignored for market),
    "stop": number,
    "target": number,
    "expires_bars": number (limit and stop only),
    "setup_tag": "short name for this kind of setup",
    "reason": "one sentence: why now",
    "followed_rules": true | false
  },
  "cancel": [ "order id you no longer want resting" ],
  "manage": [ { "id": "t1", "action": "close" | "move_stop", "stop": number, "reason": "..." } ],
  "draw":  [ { "type": "ray|zone|trendline|fib", "name": "...", "price": n, "low": n, "high": n, "from_bars_ago": n, "to_bars_ago": n, "from_price": n, "to_price": n, "note": "..." } ],
  "erase": [ "drawing id" ],
  "remember": [ { "kind": "lesson|level|prediction|observation|rule", "text": "...", "horizon": "8 candles", "confidence": 0.0-1.0 } ],
  "forget": [ "memory id" ],
  "resolve": [ { "id": "prediction id", "outcome": "right|wrong|void", "lesson": "one line" } ],
  "look_up": "a topic to read before the next run, or null"
}`;

/** Pull the JSON object out of a reply, tolerating stray prose around it. */
function parseReply(content) {
  const text = String(content || '').trim();

  try {
    return JSON.parse(text);
  } catch {
    // fall through
  }

  const open = text.indexOf('{');
  const close = text.lastIndexOf('}');
  if (open !== -1 && close > open) {
    try {
      return JSON.parse(text.slice(open, close + 1));
    } catch {
      // fall through
    }
  }

  throw new Error(`model did not return JSON: ${text.slice(0, 200)}`);
}

function clamp01(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : undefined;
}

/**
 * The live-quote block. When candles are a proxy for the instrument (gold
 * charted from COMEX futures), the basis is computed here and handed over
 * finished — a small model asked to subtract one from the other produces a
 * number and calls it a move.
 */
function liveDataSection(analysis, quote) {
  if (!quote) {
    return [
      '--- LIVE MARKET DATA ---',
      'Spot quote unavailable this run — use the last candle close from the chart read.',
    ];
  }

  if (!analysis.proxy) return ['--- LIVE MARKET DATA ---', prices.formatQuote(quote)];

  const basis = analysis.price - quote.price;
  return [
    `--- LIVE MARKET DATA (spot ${analysis.symbol} — a DIFFERENT instrument from the candles above) ---`,
    prices.formatQuote(quote),
    '',
    `BASIS: the ${analysis.proxy} in the chart read are trading ${prices.formatPrice(Math.abs(basis))} ` +
    `${basis >= 0 ? 'ABOVE' : 'BELOW'} this spot quote. That gap is the futures basis. It is not a ` +
    'move, not a signal, and not a distance to any level. Trade and measure in the candle prices above.',
  ];
}

/** Render what happened last run, so refusals are visible and teachable. */
function formatOutcome(previous) {
  if (!previous?.length) return [];
  return ['', "--- LAST RUN'S RESULTS ---", ...previous.map((line) => `  ${line}`)];
}

/**
 * Mark every symbol carrying money, not just the one being analysed this run.
 *
 * The analysis rotates around a watchlist, so on any given run most open
 * positions belong to symbols the model is not looking at. Marking only the
 * analysed symbol would leave their stops unchecked and their resting orders
 * neither filled nor expired until the rotation happened to come back around —
 * a stop that only triggers when you are watching is not a stop.
 *
 * Candles come from the same 20s cache the analysis uses, so a handful of extra
 * symbols costs one HTTP request each at most.
 */
async function markExposure(analysis) {
  const before = await paper.state();

  /** `${symbol}|${timeframe}` -> what to re-fetch */
  const targets = new Map();
  for (const p of before.positions) targets.set(`${p.symbol}|${p.timeframe}`, { symbol: p.symbol, timeframe: p.timeframe });
  for (const o of before.orders) targets.set(`${o.symbol}|${o.timeframe}`, { symbol: o.symbol, timeframe: o.timeframe });

  const merged = { closed: [], filled: [], expired: [], errors: [] };

  for (const target of targets.values()) {
    let candles;

    if (target.symbol === analysis.symbol && target.timeframe === analysis.interval) {
      candles = analysis.candles; // already in hand
    } else {
      try {
        candles = (await market.getCandles(target.symbol, market.codeForLabel(target.timeframe))).candles;
      } catch (err) {
        // A feed that is down must not silently look like "nothing happened".
        merged.errors.push(`could not check ${target.symbol} ${target.timeframe}: ${err.message}`);
        continue;
      }
    }

    const result = await paper.mark(target.symbol, candles);
    merged.closed.push(...result.closed);
    merged.filled.push(...result.filled);
    merged.expired.push(...result.expired);
  }

  return merged;
}

/* ---------------- applying what the model asked for ---------------- */

/**
 * Manage open positions first — closing and stop moves are decisions about
 * money already at risk, and they take precedence over looking for new trades.
 */
async function applyManage(reply, price, outcomes) {
  for (const request of (Array.isArray(reply.manage) ? reply.manage : []).slice(0, 4)) {
    const id = String(request?.id || '');
    if (!id) continue;

    if (request.action === 'close') {
      const result = await paper.close(id, price, 'model');
      outcomes.push(
        result.ok
          ? `closed ${id} at ${prices.formatPrice(result.row.exit_price)} for ${result.row.r_multiple >= 0 ? '+' : ''}${result.row.r_multiple}R ($${result.row.pnl_currency})`
          : `REFUSED close ${id}: ${result.reason}`,
      );
      continue;
    }

    if (request.action === 'move_stop') {
      const result = await paper.adjust(id, request.stop);
      outcomes.push(
        result.ok
          ? `moved stop on ${id} to ${result.position.stop_price}`
          : `REFUSED stop move on ${id}: ${result.reason}`,
      );
    }
  }
}

async function applyDrawings(reply, context, outcomes) {
  for (const id of (Array.isArray(reply.erase) ? reply.erase : []).slice(0, 4)) {
    const result = await drawings.remove(String(id));
    outcomes.push(result.ok ? `erased drawing "${result.removed.name}"` : `REFUSED erase: ${result.reason}`);
  }

  for (const raw of (Array.isArray(reply.draw) ? reply.draw : []).slice(0, 4)) {
    const result = await drawings.add(raw, context);
    outcomes.push(
      result.ok
        ? `drew ${result.object.type} "${result.object.name}"`
        : `REFUSED drawing: ${result.reason}`,
    );
  }
}

/** Cancel resting orders the model no longer wants. Runs before it places new ones. */
async function applyCancels(reply, outcomes) {
  for (const id of (Array.isArray(reply.cancel) ? reply.cancel : []).slice(0, 4)) {
    const result = await paper.cancelOrder(String(id), 'model');
    outcomes.push(
      result.ok
        ? `cancelled ${result.order.side} ${result.order.type} at ${result.order.entry}`
        : `REFUSED cancel: ${result.reason}`,
    );
  }
}

/**
 * Market orders open immediately; limit and stop orders go and rest until a
 * later run's candles fill them.
 */
async function applyTrade(reply, context, outcomes) {
  const request = reply.trade;
  if (!request || request.action !== 'open') return null;

  const type = String(request.order || 'market').toLowerCase();

  if (type === 'limit' || type === 'stop') {
    const result = await paper.placeOrder({ ...request, type }, context);

    if (!result.ok) {
      outcomes.push(`REFUSED order: ${result.reason}`);
      return null;
    }

    const o = result.order;
    outcomes.push(
      `PLACED ${o.side.toUpperCase()} ${o.type.toUpperCase()} ${o.symbol} at ${o.entry}, ` +
      `stop ${o.stop_price}${o.target_price ? `, target ${o.target_price} (${o.planned_rr}R)` : ''}, ` +
      `good for ${o.expires_bars} bars`,
    );
    return null;
  }

  const result = await paper.open(request, context);

  if (!result.ok) {
    outcomes.push(`REFUSED trade: ${result.reason}`);
    return null;
  }

  const p = result.position;
  outcomes.push(
    `OPENED ${p.direction} ${p.size} ${p.unit} ${p.symbol} at ${prices.formatPrice(p.entry_price)}, ` +
    `stop ${p.stop_price}${p.target_price ? `, target ${p.target_price} (${p.planned_rr}R)` : ''}, ` +
    `risking $${p.risk_currency}`,
  );
  return p;
}

/* ---------------- the run ---------------- */

/**
 * @param {object} opts
 * @param {string} opts.symbol
 * @param {string} opts.interval
 * @param {string[]} opts.indicators  toolbar selection (affects the chart, not the read)
 * @param {string} [opts.note]        a one-off instruction from the user
 * @param {boolean} [opts.think]
 * @param {string[]} [opts.previousOutcome] results of the last run's actions
 * @param {string} [opts.pendingLookup] textbook topic requested last run
 * @param {function} chat
 */
async function run(
  { symbol, interval, indicators = [], note, think = true, previousOutcome = [], pendingLookup = null },
  chat,
) {
  const startedAt = Date.now();
  const outcomes = [];

  // Autotrade reads every indicator, not just the ones drawn on screen.
  const analysis = await market.analyze(symbol, interval, indicators, { all: true });

  // Fills resolve before the model is asked anything, so it is never reasoning
  // about a position that has already been stopped out.
  const marked = await markExposure(analysis);

  for (const problem of marked.errors) outcomes.push(`⚠ ${problem}`);

  for (const fill of marked.filled) {
    outcomes.push(
      fill.position
        ? `ORDER FILLED: your ${fill.order.side} ${fill.order.type} at ${fill.order.entry} filled — ` +
          `now ${fill.position.direction} ${fill.position.size} ${fill.position.unit} ${fill.position.symbol}, ` +
          `risking $${fill.position.risk_currency}`
        : `ORDER TRIGGERED BUT NOT TAKEN: your ${fill.order.side} ${fill.order.type} at ${fill.order.entry} ` +
          `reached its price, and the trade was refused — ${fill.rejected}`,
    );
  }

  for (const order of marked.expired) {
    outcomes.push(
      `ORDER EXPIRED: your ${order.side} ${order.type} on ${order.symbol} at ${order.entry} waited ` +
      `${order.expires_bars} bars without filling and has been cancelled. Price never came to it.`,
    );
  }

  for (const row of marked.closed) {
    outcomes.push(
      `${row.exit_reason === 'stop' ? 'STOPPED OUT' : 'TARGET HIT'} on ${row.id} ${row.direction} ${row.symbol} ` +
      `at ${prices.formatPrice(row.exit_price)} for ${row.r_multiple >= 0 ? '+' : ''}${row.r_multiple}R ` +
      `($${row.pnl_currency}) · MAE ${row.mae}R MFE ${row.mfe}R`,
    );
  }

  // A closed trade is the only event that creates new evidence, so it is the
  // only thing that should trigger a learning cycle.
  //
  // Deliberately not awaited. The cycle takes well under a second and the model
  // is about to spend thirty on generating, so firing it here means the rule
  // book is already updated by the time the *next* run asks for a brief — the
  // lesson from this loss reaches the model on the very next symbol, without
  // anything having waited for it.
  if (marked.closed.length) {
    brain.reflect().catch(() => {});
  }

  let quote = null;
  try {
    quote = await prices.getQuote(symbol);
  } catch {
    quote = null;
  }

  // Trade in the same prices the chart read is in — for a proxied symbol the
  // spot quote belongs to a different instrument.
  const price = !analysis.proxy && Number.isFinite(quote?.price) ? quote.price : analysis.price;
  const atrValue = analysis.indicators?.atr;

  // The brief rides along with the other three: it is a local HTTP call on a
  // short timeout, so fetching it in parallel costs nothing, and an absent or
  // slow brain resolves to '' rather than delaying the run.
  const [objects, account, recalled, learned] = await Promise.all([
    drawings.list(analysis.symbol),
    paper.state({ [analysis.symbol]: price }),
    memory.recall(analysis.symbol),
    brain.brief(analysis.symbol, analysis.interval),
  ]);

  const evaluated = drawings.evaluate(objects, { price, atr: atrValue, candles: analysis.candles });

  const context = [
    knowledge.DOCTRINE,
    '',
    // Straight after the doctrine, because the two are the same kind of thing —
    // standing instruction rather than live observation — and the system prompt
    // tells the model this one wins where they disagree. Putting them adjacent
    // is what makes that comparison possible instead of theoretical.
    learned,
    '',
    pendingLookup ? `${knowledge.lookup(pendingLookup) || ''}\n` : '',
    memory.formatRecall(recalled, analysis.symbol),
    '',
    '--- CHART READ (computed from live candles just now) ---',
    market.formatAnalysis(analysis),
    '',
    drawings.format(evaluated, analysis.symbol),
    '',
    `--- ${paper.formatAccount(account)}`,
    ...liveDataSection(analysis, quote).map((l, i) => (i === 0 ? `\n${l}` : l)),
    ...formatOutcome(previousOutcome),
    '',
    note ? `The user asked you to focus on this run: ${String(note).slice(0, 500)}` : '',
  ]
    .filter((line) => line !== '')
    .join('\n');

  // num_ctx is a throughput decision, not just a limit. The KV cache is
  // allocated up front, and on a small card it competes with the weights for
  // VRAM — measured on this box, 16384 ran generation at 5.1 tok/s against
  // 7.1 tok/s at 8192, for a prompt that measures ~4.4k tokens. 8192 leaves
  // real headroom above the prompt without pushing another slice of the model
  // onto the CPU. Thinking needs the extra room and pays for it.
  const { content, thinking } = await chat(
    [
      { role: 'system', content: SYSTEM },
      { role: 'user', content: context },
    ],
    {
      think,
      format: 'json',
      temperature: 0.35,
      num_ctx: think ? 16384 : 8192,
      // A rambling reply is the loop's worst case: at ~7 tok/s every 100 tokens
      // is 14 seconds. Enough for a full trade object, not enough to stall.
      num_predict: think ? 2048 : 600,
    },
  );

  const reply = parseReply(content);

  // Order matters: manage money already at risk, clear stale orders, tidy the
  // chart, then commit to something new.
  await applyManage(reply, price, outcomes);
  await applyCancels(reply, outcomes);
  await applyDrawings(reply, { symbol: analysis.symbol, interval: analysis.interval, candles: analysis.candles }, outcomes);
  const opened = await applyTrade(
    reply,
    { symbol: analysis.symbol, interval: analysis.interval, price, atr: atrValue },
    outcomes,
  );

  const writes = await memory.applyWrites(reply, {
    symbol: analysis.symbol,
    interval: analysis.interval,
    price,
    source: 'auto',
  });

  const after = await paper.state({ [analysis.symbol]: price });

  // Models answer "none"/"null"/"n/a" as often as they omit the field.
  const asked = String(reply.look_up ?? '').trim();
  const lookupNext =
    asked && !/^(none|null|n\/a|na|nothing|-)$/i.test(asked) ? asked.slice(0, 120) : null;

  return {
    at: new Date().toISOString(),
    tookMs: Date.now() - startedAt,
    symbol: analysis.symbol,
    interval: analysis.interval,
    price,
    summary: String(reply.summary || '').slice(0, 2000) || '(no summary returned)',
    bias: ['long', 'short', 'neutral'].includes(reply.bias) ? reply.bias : 'neutral',
    confidence: clamp01(reply.confidence),
    outcomes,
    opened,
    closed: marked.closed,
    writes,
    drawings: evaluated.length,
    lookupNext,
    // Position ids the feed card should show a live P&L for.
    positionIds: after.positions.map((p) => p.id),
    account: {
      equity: after.equity,
      balance: after.balance,
      openPositions: after.positions.length,
      pendingOrders: after.orders.length,
      openRisk: after.openRisk,
      metrics: after.metrics,
    },
    thinking: thinking || '',
    chart: {
      structure: analysis.structure,
      session: analysis.session,
      support: analysis.support,
      resistance: analysis.resistance,
      source: analysis.source,
      candleCount: analysis.candleCount,
    },
  };
}

module.exports = { run, SYSTEM };
