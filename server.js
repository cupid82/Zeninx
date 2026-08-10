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
const prices = require('./prices');

const PORT = process.env.PORT || 3000;
const OLLAMA = process.env.OLLAMA_HOST || 'http://127.0.0.1:11434';
const ROOT = __dirname;

/** Preferred model; falls back to any installed qwen, then to the first model. */
const PREFERRED_MODEL = process.env.QWEN_MODEL || 'qwen3:4b';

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

  const upstream = await fetch(`${OLLAMA}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, messages: outgoing, stream: true }),
  });

  if (!upstream.ok) {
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
}

function serveStatic(req, res, urlPath) {
  let filePath = path.join(ROOT, urlPath === '/' ? 'index.html' : urlPath);

  // Never serve anything outside the project directory.
  if (!filePath.startsWith(ROOT)) {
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
  const urlPath = decodeURIComponent(new URL(req.url, `http://${req.headers.host}`).pathname);

  try {
    if (urlPath === '/api/chat' && req.method === 'POST') {
      await handleChat(req, res);
      return;
    }

    if (urlPath === '/api/model') {
      sendJson(res, 200, { model: await resolveModel() });
      return;
    }

    // GET /api/price?symbols=CRYPTO:BTCUSD,OANDA:XAUUSD — also drives the
    // live quote chip in the chat header.
    if (urlPath === '/api/price') {
      const url = new URL(req.url, `http://${req.headers.host}`);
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

server.listen(PORT, () => {
  console.log(`\n  Charts + Qwen   http://localhost:${PORT}`);
  console.log(`  Ollama proxy →  ${OLLAMA}\n`);
});
