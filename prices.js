/**
 * Live quote lookup, so the chat pane can talk about what the chart is showing.
 *
 * The TradingView widget is a cross-origin iframe — the page cannot read prices
 * out of it. So quotes are fetched server-side from public, key-free endpoints
 * and handed to the model as context:
 *
 *   crypto        Binance 24hr ticker  (Coinbase spot as fallback)
 *   gold/silver   api.gold-api.com     — spot, not futures
 *   forex         Yahoo Finance chart endpoint (`EURUSD=X`)
 *   stocks/index  Yahoo Finance chart endpoint (`AAPL`, `^GSPC`)
 *
 * Symbols come in as TradingView writes them (`CRYPTO:BTCUSD`, `OANDA:XAUUSD`);
 * the exchange prefix is stripped and the rest is routed by shape.
 */

const CACHE_TTL_MS = 10_000;
const FETCH_TIMEOUT_MS = 8_000;
const UA = 'Mozilla/5.0 (charts-qwen)';

/** symbol -> { at, quote } */
const cache = new Map();

const FIAT = new Set([
  'USD', 'EUR', 'GBP', 'JPY', 'INR', 'CNH', 'CNY', 'AUD', 'CAD', 'CHF', 'NZD',
  'HKD', 'SGD', 'SEK', 'NOK', 'DKK', 'MXN', 'ZAR', 'TRY', 'BRL', 'KRW', 'THB',
  'AED', 'SAR', 'RUB', 'PLN', 'IDR', 'PHP', 'MYR', 'VND', 'ILS', 'CZK', 'HUF',
]);

const METALS = { XAU: 'Gold', XAG: 'Silver' };

/** Long names for the watchlist, so the model can say "Bitcoin" not "BTCUSD". */
const NAMES = {
  ADA: 'Cardano', BNB: 'BNB', BTC: 'Bitcoin', DOGE: 'Dogecoin', DOT: 'Polkadot',
  ETH: 'Ethereum', LINK: 'Chainlink', LTC: 'Litecoin', MATIC: 'Polygon',
  SHIB: 'Shiba Inu', SOL: 'Solana', SUI: 'Sui', TON: 'Toncoin', TRX: 'TRON',
  XLM: 'Stellar', XRP: 'XRP', AVAX: 'Avalanche', ATOM: 'Cosmos',
};

/**
 * Things a person types instead of a ticker. Matched as whole words against the
 * chat message, longest phrase first so "us dollar index" beats "dollar".
 */
const ALIASES = {
  bitcoin: 'CRYPTO:BTCUSD', btc: 'CRYPTO:BTCUSD',
  ethereum: 'CRYPTO:ETHUSD', ether: 'CRYPTO:ETHUSD', eth: 'CRYPTO:ETHUSD',
  solana: 'CRYPTO:SOLUSD', sol: 'CRYPTO:SOLUSD',
  cardano: 'CRYPTO:ADAUSD', ada: 'CRYPTO:ADAUSD',
  ripple: 'CRYPTO:XRPUSD', xrp: 'CRYPTO:XRPUSD',
  'shiba inu': 'CRYPTO:SHIBUSD', shiba: 'CRYPTO:SHIBUSD', shib: 'CRYPTO:SHIBUSD',
  sui: 'CRYPTO:SUIUSD',
  dogecoin: 'CRYPTO:DOGEUSD', doge: 'CRYPTO:DOGEUSD',

  gold: 'OANDA:XAUUSD', xau: 'OANDA:XAUUSD', xauusd: 'OANDA:XAUUSD',
  silver: 'XAGUSD', xag: 'XAGUSD',

  euro: 'FX:EURUSD', eurusd: 'FX:EURUSD',
  'the pound': 'FX:GBPUSD', sterling: 'FX:GBPUSD', gbpusd: 'FX:GBPUSD',
  yen: 'FX:USDJPY', usdjpy: 'FX:USDJPY',
  rupee: 'FX_IDC:USDINR', usdinr: 'FX_IDC:USDINR',
  yuan: 'OANDA:USDCNH', renminbi: 'OANDA:USDCNH', usdcnh: 'OANDA:USDCNH',

  apple: 'AAPL', tesla: 'TSLA', nvidia: 'NVDA', microsoft: 'MSFT',
  amazon: 'AMZN', google: 'GOOGL', meta: 'META', netflix: 'NFLX',
  'the s&p': '^GSPC', 'sp500': '^GSPC', 'nasdaq': '^IXIC', 'dow jones': '^DJI',
};

/** Alias keys sorted longest-first, so multi-word phrases win. */
const ALIAS_KEYS = Object.keys(ALIASES).sort((a, b) => b.length - a.length);

/** Words that mean "the user wants a number", used to decide when to look one up. */
const INTENT = /\b(price|prices|priced|quote|quotes|rate|rates|worth|cost|costs|costing|trading|trade[sd]?|level|levels|high|low|open|close|move|moved|moving|up|down|gain|gains|drop|dropped|fall|fell|rise|rose|pump|dump|bull|bear|chart|market|now|current|currently|latest|today|percent|%|\$)\b/i;

function withTimeout() {
  return AbortSignal.timeout(FETCH_TIMEOUT_MS);
}

async function getJson(url, headers = {}) {
  const res = await fetch(url, {
    headers: { 'User-Agent': UA, Accept: 'application/json', ...headers },
    signal: withTimeout(),
  });
  if (!res.ok) throw new Error(`${new URL(url).host} returned ${res.status}`);
  return res.json();
}

/* ---------------- symbol routing ---------------- */

/**
 * Work out where a symbol's price should come from.
 * @returns {{kind: string, ticker: string, base?: string, quote?: string, display: string}}
 */
function route(input) {
  const raw = String(input || '').trim().toUpperCase();
  const bare = (raw.includes(':') ? raw.split(':').pop() : raw).replace(/\s+/g, '');
  if (!bare) throw new Error('empty symbol');

  // Gold and silver: spot, quoted in USD.
  const metal = bare.replace(/USD$/, '');
  if (METALS[metal]) {
    return { kind: 'metal', ticker: metal, display: `${metal}USD`, name: `Spot ${METALS[metal]}` };
  }

  // Explicit crypto pair against a stablecoin or USD.
  const cryptoPair = bare.match(/^([A-Z0-9]{2,10})(USDT|USDC|USD)$/);
  if (cryptoPair && !FIAT.has(cryptoPair[1])) {
    const base = cryptoPair[1];
    return { kind: 'crypto', ticker: `${base}USDT`, base, display: `${base}USD`, name: NAMES[base] || base };
  }

  // Six-letter fiat pair, e.g. EURUSD / USDJPY.
  if (/^[A-Z]{6}$/.test(bare) && FIAT.has(bare.slice(0, 3)) && FIAT.has(bare.slice(3))) {
    return {
      kind: 'forex',
      ticker: `${bare}=X`,
      display: bare,
      name: `${bare.slice(0, 3)}/${bare.slice(3)}`,
    };
  }

  // A bare coin ticker on its own, e.g. "BTC".
  if (NAMES[bare]) {
    return { kind: 'crypto', ticker: `${bare}USDT`, base: bare, display: `${bare}USD`, name: NAMES[bare] };
  }

  // Anything else — stock, ETF, index — is a Yahoo ticker as written.
  return { kind: 'equity', ticker: bare, display: bare, name: bare };
}

/* ---------------- sources ---------------- */

async function fromBinance(r) {
  const j = await getJson(`https://api.binance.com/api/v3/ticker/24hr?symbol=${r.ticker}`);
  const price = Number(j.lastPrice);
  if (!Number.isFinite(price) || price === 0) throw new Error('binance: no price');
  return {
    price,
    changePct: Number(j.priceChangePercent),
    high: Number(j.highPrice),
    low: Number(j.lowPrice),
    window: '24h',
    currency: 'USD',
    source: 'Binance',
  };
}

async function fromCoinbase(r) {
  const j = await getJson(`https://api.coinbase.com/v2/prices/${r.base}-USD/spot`);
  const price = Number(j?.data?.amount);
  if (!Number.isFinite(price)) throw new Error('coinbase: no price');
  return { price, currency: 'USD', source: 'Coinbase' };
}

async function fromGoldApi(r) {
  const j = await getJson(`https://api.gold-api.com/price/${r.ticker}`);
  const price = Number(j.price);
  if (!Number.isFinite(price)) throw new Error('gold-api: no price');
  return { price, currency: 'USD', source: 'gold-api.com', unit: 'per troy ounce' };
}

async function fromYahoo(r) {
  const url =
    `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(r.ticker)}` +
    '?interval=1m&range=1d';
  const j = await getJson(url);
  const meta = j?.chart?.result?.[0]?.meta;
  const price = Number(meta?.regularMarketPrice);
  if (!Number.isFinite(price)) throw new Error(`yahoo: no price for ${r.ticker}`);

  const prev = Number(meta.previousClose ?? meta.chartPreviousClose);
  return {
    price,
    changePct: Number.isFinite(prev) && prev !== 0 ? ((price - prev) / prev) * 100 : undefined,
    high: Number(meta.regularMarketDayHigh) || undefined,
    low: Number(meta.regularMarketDayLow) || undefined,
    window: 'since previous close',
    currency: meta.currency || undefined,
    name: meta.shortName || meta.longName || undefined,
    source: 'Yahoo Finance',
  };
}

/** Ordered list of sources to try for a route. */
function sourcesFor(r) {
  if (r.kind === 'crypto') return [fromBinance, fromCoinbase];
  if (r.kind === 'metal') return [fromGoldApi];
  return [fromYahoo];
}

/* ---------------- public API ---------------- */

/**
 * Fetch one quote. Resolves to a quote object, or throws if every source failed.
 * Results are cached for CACHE_TTL_MS so a burst of turns hits the network once.
 */
async function getQuote(symbol) {
  const r = route(symbol);
  const key = `${r.kind}:${r.ticker}`;

  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) return hit.quote;

  const errors = [];
  for (const source of sourcesFor(r)) {
    try {
      const data = await source(r);
      const quote = {
        symbol: r.display,
        name: data.name || r.name,
        asOf: new Date().toISOString(),
        ...data,
      };
      cache.set(key, { at: Date.now(), quote });
      return quote;
    } catch (err) {
      errors.push(err.message);
    }
  }
  throw new Error(`no quote for ${r.display} (${errors.join('; ')})`);
}

/**
 * Fetch several quotes at once; failures come back as { symbol, error }.
 * Deduplicated by where the symbol resolves to, so `FX:EURUSD` and `EURUSD`
 * produce one line rather than two identical ones.
 */
async function getQuotes(symbols) {
  const seen = new Map();
  for (const s of symbols.filter(Boolean)) {
    let key;
    try {
      const r = route(s);
      key = `${r.kind}:${r.ticker}`;
    } catch {
      continue;
    }
    if (!seen.has(key)) seen.set(key, s);
  }

  return Promise.all(
    [...seen.values()]
      .slice(0, 8)
      .map((s) =>
        getQuote(s).catch((err) => ({ symbol: String(s).split(':').pop(), error: err.message })),
      ),
  );
}

/** Decimal places that suit the magnitude — 2 for gold, 10 for SHIB. */
function formatPrice(v) {
  const a = Math.abs(v);
  if (a >= 1000) return v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (a >= 100) return v.toFixed(2);
  if (a >= 1) return v.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
  if (a >= 0.01) return v.toFixed(5);
  if (a > 0) return v.toFixed(Math.min(12, Math.ceil(-Math.log10(a)) + 4));
  return '0';
}

/** One line per quote, in the shape the model should read numbers off. */
function formatQuote(q) {
  if (q.error) return `${q.symbol}: unavailable (${q.error})`;

  const parts = [`${q.symbol}${q.name && q.name !== q.symbol ? ` (${q.name})` : ''}`];
  parts.push(`${formatPrice(q.price)} ${q.currency || ''}`.trim() + (q.unit ? ` ${q.unit}` : ''));

  if (Number.isFinite(q.changePct)) {
    parts.push(`${q.changePct >= 0 ? '+' : ''}${q.changePct.toFixed(2)}% ${q.window || ''}`.trim());
  }
  if (Number.isFinite(q.high) && Number.isFinite(q.low)) {
    parts.push(`day range ${formatPrice(q.low)}–${formatPrice(q.high)}`);
  }
  parts.push(`via ${q.source} at ${q.asOf.replace(/\.\d{3}Z$/, 'Z')}`);

  return parts.join(' · ');
}

/**
 * Pull symbols out of a chat message: aliases ("bitcoin", "gold"), exchange-
 * qualified tickers ("CRYPTO:BTCUSD"), and bare pairs ("EURUSD", "BTCUSDT").
 */
function symbolsInText(text) {
  const found = [];
  let haystack = ` ${String(text || '').toLowerCase()} `;

  for (const alias of ALIAS_KEYS) {
    const re = new RegExp(`(?<![a-z0-9])${alias.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![a-z0-9])`);
    if (re.test(haystack)) {
      found.push(ALIASES[alias]);
      // Blank the match so a shorter alias can't fire on the same words.
      haystack = haystack.replace(re, ' '.repeat(alias.length));
    }
  }

  for (const m of String(text || '').matchAll(/\b[A-Z]{2,8}:[A-Z0-9._]{2,12}\b/g)) found.push(m[0]);
  for (const m of String(text || '').matchAll(/\b[A-Z]{6,10}\b/g)) {
    const s = m[0];
    const isPair = /^[A-Z]{6}$/.test(s) && FIAT.has(s.slice(0, 3)) && FIAT.has(s.slice(3));
    if (isPair || /(USDT|USDC|USD)$/.test(s)) found.push(s);
  }

  return [...new Set(found)];
}

/** Does this message look like it wants a number? */
function wantsMarketData(text) {
  return INTENT.test(String(text || '')) || symbolsInText(text).length > 0;
}

module.exports = {
  getQuote,
  getQuotes,
  formatQuote,
  formatPrice,
  symbolsInText,
  wantsMarketData,
  route,
};
