# TradingView Charts + local Qwen — localhost

Dark-theme page split vertically down the middle: live TradingView chart with a watchlist on the
left, your locally-running Qwen model on the right. Drag the divider to resize.

## Run

```bash
npm start
```

Then open <http://localhost:3000>. No dependencies to install — `server.js` is plain Node.

Ollama must be running for the right pane to work (it already was when this was set up, at
`127.0.0.1:11434`). Check with `ollama list`.

## Left pane — chart

Watchlist ships with the symbols in two groups, all verified against TradingView's symbol search:

| Crypto | Forex / metals |
| --- | --- |
| `CRYPTO:ADAUSD` | `FX:EURUSD` |
| `CRYPTO:BTCUSD` | `FX:GBPUSD` |
| `CRYPTO:ETHUSD` | `OANDA:USDCNH` |
| `CRYPTO:SHIBUSD` | `FX_IDC:USDINR` |
| `CRYPTO:SOLUSD` | `FX:USDJPY` |
| `CRYPTO:SUIUSD` | `OANDA:XAUUSD` |
| `CRYPTO:XRPUSD` | |

Opens on `XAUUSD` (gold), 15m. Change the default at the top of [app.js](app.js), edit the
`WATCHLIST` array to add symbols, or jump straight to one via the URL hash:
<http://localhost:3000/#CRYPTO:BTCUSD>.

## Right pane — Qwen

Detected on this machine:

- **Runtime:** Ollama at `C:\Users\Amith kumar reddy\AppData\Local\Programs\Ollama\ollama.exe`
- **API:** `http://127.0.0.1:11434`
- **Model:** `qwen3:4b` (2.5 GB)

The browser never calls port 11434 directly. [server.js](server.js) exposes `/api/chat` and proxies
to Ollama, which sidesteps browser CORS restrictions entirely. Responses stream token by token.

`qwen3` is a reasoning model — it thinks before answering, which Ollama streams on a separate
`message.thinking` field. The UI hides that and shows a `thinking…` placeholder until the real
answer starts. Expect roughly 10–20s before the first visible token on a 4B model.

### Live prices

The model can quote real prices. The chart widget is a cross-origin iframe, so the page cannot read
numbers out of it — [prices.js](prices.js) fetches them server-side from public, key-free endpoints
instead:

| Asset class | Source | Notes |
| --- | --- | --- |
| Crypto | Binance 24hr ticker | Coinbase spot as fallback |
| Gold, silver | `api.gold-api.com` | Spot, not futures — price only, no daily change |
| Forex | Yahoo Finance | `EURUSD=X` style tickers |
| Stocks, indices | Yahoo Finance | `AAPL`, `^GSPC` |

On each turn the server looks at your message, works out which symbols it refers to — tickers
(`CRYPTO:BTCUSD`, `EURUSD`) or plain words (`bitcoin`, `gold`, `the yen`) — always adds whatever the
chart is showing, and injects the quotes as a `LIVE MARKET DATA` system message immediately before
your turn. The model reads its numbers off that block; the system prompt tells it never to answer
from memory. Messages with nothing market-related in them skip the lookup entirely, so ordinary chat
stays fast.

Because the block is injected server-side and never enters the client's history, every turn sees
exactly one set of quotes — the current ones. Nothing goes stale in the transcript.

Quotes are cached for 10s. The header next to the model name shows a live quote for the charted
symbol, refreshed every 15s, green or red on the day's move.

Ask it things like:

- *what is the price of bitcoin right now*
- *what is this chart trading at?* — resolves to the symbol on screen
- *how is ethereum doing vs solana today?*

You can hit the same data directly:

```bash
curl "http://localhost:3000/api/price?symbols=CRYPTO:BTCUSD,OANDA:XAUUSD"
```

**One caveat.** "The chart" is tracked from the URL hash. Changing symbol with the widget's *own*
search box does not update the hash, and TradingView exposes no supported way for the page to read
it back — [app.js](app.js) listens for the widget's `postMessage` traffic as a best-effort catch, but
it is undocumented and may not fire. Naming the symbol in your message always works, and so does
switching via the hash. If an answer looks like it is about the wrong instrument, that is why.

Prices are for information only — the assistant is told to describe the market, not to advise on
trades.

Override either default with env vars:

```bash
QWEN_MODEL=qwen3:8b npm start
OLLAMA_HOST=http://127.0.0.1:11434 npm start
```

If `QWEN_MODEL` isn't installed, the server falls back to any model with "qwen" in the name, then to
the first installed model. The header shows whichever it actually resolved.

## Files

| File | Purpose |
| --- | --- |
| [index.html](index.html) | Two-pane shell |
| [app.js](app.js) | Chart widget, watchlist, drag-to-resize divider, active symbol |
| [chat.js](chat.js) | Streaming chat client, strips reasoning output, header quote |
| [styles.css](styles.css) | Dark theme, split layout |
| [server.js](server.js) | Static server, Ollama proxy, live-quote injection |
| [prices.js](prices.js) | Symbol routing and quote lookup |

## Widget vs. the Charting Library

The docs at
<https://www.tradingview.com/charting-library-docs/latest/api/modules/Charting_Library>
describe **Advanced Charts** (formerly "Charting Library"). Two things about it matter here:

1. It is not publicly downloadable — you apply to TradingView and they grant access to a private
   GitHub repo.
2. It ships **without market data**. You implement the
   [Datafeed API](https://www.tradingview.com/charting-library-docs/latest/connecting_data/)
   against your own data source, or it renders nothing.

So the library alone does not give you live charts. This project uses TradingView's hosted
**Advanced Real-Time Chart widget** (`s3.tradingview.com/tv.js`) instead — the same charting engine,
served by TradingView with their live data, free and no license required.

### If you later get access to the library

Drop the `charting_library/` and `datafeeds/` folders into this directory, then in
[index.html](index.html) swap the `tv.js` script tag for:

```html
<script src="charting_library/charting_library.standalone.js"></script>
<script src="datafeeds/udf/dist/bundle.js"></script>
```

and in [app.js](app.js) construct the widget with a datafeed (same option names otherwise):

```js
new TradingView.widget({
  container: 'tv_chart',
  library_path: 'charting_library/',
  datafeed: new Datafeeds.UDFCompatibleDatafeed('https://your-datafeed-host/udf'),
  symbol: 'XAUUSD',
  interval: '15',
  theme: 'dark',
  autosize: true,
});
```

The split layout, styling, and Qwen pane all carry over unchanged.
