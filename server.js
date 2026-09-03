/**
 * Static file server + proxy to the local Ollama instance.
 * Run: npm start   (or: node server.js)
 *
 * The proxy exists so the browser only ever talks to this origin — no CORS
 * configuration on Ollama needed.
 */

const http = require('http');
const fs = require('fs');
const path = require('path');
const prices = require('./server/prices');
const market = require('./server/market');
const memory = require('./server/memory');
const session = require('./server/session');
const paper = require('./server/paper');
const drawings = require('./server/drawings');
const knowledge = require('./server/knowledge');
const strategies = require('./server/strategies');
const forexfactory = require('./server/forexfactory');
const newswire = require('./server/newswire');
const econcalendar = require('./server/econcalendar');
const newsbias = require('./server/newsbias');
const dialdeck = require('./public/js/dialdeck');
const brain = require('./server/brain');

const PORT = process.env.PORT || 3000;
const OLLAMA = process.env.OLLAMA_HOST || 'http://127.0.0.1:11434';
const ROOT = __dirname;

// Everything the browser is allowed to fetch lives here, and nothing else does.
const PUBLIC = path.join(__dirname, 'public');

/** Preferred model; falls back to any installed qwen, then to the first model. */
const PREFERRED_MODEL = process.env.QWEN_MODEL || 'qwen3:4b';

/** How long Ollama holds the model in memory between calls. */
const KEEP_ALIVE = process.env.OLLAMA_KEEP_ALIVE || '30m';

/**
 * Ceiling on a single interactive reply.
 *
 * Only the chat path uses this. A truncated sentence is a cosmetic problem;
 * a truncated JSON object is a parse failure, so Auto mode keeps whatever
 * `num_predict` its caller chose and is never capped from here.
 */
const MAX_REPLY_TOKENS = Number(process.env.QWEN_MAX_REPLY_TOKENS) || 2048;

/** Default context window size passed to Ollama (caps VRAM/RAM allocation). */
const DEFAULT_NUM_CTX = Number(process.env.QWEN_NUM_CTX) || 2048;

/**
 * One model call at a time, in the order they arrived.
 *
 * Ollama serialises per model, but a second request issued while the first is
 * still generating does not wait politely — it can sit for minutes before its
 * first chunk arrives, which is indistinguishable from a hang to whoever is
 * waiting on it. Holding the calls here means Ollama never sees two at once,
 * so the second caller waits exactly as long as the first call takes and no
 * longer.
 */
let modelQueue = Promise.resolve();
function withModel(fn) {
  const run = modelQueue.then(fn, fn);
  // A rejected call must not poison the chain for everyone behind it.
  modelQueue = run.then(
    () => {},
    () => {},
  );
  return run;
}

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
};

/** Resolve which installed model to use, cached after the first lookup. */
let cachedModel = null;
async function resolveModel() {
  if (cachedModel) return cachedModel;

  const res = await fetch(`${OLLAMA}/api/tags`);
  if (!res.ok) throw new Error(`ollama /api/tags returned ${res.status}`);

  const names = (await res.json()).models.map((m) => m.name);
  if (!names.length) throw new Error('no models installed in ollama');

  cachedModel =
    names.find((n) => n === PREFERRED_MODEL) ||
    names.find((n) => n.startsWith(PREFERRED_MODEL)) ||
    names.find((n) => n.toLowerCase().includes('qwen')) ||
    names[0];

  return cachedModel;
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let data = '';
    req.on('data', (c) => {
      data += c;
      if (data.length > 5e6) reject(new Error('request body too large'));
    });
    req.on('end', () => resolve(data));
    req.on('error', reject);
  });
}

function sendJson(res, code, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(body);
}

/**
 * Look up whatever the last user message is asking about and return it as a
 * system message to slot in ahead of that turn.
 *
 * The model has no tools and no network — it can only report a number if the
 * number is already in its context, so the lookup happens here. The symbol
 * the chart is currently showing is always included, which is what makes
 * "what's this at?" work without naming anything.
 *
 * @returns {Promise<object|null>} a system message, or null if nothing was asked
 */
async function liveDataMessage(messages, chartSymbol) {
  const lastUser = [...messages].reverse().find((m) => m.role === 'user');
  if (!lastUser || !prices.wantsMarketData(lastUser.content)) return null;

  const wanted = [chartSymbol, ...prices.symbolsInText(lastUser.content)];
  const quotes = await prices.getQuotes(wanted);
  if (!quotes.length) return null;

  const lines = quotes.map((q) => `- ${prices.formatQuote(q)}`).join('\n');

  return {
    role: 'system',
    content:
      `LIVE MARKET DATA — fetched just now (${new Date().toISOString().replace(/\.\d{3}Z$/, 'Z')}), ` +
      `chart is showing ${chartSymbol || 'nothing'}:\n${lines}\n\n` +
      'These figures are current. Quote them exactly as written — do not round away ' +
      'significant digits, adjust them, or substitute a price you remember from training. ' +
      'Anything marked unavailable, say you could not fetch. If the user asks about a ' +
      'symbol that is not listed above, say you need it on the chart or named explicitly.',
  };
}

/** POST /api/chat — stream a chat completion straight through from Ollama. */
async function handleChat(req, res) {
  const { messages, symbol } = JSON.parse(await readBody(req));
  if (!Array.isArray(messages)) {
    sendJson(res, 400, { error: 'messages must be an array' });
    return;
  }

  const model = await resolveModel();

  // Quotes go in immediately before the latest user turn, so they are the
  // freshest thing in context when the model answers.
  let outgoing = messages;
  try {
    const live = await liveDataMessage(messages, symbol);
    if (live) {
      const at = messages.map((m) => m.role).lastIndexOf('user');
      outgoing = [...messages.slice(0, at), live, ...messages.slice(at)];
    }
  } catch (err) {
    // A dead price feed should never take the chat down with it.
    console.error('price lookup failed:', err.message);
  }

  // The gate is held for the whole stream rather than just the request: the
  // model is still working while chunks are arriving, so releasing at headers
  // would let the next caller start generating on top of this one.
  await withModel(async () => {
    const upstream = await fetch(`${OLLAMA}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        model,
        messages: outgoing,
        stream: true,
        // Auto mode has always sent this and the chat box never did, so the
        // one path a person actually waits on was the one path paying to
        // reload the model on every turn.
        keep_alive: KEEP_ALIVE,
        options: {
          num_predict: MAX_REPLY_TOKENS,
          num_ctx: DEFAULT_NUM_CTX,
        },
      }),
    });

    if (!upstream.ok) {
      cachedModel = null;
      sendJson(res, 502, { error: `ollama returned ${upstream.status}` });
      return;
    }

    res.writeHead(200, {
      'Content-Type': 'application/x-ndjson; charset=utf-8',
      'Cache-Control': 'no-cache',
      'X-Accel-Buffering': 'no',
    });

    // Stop generating if the browser navigates away or closes the tab.
    const abort = () => upstream.body.cancel().catch(() => {});
    res.on('close', abort);

    for await (const chunk of upstream.body) {
      if (res.writableEnded) break;
      res.write(chunk);
    }
    res.end();
  });
}

/**
 * One non-streaming turn against Ollama, used by Auto mode.
 *
 * Auto mode wants a whole JSON object, not tokens — there is nothing to render
 * progressively and a half-received object cannot be parsed. `format: 'json'`
 * constrains the reply so it comes back parseable instead of wrapped in prose.
 *
 * `keep_alive` is the single cheapest speed win in the loop: without it Ollama
 * evicts the model between cycles and pays ~7s reloading it on the next one.
 */
async function ollamaChat(messages, options = {}) {
  return withModel(() => ollamaChatDirect(messages, options));
}

async function ollamaChatDirect(
  messages,
  { think = true, format, temperature, num_ctx, num_predict } = {},
) {
  const model = await resolveModel();
  const res = await fetch(`${OLLAMA}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model,
      messages,
      stream: false,
      think,
      keep_alive: KEEP_ALIVE,
      ...(format ? { format } : {}),
      options: {
        ...(Number.isFinite(temperature) ? { temperature } : {}),
        num_ctx: Number.isFinite(num_ctx) ? num_ctx : DEFAULT_NUM_CTX,
        ...(Number.isFinite(num_predict) ? { num_predict } : {}),
      },
    }),
  });

  if (!res.ok) {
    cachedModel = null;
    throw new Error(`ollama returned ${res.status}: ${(await res.text()).slice(0, 200)}`);
  }

  const body = await res.json();
  if (body.error) {
    cachedModel = null;
    throw new Error(body.error);
  }
  return { content: body?.message?.content ?? '', thinking: body?.message?.thinking ?? '' };
}

/** Comma-separated query param -> trimmed array. */
function listParam(url, name) {
  return (url.searchParams.get(name) || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

/**
 * /api/autotrade — arm, disarm, retune and poll the Autotrade session.
 *
 * There is deliberately no endpoint that runs the model once. Qwen is reachable
 * only through an armed session, so "asleep unless Autotrade is on" is a
 * property of the server, not a rule the browser is trusted to follow.
 */
async function handleAutotrade(req, res, url) {
  if (req.method === 'GET') {
    sendJson(res, 200, session.status(Number(url.searchParams.get('since')) || 0));
    return;
  }

  if (req.method !== 'POST') {
    sendJson(res, 405, { error: `${req.method} not allowed on /api/autotrade` });
    return;
  }

  const body = JSON.parse((await readBody(req)) || '{}');

  try {
    if (body.action === 'start') {
      sendJson(res, 200, session.start(body));
      return;
    }
    if (body.action === 'stop') {
      sendJson(res, 200, session.stop());
      return;
    }
    if (body.action === 'update') {
      sendJson(res, 200, session.update(body));
      return;
    }
    sendJson(res, 400, { error: 'action must be start, stop or update' });
  } catch (err) {
    sendJson(res, 409, { error: err.message });
  }
}

/** /api/memory — the model's file, exposed for the UI to read and edit. */
async function handleMemory(req, res, url) {
  if (req.method === 'GET') {
    const store = await memory.all();
    sendJson(res, 200, {
      file: path.basename(memory.FILE),
      updated: store.updated,
      created: store.created,
      count: store.entries.length,
      kinds: memory.KINDS,
      entries: await memory.list({
        symbol: url.searchParams.get('symbol') || undefined,
        kind: url.searchParams.get('kind') || undefined,
        limit: Number(url.searchParams.get('limit')) || 200,
      }),
    });
    return;
  }

  if (req.method === 'POST') {
    const body = JSON.parse((await readBody(req)) || '{}');
    const entry = await memory.add(body, {
      symbol: body.symbol,
      interval: body.interval,
      price: Number(body.price),
    });

    if (!entry) {
      sendJson(res, 400, { error: 'entry needs a text of at least 4 characters' });
      return;
    }
    sendJson(res, 201, { entry });
    return;
  }

  if (req.method === 'DELETE') {
    const id = url.searchParams.get('id');

    if (id) {
      const removed = await memory.remove(id);
      sendJson(res, removed ? 200 : 404, removed ? { removed } : { error: `no entry ${id}` });
      return;
    }

    // No id — wipe everything except the standing rules.
    sendJson(res, 200, await memory.clear({ keepRules: url.searchParams.get('rules') !== 'false' }));
    return;
  }

  sendJson(res, 405, { error: `${req.method} not allowed on /api/memory` });
}

/**
 * /api/paper — the paper account. Read it, retune it, close a position by hand,
 * or archive the run and start again.
 */
async function handlePaper(req, res, url) {
  if (req.method === 'GET') {
    // Open positions need a live price each to show unrealised P&L.
    const openSymbols = [...new Set((await paper.state()).positions.map((p) => p.symbol))];
    const priceBySymbol = {};

    if (openSymbols.length) {
      for (const quote of await prices.getQuotes(openSymbols)) {
        if (!quote.error) priceBySymbol[quote.symbol] = quote.price;
      }
    }

    sendJson(res, 200, await paper.state(priceBySymbol));
    return;
  }

  if (req.method !== 'POST') {
    sendJson(res, 405, { error: `${req.method} not allowed on /api/paper` });
    return;
  }

  const body = JSON.parse((await readBody(req)) || '{}');

  if (body.action === 'config') {
    sendJson(res, 200, { config: await paper.configure(body) });
    return;
  }

  if (body.action === 'close') {
    let price = Number(body.price);
    if (!Number.isFinite(price)) {
      const position = (await paper.state()).positions.find((p) => p.id === body.id);
      if (!position) {
        sendJson(res, 404, { error: `no open position ${body.id}` });
        return;
      }
      price = (await prices.getQuote(position.symbol)).price;
    }

    const result = await paper.close(body.id, price, 'user');
    sendJson(res, result.ok ? 200 : 400, result);
    return;
  }

  if (body.action === 'cancel') {
    const result = await paper.cancelOrder(body.id, 'user');
    sendJson(res, result.ok ? 200 : 404, result);
    return;
  }

  if (body.action === 'restart') {
    // 23b §11 calls resetting a mistake, so this archives rather than erases.
    sendJson(res, 200, await paper.restart(body.reason));
    return;
  }

  sendJson(res, 400, { error: 'action must be config, close, cancel or restart' });
}

/** /api/drawings — Qwen's chart objects, readable and deletable from the UI. */
async function handleDrawings(req, res, url) {
  if (req.method === 'GET') {
    const symbol = url.searchParams.get('symbol');
    const objects = await drawings.list(symbol || undefined);

    // Measured against price so the panel shows the same thing the model sees.
    let evaluated = [];
    if (symbol && objects.length) {
      try {
        const analysis = await market.analyze(symbol, url.searchParams.get('interval') || '15', [], {
          all: true,
        });
        evaluated = drawings.evaluate(objects, {
          price: analysis.price,
          atr: analysis.indicators.atr,
          candles: analysis.candles,
        });
      } catch {
        evaluated = [];
      }
    }

    sendJson(res, 200, {
      max: drawings.MAX_PER_SYMBOL,
      objects,
      evaluated,
      // The same block the model is handed, so a caller putting it in a prompt
      // and the panel showing it to a person cannot drift apart.
      text: symbol ? drawings.format(evaluated, prices.route(symbol).display) : '',
    });
    return;
  }

  if (req.method === 'DELETE') {
    const result = await drawings.remove(url.searchParams.get('id') || '');
    sendJson(res, result.ok ? 200 : 404, result);
    return;
  }

  // POST — apply what a model asked to draw or erase.
  //
  // Autotrade has always had this path through `analyst.js`; this is the same
  // one lifted out so a mode that is not Autotrade can use it. The validation
  // is `drawings.add`'s and nothing is bypassed: the eight-object cap, the
  // named-object rule and the birth-bar rule are enforced here exactly as they
  // are there, because they are enforced in the module rather than in the
  // caller. Every refusal comes back with its reason, and the caller is
  // expected to show it rather than swallow it — a model that thinks it drew
  // something it did not will talk about a level that is not on the chart.
  if (req.method === 'POST') {
    const body = JSON.parse((await readBody(req)) || '{}');
    const symbol = body.symbol;
    if (!symbol) {
      sendJson(res, 400, { error: 'pass a symbol' });
      return;
    }

    const interval = body.interval || '15';
    const outcomes = [];

    for (const id of (Array.isArray(body.erase) ? body.erase : []).slice(0, 4)) {
      const result = await drawings.remove(String(id));
      outcomes.push({
        ok: result.ok,
        text: result.ok ? `erased "${result.removed.name}"` : `REFUSED erase: ${result.reason}`,
      });
    }

    const wanted = (Array.isArray(body.draw) ? body.draw : []).slice(0, 4);
    if (wanted.length) {
      // Candles are needed to turn "3 bars ago" into an instant, and they come
      // from the same place the chart and the dials read.
      const data = await market.getCandles(symbol, interval);
      const context = { symbol: data.symbol, interval: data.interval, candles: data.candles };

      for (const raw of wanted) {
        const result = await drawings.add(raw, context);
        outcomes.push({
          ok: result.ok,
          text: result.ok
            ? `drew ${result.object.type} "${result.object.name}"`
            : `REFUSED drawing: ${result.reason}`,
        });
      }
    }

    const objects = await drawings.list(symbol);
    sendJson(res, 200, { outcomes, objects, max: drawings.MAX_PER_SYMBOL });
    return;
  }

  sendJson(res, 405, { error: `${req.method} not allowed on /api/drawings` });
}

function serveStatic(req, res, urlPath) {
  let filePath = path.join(PUBLIC, urlPath === '/' ? 'index.html' : urlPath);

  // Never serve anything outside public/.
  //
  // This used to root at the project directory, which made every file in the
  // repository reachable over HTTP: `curl localhost:3000/.env` returned the
  // MongoDB credentials with a 200, and so did paper-account.json and every
  // server-side module. Rooting at public/ means those files are not merely
  // unlinked, they are outside the tree this function can name at all.
  //
  // The prefix test needs the separator. Without it a sibling directory named
  // `zenin2-backup` also starts with `zenin2`, and would pass.
  if (filePath !== PUBLIC && !filePath.startsWith(PUBLIC + path.sep)) {
    res.writeHead(403).end('Forbidden');
    return;
  }

  fs.stat(filePath, (err, stat) => {
    if (!err && stat.isDirectory()) filePath = path.join(filePath, 'index.html');

    fs.readFile(filePath, (readErr, data) => {
      if (readErr) {
        res.writeHead(404, { 'Content-Type': 'text/plain' }).end('404 Not Found');
        return;
      }
      res.writeHead(200, {
        'Content-Type': MIME[path.extname(filePath).toLowerCase()] || 'application/octet-stream',
        'Cache-Control': 'no-cache',
      });
      res.end(data);
    });
  });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);
  const urlPath = decodeURIComponent(url.pathname);

  try {
    if (urlPath === '/api/chat' && req.method === 'POST') {
      await handleChat(req, res);
      return;
    }

    if (urlPath === '/api/model') {
      sendJson(res, 200, { model: await resolveModel() });
      return;
    }

    if (urlPath === '/api/autotrade') {
      await handleAutotrade(req, res, url);
      return;
    }

    if (urlPath === '/api/memory') {
      await handleMemory(req, res, url);
      return;
    }

    if (urlPath === '/api/paper') {
      await handlePaper(req, res, url);
      return;
    }

    if (urlPath === '/api/drawings') {
      await handleDrawings(req, res, url);
      return;
    }

    // GET /api/knowledge?q=… — search the training corpus. Same index the
    // model's own "look_up" goes through.
    if (urlPath === '/api/knowledge') {
      const q = url.searchParams.get('q');
      sendJson(res, 200, {
        ...knowledge.status(),
        results: q ? knowledge.search(q, Number(url.searchParams.get('limit')) || 3) : [],
      });
      return;
    }

    // GET /api/news — everything News mode renders, in one request.
    //
    // Two upstreams with different failure modes are folded together here: the
    // RSS wire, and Forex Factory. Its calendar is a published feed and is
    // reliable; its news page is behind a bot wall and often is not. Merging
    // them in the server rather than the browser means the page makes one call
    // and never has to know which half was unavailable — a source that failed
    // simply contributes nothing, and says so in `errors`.
    //
    // Both modules cache upstream, so polling this route costs a JSON encode
    // rather than six outbound fetches.
    if (urlPath === '/api/news') {
      const [wire, ff] = await Promise.all([newswire.wire(), forexfactory.all()]);

      // Forex Factory stories are reshaped into wire items so the stream is one
      // list. Their originating outlet ("think.ing.com") becomes the section,
      // which is the same slot a publisher's own feed name occupies.
      const ffItems = ff.stories.map((s) => ({
        title: s.title,
        preview: s.preview,
        at: s.at,
        url: s.url,
        image: s.image,
        source: 'Forex Factory',
        section: s.source,
        feed: 'forexfactory',
        impact: s.impact,
        comments: s.comments,
      }));

      const items = [...wire.items, ...ffItems].sort((a, b) => (b.at || '').localeCompare(a.at || ''));

      sendJson(res, 200, {
        items,
        calendar: ff.calendar,
        feeds: [
          ...wire.feeds,
          {
            id: 'forexfactory',
            name: 'Forex Factory',
            url: forexfactory.NEWS_URL,
            count: ffItems.length,
            ...(ff.errors.stories ? { error: ff.errors.stories } : {}),
          },
        ],
        errors: { ...(wire.error ? { wire: wire.error } : {}), ...ff.errors },
        stale: Boolean(wire.stale || ff.stale),
        fetchedAt: new Date().toISOString(),
      });
      return;
    }

    // /api/strategies — the strategy library Strategy mode renders.
    //
    // Node reads the markdown itself rather than proxying the brain, because
    // the brain is optional and a mode that empties itself when an interpreter
    // fails to start is a broken mode. The documents always render; the brain's
    // verdict on each is merged in only if it happens to be up.
    if (urlPath === '/api/strategies') {
      const name = url.searchParams.get('name');

      if (name) {
        const strategy = await strategies.get(name);
        if (!strategy) {
          sendJson(res, 404, { error: `no strategy called "${name}"` });
          return;
        }
        // `prompt` is built here so every caller asks the model about a
        // strategy in the same shape — the page does not get to invent its
        // own framing of what a document says.
        sendJson(res, 200, { strategy, prompt: strategies.asPrompt(strategy) });
        return;
      }

      const library = await strategies.all();

      // Scores, when the brain is running. A missing verdict is normal and not
      // an error: a strategy nobody has traded yet has nothing to report.
      let verdicts = {};
      try {
        const scored = await brain.get('/strategies');
        for (const row of scored?.strategies || []) {
          if (row?.name) verdicts[row.name] = row.verdict || null;
        }
      } catch {
        verdicts = {};
      }

      sendJson(res, 200, {
        ok: library.ok,
        dir: library.dir,
        ...(library.error ? { error: library.error } : {}),
        count: library.strategies.length,
        // The list is deliberately light — names, metadata and the section
        // headings. Twenty full documents is a megabyte the page does not need
        // until something is actually clicked.
        strategies: library.strategies.map((s) => ({
          name: s.name,
          file: s.file,
          title: s.title,
          source: s.source,
          markets: s.markets,
          timeframes: s.timeframes,
          tags: s.tags,
          setup_tags: s.setup_tags,
          headings: s.sections.map((section) => section.heading),
          verdict: verdicts[s.name] || null,
        })),
      });
      return;
    }

    // GET /api/analysis?symbol=…&interval=15&indicators=ema,rsi — the same
    // chart read Auto mode feeds the model, without spending a model run on it.
    if (urlPath === '/api/analysis') {
      const symbol = url.searchParams.get('symbol');
      if (!symbol) {
        sendJson(res, 400, { error: 'pass ?symbol=' });
        return;
      }

      // `indicators=all` is the whole board — ADX, CCI, Williams %R, ROC,
      // StochRSI, Keltner, Donchian, OBV, MFI, VWAP, floor pivots, regression,
      // Supertrend and Ichimoku on top of the drawn ones. Autotrade has always
      // read the full set on the grounds that a model deciding anything should
      // not be handed a deliberately partial chart; the same holds for a model
      // asked to reconcile fifty dials against it.
      const wanted = listParam(url, 'indicators');
      const all = wanted.some((w) => String(w).toLowerCase() === 'all');

      const analysis = await market.analyze(
        symbol,
        url.searchParams.get('interval') || '15',
        all ? [] : wanted,
        { all },
      );
      sendJson(res, 200, { ...analysis, text: market.formatAnalysis(analysis) });
      return;
    }

    // GET /api/candles?symbol=…&interval=15 — raw OHLC for the trade chart.
    //
    // The TradingView widget is a cross-origin iframe and cannot be drawn on,
    // so the trade chart renders its own candles and puts the entry, stop and
    // target lines on top of them. Same candles the model reads, same cache.
    if (urlPath === '/api/candles') {
      const symbol = url.searchParams.get('symbol');
      if (!symbol) {
        sendJson(res, 400, { error: 'pass ?symbol=' });
        return;
      }

      const data = await market.getCandles(symbol, url.searchParams.get('interval') || '15');
      sendJson(res, 200, {
        symbol: data.symbol,
        name: data.name,
        interval: data.interval,
        source: data.source,
        proxy: data.proxy,
        candles: data.candles,
      });
      return;
    }

    // /api/brain/* — everything the Python brain knows, same-origin.
    //
    // Proxied rather than fetched directly by the browser for the reason at the
    // top of this file: the page only ever talks to this origin, so neither the
    // brain nor Ollama needs CORS configured. The tail of the path is passed
    // through verbatim, so a route added in service.py is reachable from the UI
    // without a line changing here.
    if (urlPath === '/api/brain' || urlPath.startsWith('/api/brain/')) {
      const tail = urlPath.slice('/api/brain'.length) || '/health';
      const search = url.search || '';

      if (req.method === 'POST') {
        // /reflect runs the cycle inline and can take a while; /data,
        // /backtest and /compare start a job and answer straight away.
        sendJson(
          res,
          200,
          tail === '/reflect'
            ? (await brain.reflect()) || { error: 'brain unreachable' }
            : await brain.post(`${tail}${search}`),
        );
        return;
      }

      sendJson(res, 200, await brain.get(`${tail}${search}`));
      return;
    }

    // GET /api/dials/strategies — what the deck is made of, without reading it.
    //
    // The page asks for this on load so it can draw every dial and its switch
    // before any candles have been fetched: a reader can turn dials off and
    // then take a reading, rather than taking one and finding the deck
    // rearrange itself. The chart dials come from the brain and the news dials
    // from newsbias, merged here so the page has one list to draw.
    if (urlPath === '/api/dials/strategies') {
      const listing = await brain.get('/dials/strategies');
      const news = newsbias.DIAL_SHAPES.map(([name, group, description]) => ({
        name,
        category: 'News',
        group,
        description,
        // News dials do not warm up — they are a function of the calendar, not
        // of how many bars have been loaded.
        warmup: 0,
      }));
      const chart = listing.strategies || [];

      sendJson(res, 200, {
        strategies: [...chart, ...news],
        count: chart.length + news.length,
        categories: dialdeck.CATEGORIES,
        // A brain that is down costs the chart dials, not the page: the news
        // dials still draw, and the reason the rest are missing is said out loud.
        ...(listing.error ? { error: listing.error } : {}),
      });
      return;
    }

    // GET /api/dials?symbol=…&interval=15 — the needle readings for one chart.
    //
    // Candles are fetched here and posted to the brain rather than letting the
    // brain load its own. `market.getCandles` is what the chart, the model and
    // the trade overlay all read, so routing the dials through it too means
    // they cannot end up describing a different series than the one on screen.
    // The Python side owns the strategies and the arithmetic; this owns the
    // candles. Nothing here decides buy or sell.
    if (urlPath === '/api/dials') {
      const symbol = url.searchParams.get('symbol');
      if (!symbol) {
        sendJson(res, 400, { error: 'pass ?symbol=' });
        return;
      }

      const interval = url.searchParams.get('interval') || '15';
      const data = await market.getCandles(symbol, interval);

      // The chart dials and the news dials are fetched together because they
      // are one deck to the reader, and neither is allowed to hold up the
      // other: the brain being down must not take the news dials with it, and
      // a calendar outage must not empty the chart dials.
      const [reading, cal] = await Promise.all([
        brain.post('/dials', {
          body: {
            symbol: data.symbol,
            interval: data.interval,
            candles: data.candles,
            // Optional: read a bar other than the last, for stepping back.
            ...(url.searchParams.has('at') ? { at: Number(url.searchParams.get('at')) } : {}),
          },
        }),
        econcalendar.calendar(),
      ]);

      // News is not a function of the candle array, so it is scored here
      // rather than in the brain — see the header of newsbias.js. What comes
      // back has the same shape as a chart dial, and joins the same list.
      const news = newsbias.score(cal.events || [], {
        stale: cal.stale,
        source: cal.source || '',
      });
      const newsDials = newsbias.dials(data.symbol, news);

      // The brain's own gauges describe the chart dials it knows about, so
      // they are recomputed here over the merged list — otherwise the payload
      // would carry a Summary that had never seen the News category. The page
      // recomputes them again as dials are switched off, with the same module,
      // so the three never disagree.
      const merged = [...(reading.dials || []), ...newsDials];
      const deck = dialdeck.aggregate(merged);

      sendJson(res, 200, {
        ...reading,
        dials: merged,
        gauges: [
          { ...deck.summary, votes: [] },
          ...deck.categories.filter((c) => c.reading).map(({ members, silent, off, ...rest }) => rest),
        ],
        text: dialdeck.describe(deck, {
          symbol: data.symbol,
          interval: data.interval,
          bars: (data.candles || []).length,
          price: reading.price,
        }),
        symbol: data.symbol,
        name: data.name,
        interval: data.interval,
        source: data.source,
        news: {
          brief: newsbias.brief(news, data.symbol),
          instructions: newsbias.INSTRUCTIONS,
          box: news.box,
          stale: news.stale,
          released: news.released,
          fetchedAt: cal.fetchedAt,
          ...(cal.error ? { error: cal.error } : {}),
        },
      });
      return;
    }

    // GET /api/newsbias?symbol=… — the strength box and the brief on their
    // own, without a chart. The dials carry this already; this route exists so
    // the engine can be read and argued with directly, which is what you want
    // when a label looks wrong.
    if (urlPath === '/api/newsbias') {
      const cal = await econcalendar.calendar();
      const state = newsbias.score(cal.events || [], { stale: cal.stale, source: cal.source || '' });
      const symbol = url.searchParams.get('symbol') || '';

      sendJson(res, 200, {
        at: state.at,
        stale: state.stale,
        source: state.source,
        fetchedAt: cal.fetchedAt,
        ...(cal.error ? { error: cal.error } : {}),
        released: state.released,
        box: state.box,
        upcoming: state.upcoming.slice(0, 20),
        blackout: state.blackout,
        brief: newsbias.brief(state, symbol),
        ...(symbol ? { dials: newsbias.dials(symbol, state) } : {}),
      });
      return;
    }

    // GET /api/price?symbols=CRYPTO:BTCUSD,OANDA:XAUUSD — also drives the
    // live quote chip in the chat header.
    if (urlPath === '/api/price') {
      const symbols = (url.searchParams.get('symbols') || url.searchParams.get('symbol') || '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);

      if (!symbols.length) {
        sendJson(res, 400, { error: 'pass ?symbols=SYM[,SYM]' });
        return;
      }

      const quotes = await prices.getQuotes(symbols);
      sendJson(res, 200, {
        // `display` is formatted here so the browser doesn't reimplement the
        // per-magnitude decimal rules.
        quotes: quotes.map((q) =>
          q.error ? q : { ...q, display: prices.formatPrice(q.price) },
        ),
        text: quotes.map((q) => prices.formatQuote(q)).join('\n'),
      });
      return;
    }

    serveStatic(req, res, urlPath);
  } catch (err) {
    if (!res.headersSent) sendJson(res, 500, { error: err.message });
    else res.end();
  }
});

// The session's only way to reach the model.
session.configure(ollamaChat);

server.listen(PORT, async () => {
  console.log(`\n  Charts + Google http://localhost:${PORT}`);
  console.log(`  Ollama proxy →  ${OLLAMA}`);

  const corpus = await knowledge.load();
  console.log(
    corpus.ok
      ? `  Textbook        ${corpus.notes} notes, ${corpus.sections} sections indexed`
      : `  Textbook        NOT FOUND — ${corpus.error}\n                  set TRADING_NOTES to the vault path`,
  );

  // Started here rather than lazily on the first Autotrade run: the first run
  // is exactly the one that should already have the rule book, and a cold
  // interpreter start inside the trading loop costs a second nobody budgeted.
  const learning = await brain.start();
  if (learning.ok) {
    console.log(
      `  Brain           http://127.0.0.1:${brain.PORT}` +
      `${learning.adopted ? ' (already running — adopted)' : ''}`,
    );
  }

  console.log('  Autotrade       asleep — arm it from Auto mode\n');
});

// Do not leave an orphaned interpreter behind when the server goes down.
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    brain.stop();
    // A tick between the kill and the exit, so the child's handles finish
    // closing first. See the note in brain.stop().
    setImmediate(() => process.exit(0));
  });
}
process.on('exit', () => brain.stop());
