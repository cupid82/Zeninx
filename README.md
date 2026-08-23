# TradingView Charts + local Qwen — localhost

The upgraded version of the zenin and zenin 2 projects.

Dark-theme page split vertically down the middle: live TradingView chart with a watchlist on the
left, your locally-running Qwen model on the right. Drag the divider to resize.

## Run

```bash
npm start
```

Then open <http://localhost:3000>. No dependencies to install — `server.js` is plain Node.

For the packaged Windows application, see [`desktop/`](desktop/README.md).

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

Opens on `XAUUSD` (gold), 15m. Change the default at the top of [app.js](public/js/app.js), edit the
`WATCHLIST` array to add symbols, or jump straight to one via the URL hash:
<http://localhost:3000/#CRYPTO:BTCUSD>.

## Right pane — Qwen

Detected on this machine:

- **Runtime:** Ollama at `%LOCALAPPDATA%\Programs\Ollama\ollama.exe`
- **API:** `http://127.0.0.1:11434`
- **Model:** `qwen3:4b` (2.5 GB)

The browser never calls port 11434 directly. [server.js](server.js) exposes `/api/chat` and proxies
to Ollama, which sidesteps browser CORS restrictions entirely. Responses stream token by token.

`qwen3` is a reasoning model — it thinks before answering, which Ollama streams on a separate
`message.thinking` field. The UI hides that and shows a `thinking…` placeholder until the real
answer starts. Expect roughly 10–20s before the first visible token on a 4B model.

### Live prices

The model can quote real prices. The chart widget is a cross-origin iframe, so the page cannot read
numbers out of it — [prices.js](server/prices.js) fetches them server-side from public, key-free endpoints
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

Or the full technical read Auto mode uses, without spending a model run on it:

```bash
curl "http://localhost:3000/api/analysis?symbol=OANDA:XAUUSD&interval=15&indicators=ema,rsi,macd"
```

**One caveat.** "The chart" is tracked from the URL hash. Changing symbol with the widget's *own*
search box does not update the hash, and TradingView exposes no supported way for the page to read
it back — [app.js](public/js/app.js) listens for the widget's `postMessage` traffic as a best-effort catch, but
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

## Modes

The **Open** button in the chat header leads to [page.html](public/page.html), a rail of modes.
Auto, Strategy, Dials and Resources are built; Memory is an empty page waiting for content.
The rail itself lives in [modes.js](public/js/modes.js) — add a mode by adding a line there and an html
file.

### Auto mode

[auto.html](public/auto.html) is the chart again, with Qwen working next to it on a loop instead of
waiting to be asked.

**The toolbar drives both.** Symbol, timeframe, chart style and the indicator chips rebuild the
TradingView widget *and* change what gets computed server-side for the model. That coupling is
the point: the widget is a cross-origin iframe, so the page cannot read a single price or
indicator back out of it. The only way the model and the screen stay in agreement is for both to
be driven from the same state. Switch on RSI and MACD and the model gets RSI and MACD — never one
without the other.

**What Qwen actually sees.** Not a screenshot. [market.js](server/market.js) re-fetches the same series
server-side and computes the read itself: 200 candles, EMA/SMA/RSI/MACD/Bollinger/ATR/Stochastic/
volume, swing pivots collapsed into support and resistance levels, market structure, and the last
12 candles as raw OHLC. That, plus the live spot quote and its own memory, is the prompt.

**Drawing tools.** The `✎ Draw` button shows and hides TradingView's own drawing palette —
trendlines, fibs, shapes, all of it, inside the widget. What the page *cannot* do is read those
drawings back or place one for you; the iframe allows neither. So `+ Support`, `+ Resistance` and
`+ Note` sit beside it: they write the level straight into Qwen's memory, which is how a line you
care about reaches the model. Draw it for your eyes, mark it for Qwen's.

### Autotrade — the only thing that wakes Qwen

Nothing reaches the model until **Autotrade** is pressed. With it off the chart still renders and
`/api/price` and `/api/analysis` still answer, but Ollama is never called and not a byte is written
to memory.

That is enforced in [session.js](server/session.js), not in the browser: `tick()` is the only path to the
model in the codebase and it returns immediately unless the session is armed. There is deliberately
no endpoint that runs the model once — "asleep unless Autotrade is on" is a property of the server,
so it holds no matter what the page does.

Pressing it arms the session and runs immediately, then repeats on the chosen interval. Pressing it
again disarms. A run already in flight is left to finish — it was started while armed and its
memory write belongs to that session — and the status reads `finishing last run…` until it drains.

**The loop lives on the server**, chained with `setTimeout` rather than `setInterval` so a slow run
can never stack up behind itself. Three reasons it is not in the browser: a background tab has its
timers clamped to ~1 minute by Chrome, which would quietly break the shorter intervals; closing the
tab should not silently kill a running session; and paper positions, when they arrive, need to
outlive a page load. The page polls `/api/autotrade?since=<seq>` every 2s and renders what is new.

Changing symbol, timeframe or indicators while armed retunes the live session rather than
restarting it, so Qwen follows whatever is on screen. `Focus` sends a one-off instruction with the
next run and is then cleared. `think` lets qwen3 reason first — noticeably sharper, but a 4B model
takes minutes rather than the ~40–60s a plain run costs, so it is off by default.

Only the tab that armed the session may retune it. Every open Auto page polls the same session, so
without that check a forgotten background tab could push its own symbol into a live session and
switch instruments underneath a run. Other tabs watch, and say so in the status.

### Paper trading

Autotrade runs a paper account. The engine is [paper.js](server/paper.js), and it is built to the vault's
spec rather than invented — the journal fields are note 23b §7, the risk arithmetic is note 22, the
fill and cost assumptions are 23b §3 and §6.

**The model never chooses size.** It states a direction, a stop and a target; the engine computes
size from the account's fixed risk fraction. That is note 22 §4 — *stop first, size second* — and it
is the one split that stops a model which wants a bigger position from quietly widening its own
risk.

**Three ways in** (note 04 §3), and the choice is part of the trade:

| Order | Guarantees | Rests where | For |
| --- | --- | --- | --- |
| `market` | Execution, not price | — | Being in matters more than the price |
| `limit` | Price, not execution | Buy **below** market, sell **above** | Waiting for price to come to you |
| `stop` | Execution once triggered | Buy **above** market, sell **below** | Breakout and breakdown entries |

All four placements are enforced, because getting one backwards is note 04 §9's *wrong side* failure
and it is silent — a buy limit above market just fills instantly at a worse price and looks like a
normal trade afterwards. Refusals name the fix:

```
REFUSED order: a BUY STOP rests ABOVE market — 63816 is at or below the current 64,216.00.
               Use a buy limit to wait for a pullback.
```

A resting order carries its stop and target with it (a bracket, §3.4) and expires after
`expires_bars` — §3.3's GTD — because a breakout order still sitting there tomorrow is not the trade
that was reasoned about.

**The simulator is deliberately pessimistic**, because 23b §3 is blunt that every unmodelled detail
flatters you and none of the errors run the other way:

| Assumption | Why |
| --- | --- |
| Fills need price to trade **through** a level, not touch it | 23b §3 — touch-fills ignore queue position |
| A buy limit needs price through it **by the spread** | 04 §1 — charts are drawn from the bid, so a chart low of X was never buyable at X |
| Stop entries pay spread **and** slippage | 04 §3.2 — a stop becomes a market order when it triggers |
| Stop exits pay slippage of 0.5 × spread | 23b §6 |
| The full spread is charged across the round trip | Entry at ask, exit at bid |
| A bar spanning both stop and target is assumed to have hit the **stop** | A candle does not record the order |

A worked example from testing: a 2R target filled at **1.974R**, the difference being spread and
the through-the-level rule. That gap is the point.

**Every rejection is a lesson.** The engine refuses trades that break the doctrine and returns the
reason in plain language, which is fed into the next run's prompt. Live refusals seen in testing:

```
REFUSED trade: stop is 0.24 × ATR from entry, inside normal noise (minimum 0.5 × ATR = 93.36)
REFUSED stop move on t1: that moves the stop against you (63500 → 63000 on a long).
                         A stop only ever moves in the direction that reduces risk.
```

Gates enforced: stop on the correct side of entry, stop ≥ 0.5 × ATR (note 22 §4), 1% risk per trade,
6% total open risk, 2% per symbol, max 3 positions, daily loss limit −3R (note 22 §8).

Metrics are in R, not currency, because currency depends on size: expectancy, profit factor, max
drawdown, MAE/MFE, and **rule adherence** — kept as a separate column from P&L because 23b §11 warns
that a profitable period of rule-breaking is the most damaging outcome there is. The panel also
states what the sample size actually licenses you to conclude, which under 30 trades is nothing.

There is no reset button. `restart` archives the journal into the same file rather than erasing it,
because 23b §11 lists resetting as removing "the only thing being simulated".

Set the starting balance to your real intended capital in **Positions → Account settings** before
the first trade. It defaults to 2000 as a placeholder; 23b §6 is explicit that a round default
teaches nothing.

### Watching a trade live

A run that opens a position gets a **ticker in the feed** — direction, size, entry, the live price,
stop, target, and the P&L in both currency and R, refreshed every 5 seconds while the position is
open. When it closes the ticker freezes on its final result and the badge changes from `LIVE` to
`stop` or `target`, so scrolling back through the feed shows how each trade actually ended rather
than a number frozen at the moment of entry.

Resting orders appear in **Positions** above the open ones, with how many bars they have left before
they expire. Both can be closed or cancelled by hand there.

### Watching several markets

The `trading …` strip above the account opens into a chip per watchlist symbol, with shortcuts for
**All / Crypto / Forex / Just the chart**. Every symbol selected there is analysed once per cycle,
one after another, and each result lands in the feed the moment that chart finishes — so the panel
fills in progressively instead of going quiet for the length of the whole cycle. The status line
counts the cycle down (`reading ETHUSD (2/4)…`).

Sequentially, not in parallel: Ollama serves one compute pool, and two requests in flight against
qwen3:4b measured 7.3 tok/s aggregate against 7.1 tok/s for one. Concurrency buys nothing here and
doubles the KV cache. What makes a cycle quick is the per-chart cost — see
[Making a cycle fast](#making-a-cycle-fast).

Measured: four symbols (BTCUSD, ETHUSD, EURUSD, XAUUSD) on 15m, thinking off, in **48 seconds
total** — 10.7s to 18.7s per chart.

**Positions are marked on every symbol, every run**, whether or not it is that symbol's turn. This
matters more than the ordering itself: a stop that only triggers while you happen to be watching is
not a stop. Verified — a run analysing EURUSD stopped out a BTC position at −1.077R and expired a
resting ETH order, neither of which it was looking at.

One account is shared across all of them, so the 6% total-open-risk cap and the daily loss limit
apply across the whole watchlist, not per symbol.

### Making a cycle fast

Three settings decide how long a chart takes, and the first is not obvious.

**Context size is a throughput decision.** The KV cache is allocated up front and competes with the
weights for VRAM. On a card holding 2.39 GB, `num_ctx: 16384` pushed ~40% of qwen3:4b onto the CPU:

| `num_ctx` | generation | wall time, one chart |
| --- | --- | --- |
| 16384 | 5.1 tok/s | ~54s |
| 8192 | 7.1 tok/s | ~40s |
| 6144 | 8.6 tok/s | ~36s |

Auto mode uses 8192 with thinking off — real headroom above a prompt that measures ~4.4k tokens,
without spilling another slice of the model onto the CPU. Thinking needs the room and gets 16384.

**The model stays resident.** `keep_alive: 30m` on every call. Without it Ollama evicts qwen3:4b
between cycles and pays ~7s reloading it on the next one.

**Short replies.** Generation is the dominant cost, so the reply format tells the model to omit every
key it is not using rather than padding the object with nulls and `"none"` strings — not trading is
`{"trade": {"action": "none"}}` and nothing else. `num_predict` caps the worst case at 600 tokens.

If a cycle is still slow, the lever is the number of chips, not the interval.

The model is told it may hold positions on symbols it cannot see, that their stops are being watched
for it, and that it should not close or adjust a position whose chart it does not have in front of
it that run.

### Which symbol is being traded

The chips decide it, and nothing else. The chart is a cross-origin iframe: switching symbol
**inside** it — its own search box or its own watchlist — cannot be read back by the page, so it
does not change what is being traded. The two can disagree on screen, which is why the watchlist is
stated explicitly above the account.

### Seeing a trade on the chart

The toolbar has a **TradingView / Trades** switch. They are two different charts in the same slot.

The TradingView widget is hosted and cross-origin. It cannot be drawn on from this page — there is
no API on the free widget that puts a line at a price — so a position's entry, stop and target can
never appear on it.

**Trades** renders the same candles the model reads (`/api/candles`, same 20s cache) with
[Lightweight Charts](https://tradingview.github.io/lightweight-charts/), and hangs the account's own
levels off them:

| line | meaning |
| --- | --- |
| solid, long/short tinted | entry |
| solid red | stop, and it slides when the model moves it |
| solid green | target |
| dashed amber | a resting order that has not filled yet |
| ▲ / ▼ | where a position opened |
| ● | where a trade closed, tagged with its R |

Levels repaint on every account refresh, so a stop moved mid-trade moves on screen within seconds.
Candles refresh on the server's own cache interval. The choice of chart is remembered per browser.

It is the plainer chart of the two — that is the trade-off for being able to draw on it. Switch back
to TradingView for its drawing palette and indicator library.

### Qwen's drawing tools

The widget is a cross-origin iframe, so nothing the model draws appears on it — and per note 16b
§10 that turns out not to matter, because every drawing tool has an exact computable equivalent and
the note is explicit that *a mark which cannot become a number cannot be tested*. So Qwen draws in
numbers, in [drawings.js](server/drawings.js), and each object is re-measured against live candles every
run and reported back as a distance in ATR.

| Tool | Stored as | Reported each run |
| --- | --- | --- |
| Ray | A price, valid from a bar onward | Distance from price, above/below |
| Zone | `[low, high]` | Whether price is inside, else distance to the edge |
| Trendline | Two anchors → `price = a + b × bar` | Its value at the current bar, and touch count |
| Fib | Swing high/low | All five levels, and the nearest |

Three rules from 16b §8 are enforced rather than merely stated, because a model asked politely to
keep a tidy chart will not: **at most 8 objects per symbol**, **every object must be named**, and
objects carry a birth bar so they are rays rather than infinite lines. Anything price has left by
more than 4 ATR is flagged for deletion. Browse and delete them in the **Drawings** tab.

### Qwen's textbook

Your vault at `teach qwen basics/all basics of trading` is indexed at startup — 29 notes, 360
sections ([knowledge.js](server/knowledge.js)). It is far too large for a 4B context, so it is split two
ways:

- **Doctrine** — a compact card distilled from notes 22, 23b, 16b, 11 and 17: the rules that govern
  a decision. Injected into every run, never left to retrieval luck.
- **Lookup** — everything else, searched on demand. The model asks for one topic per run via
  `look_up` and the matching section arrives on the next run.

Point it elsewhere with `TRADING_NOTES=/path/to/notes npm start`. Search it yourself:

```bash
curl "http://localhost:3000/api/knowledge?q=position%20sizing%20ATR"
```

### All indicators, not just the drawn ones

The toolbar chips decide what is *drawn on the chart*. Autotrade computes the full set regardless —
a model deciding whether to risk money should not be reading a deliberately partial chart. Beyond
the eight chips: ADX/DMI, CCI, Williams %R, ROC, StochRSI, Keltner, Donchian, OBV, MFI, session
VWAP, floor pivots, a least-squares regression channel with R², Supertrend and Ichimoku.

The regression channel is there because 16b §3.3 calls it the objective version of a trendline —
a bar range determines it uniquely, and its R² says whether a straight line describes the move at
all, which a hand-drawn trendline never tells you.

### Qwen's memory

[qwen-memory.json](qwen-memory.json) is the file the model reads and writes. Managed by
[memory.js](server/memory.js), browsable in the panel's **Memory** tab, and plain JSON you can open and
edit yourself.

Reading works by injection — every run puts the relevant slice into the prompt. Writing works by
protocol: the model returns `remember` / `forget` / `resolve` arrays in its JSON reply, and
`applyWrites()` validates and applies them. It never touches the filesystem itself. Its reach is
exactly one file, in one shape, and every write is attributable to the run that made it.

| Kind | What it holds |
| --- | --- |
| `rule` | A standing instruction it follows every run. Pinned, never pruned. |
| `lesson` | Something it concluded from watching this market — the point of the exercise |
| `level` | A price that mattered, and what happened there |
| `observation` | Current conditions. Cheap and disposable |
| `prediction` | A falsifiable call with a horizon, written `open` and scored later |

Predictions are what make this learning rather than note-taking. The model writes one with a
direction, a price and a horizon; later runs get it back with the current price and close it as
`right`, `wrong` or `void` with a one-line lesson. Its running record is injected into every
prompt, so being wrong is something it has to look at.

Writes are capped at five entries per run, near-duplicates are dropped, and the file is pruned to
500 entries — rules and open predictions survive pruning, everything else ages out.

```bash
curl "http://localhost:3000/api/memory?kind=lesson"
```

`GET` to read, `POST` to add, `DELETE ?id=…` to remove one, `DELETE` alone to wipe everything but
the rules.

### Gold is a special case

Yahoo serves no spot XAUUSD candles (`XAUUSD=X` 404s), so Auto mode charts gold structure from
COMEX futures (`GC=F`) while the spot quote still comes from `api.gold-api.com`. Futures carry a
basis of a few dollars over spot. The chart read says so explicitly and tells the model to measure
levels only against the candles, because the gap between the two is not a move.

### Strategy mode

[strategy.html](public/strategy.html) is the playbook: names on the left, the whole document on the
right, and Qwen underneath whichever one is open.

**The list is names and nothing else.** That is the point — a one-line gloss beside twenty
names is how you end up trading something you never read. Open one and you get all of it: idea,
context, entry, stop, target, invalidation, the timeframes it applies to, and two sections most
strategy write-ups leave out.

**The documents are `brain-data/strategies/*.md`** — the same files
[brain/strategies.py](brain/strategies.py) already parsed. Nothing new was invented to hold
them, which is what makes a strategy here the same object the brain scores: the model writes a
`setup_tag` on every trade it opens, and that string is the only link between a document in a
folder and a result in the journal. The panel shows each one's record, or says plainly that
nothing has been traded under it yet.

[strategies.js](server/strategies.js) re-implements the parse rather than proxying
`/api/brain/strategies`, because the brain is Python, it is optional, and it can be down — a
mode whose entire content vanishes because an interpreter failed to start is a broken mode. The
documents always render; the brain's verdict is merged in when it happens to be up. The
frontmatter grammar is kept byte-identical to the Python side, since two parsers disagreeing
about what a document says would mean the page and the score describe different strategies.

**30 documents, written from the vault** at `Trading video to train/Summary of yt videios`,
grouped by who taught them: ICT's 2024 mentorship (11), the Order Flow Bootcamp (4), the PD
array series (4), SMC video notes (4), the VWAP value-area material (3), AwakeFX (2), and two
doctrine documents that gate everything under them — the no-trade conditions and the risk and
management rules.

**Every one of the 28 setups has executable code**, one system per document under the same name,
which is what lets Resources mode show the same list Strategy mode does with a verdict attached
to each row. The three generic baselines that used to sit in that list — a trend pullback, a
Donchian breakout, an RSI reversion — were never from the vault; they are engine fixtures now,
kept in `systems.BASELINES` for the test suite and shown nowhere.

Resources mode is scoped to **one chart at a time**: five symbols (BTCUSD, ETHUSD, XAUUSD,
EURUSD, GBPUSD) at 5m or 15m, picked at the top of the page. Press Start and all 28 are replayed
over that series in a single pass — 28 strategies in, 28 results out, each with its trade count,
wins, losses and win rate. Change the chart and the whole board changes with it, because a
verdict is only ever about the market it was measured on. Binance serves two years of 5-minute
crypto; Yahoo caps intraday at sixty days, so the gold and forex charts are a much smaller
sample and the page says so on the row.

Two sections in every document earn their place:

- **Not defined** — what the source never gave a rule for. "Displacement" is the gate on every
  trade in one method and is never quantified anywhere in eight lessons; "significant delta" is
  the whole signal in another and is judged by eye. These are the parameters you have to choose
  yourself, and a document that silently filled them in would be lying about its own source.
- **Conflicts** — where a source contradicts itself. One series anchors its fib from the
  absolute high in lesson 5 and explicitly *not* from the absolute high in lesson 3, and those
  select different entries on the same chart.

**Qwen gets the open document and nothing else.** Three messages per press, no transcript
carried between strategies — the same rule Dials mode follows, for the same reason: a
conversation that remembers the last strategy will answer about this one using the last one's
stop rule, and sound completely confident doing it.

The instruction that matters is that **the document is the authority**. A 4B model has read a
great deal of generic trading content and will pattern-match "order block" onto whatever it saw
most often — which is exactly the failure these notes exist to prevent, since half the terms
mean something different here than they do in the average video. It is told to say plainly when
the document does not cover something rather than fill the gap. Asked for a delta threshold and
a win rate that the absorption document does not contain, it answered:

```
The STRATEGY DOCUMENT does not say anything about an exact numeric delta threshold for
significant absorption, nor does it mention any win rate for this strategy.
```

Four presets — *Teach me this*, *How do I spot it?*, *When does it fail?*, *Quiz me* — plus free
text. A press takes about 20 seconds on qwen3:4b.

Add a strategy by dropping a markdown file in the folder, or scaffolding one:

```bash
python -m brain new "your strategy name"
```

### Dials mode

[dials.html](public/dials.html) is the selected chart on top and a deck of TradingView-style needles
underneath it. One button: **Summarize** takes a reading, draws it, then has Qwen describe that
chart against it. Press it again while it is running and it says **Stop** — the fetches and the
model stream are aborted, whatever has already arrived stays on screen, and the page is yours
again. A 4B model that has decided to think for two minutes should not hold the page hostage.

There is no chat column here and no transcript. Every press is a fresh three-message call — the
standing instructions, the reading taken seconds ago, and the question — so a summary can never
quote a needle from a different symbol or from ten minutes ago, which is exactly what a running
conversation beside a live instrument invites. Ask-anything lives in the chat pane on the main
page; this mode does one thing. The dials are drawn before the model is asked and are drawn
whether or not it answers: what the strategies scored is a fact, and it should not be hidden
behind a 4B model thinking for a minute, or behind Ollama being off.

#### Three tiers, and the middle one is yours

```
Summary                        one needle — the mean of the category needles
  Strategies  Indicators  News  Math  Other       five categories
    ema-stack  rsi  macd  sweep  hurst  …         52 dials, each with a switch
```

**52 dials**: 46 read the candles and are registered in [brain/dials.py](brain/dials.py); 6 read
the economic calendar and are computed in [newsbias.js](server/newsbias.js). By the time the page sees
them they are the same object — a name, a direction, a strength and a note — because there is no
reason for a news dial and a chart dial to be different things once they have been read.

| Category | What is in it |
| --- | --- |
| **Strategies** | The vault's price-action reads: structure and swing trend, sweeps and pools, fair value gaps, order blocks and breakers, the VWAP value area, displacement, channel breaks, pullback state |
| **Indicators** | What a chart package shows: EMA stack, 200 EMA, 50/200 SMA cross, ADX/DMI, Supertrend, MACD, RSI, Stochastic, CCI, Williams %R, momentum, Bollinger position, Keltner break, MFI, OBV |
| **News** | The strength box for each leg of the pair, the pairing rule, the last release that missed its forecast, what the forecasts ahead imply, and the blackout gate |
| **Math** | Statistics on the returns, each with a measure of whether it means anything: AR(1) regime, regression slope with its R², z-score, Hurst, efficiency ratio, drift t-statistic, runs test |
| **Other** | The bar itself and the clock: close position, wick pressure, runs of closes, opening gaps, volatility expansion, the day's open, the session so far |

Every dial is a switch. Click one and it leaves its category's average and the Summary
immediately — no refetch, because the readings are already in the browser and putting a network
round trip in the middle of "what if I ignored RSI" would be answering a question of arithmetic
by asking the server again. **all** / **none** on a category header does the same to the whole
group. Which dials you have switched off is remembered between visits, stored as the *off* list
so a dial added in a later version arrives switched on rather than silently missing.

A dial that had no opinion on this bar is still drawn, dimmer, **with the reason underneath** —
"no pool swept in the last 30 bars", "this feed carries no volume", "H 0.54, inside the deadband".
A deck full of "no opinion on this bar" is indistinguishable from a deck that is broken, and the
reason is what tells the two apart. It is also your dial to switch off whether or not it happened
to speak, and a deck that hid its silent members would rearrange itself under your hands between
readings.

#### Three things that made the deck look broken

All three were found by measuring what the deck actually said on a live EURUSD 5m chart, where
two thirds of it was silent at once.

1. **The last bar had never traded.** A feed pads a closed market — on a Friday night the forex
   series ends in six candles whose open, high, low and close are all the last print and whose
   volume is zero. Reading one is reading nothing: it has no range for `close-position` to divide
   by, it is neither an up candle nor a down one so `displacement` sees nothing, and
   `order-block` cannot find a close beyond anything. One bad bar, not thirty bad strategies. The
   reading is now taken on the last bar that *has* a range, and the payload says which bar that
   was and how many were skipped.

2. **The event reads only looked at the bar in front of them.** A sweep, a displacement, an
   immediate rebalance and a volume imbalance happen on a handful of bars out of two hundred.
   Asked only about the newest bar, a dial built on one abstains 95% of the time — exactly the
   "a dial that says nothing 99% of the time is broken" failure this module warns about. They now
   walk back over a window and **fade the strength by how old the event is**: a pool run four
   bars ago is still why price is where it is, and one that has aged out of the window stops
   being a reading rather than quietly becoming a weaker one.

3. **A silent dial could not say why.** `Abstain('this feed carries no volume')` is now a
   first-class return alongside `None`, and every shipped dial uses it — there is a test that
   fails if one of them abstains without a reason.

Spot forex from Yahoo carries no volume at all, so MFI, OBV and the three VWAP dials abstain on
those charts and say so. That is a fact about the data, not a bug to code around: a VWAP without
volume is a moving average wearing the wrong name.

Summary is the mean of the **category** scores rather than of every vote, so fifteen indicators
cannot outvote seven structural reads by being more numerous. A category with everything
switched off drops out of the Summary rather than sitting at zero. Score bands are TradingView's
own five, at the same cut points.

#### Strength, not just direction

A vote carries an optional strength in 0..1. RSI at 71 and RSI at 96 are both sells and they are
not the same claim; a dial that could not say so would have to pick one of two lies — either
every marginal read is a Strong sell, or no read ever is. The **direction owns the sign** and the
strength owns only the magnitude, so a read that returns the wrong sign on its own conviction
cannot invert its vote; the bug stays visible in the note instead.

Abstention is kept out of the average rather than counted as Neutral: "no view" and "the view is
neutral" are different readings, and averaging the first into the second is how a dial ends up
confident about a chart nobody could read. A needle resting on Neutral is a market opinion, and
showing one when nothing has read would be a reading nobody took.

#### One implementation of the arithmetic

[dialdeck.js](public/js/dialdeck.js) loads as a plain script in the page **and** as a CommonJS module in
the server, and both use it. Three places have to agree about what a set of readings adds up to:
the Python that registers the chart strategies, the server that merges the news dials into them,
and the browser that recomputes the whole deck every time you flick a switch. Two implementations
of an average that disagree by a tenth would be almost impossible to notice and would put the
Summary needle in a band it does not belong in.

The block handed to Qwen is built from the same aggregate the page is showing, switches included
— the model is told exactly what you are looking at, and nothing about a dial you turned off.

#### What Qwen can do here

It reads three blocks and may write on the chart.

- **DIALS** — the deck as it stands on screen, switches included.
- **CHART READ** — every indicator `market.js` computes, not the eight the toolbar draws: ADX,
  CCI, Williams %R, ROC, StochRSI, Keltner, Donchian, OBV, MFI, VWAP, floor pivots, regression,
  Supertrend and Ichimoku on top of the usual ones. A model asked to reconcile fifty dials
  against a chart should not be handed a deliberately partial chart.
- **NEWS BRIEF** and **YOUR DRAWINGS** — the strength box, and the objects already on this
  symbol re-measured against price now.

The dials name real levels — *bullish block at 1.16920*, *buy side swept at 4668.30* — and until
now those numbers went past in prose and were gone. A level worth naming is worth marking, so the
answer may end with a fenced `json` block asking for objects to be drawn or erased:

```json
{"draw": [{"type": "ray", "name": "swept high", "price": 4668.30, "from_bars_ago": 3}],
 "erase": ["d_mt4hh"]}
```

It is a **request, not an action**. It goes through `drawings.add` — the same validated path
Autotrade uses, with the same rules enforced in the module rather than in the caller: eight
objects per symbol, at most four changes per answer, every object named, every object born on a
bar, rays rather than infinite lines. Refusals are rendered in red under the summary rather than
swallowed, because a model that believes it drew something it did not will discuss a level that
is not on the chart. A stream you stop halfway applies nothing — half a request is not a request.

#### The three kinds of strategy

Adding a chart dial is a single entry — a function that gets the indicators and a bar index and
returns `Vote('buy' | 'sell' | 'neutral', note, strength)`. The full shape is in the module
docstring. This is a third kind of strategy and the distinction is the point:

| | returns | asked |
| --- | --- | --- |
| [brain/strategies.py](brain/strategies.py) | nothing — it is prose | scored against what the model tagged |
| [brain/systems.py](brain/systems.py) | a direction **and levels** | only on bars where it triggers |
| [brain/dials.py](brain/dials.py) | a direction, nothing else | on every bar, always |

All three hold the same ideas in their three forms: 30 documents, 28 executable systems, 46 dial
reads. What they are built from is [brain/patterns.py](brain/patterns.py) — the vault's shapes as
causal detectors — plus [brain/quant.py](brain/quant.py) for the statistical reads, and the
reduction is lossy in one direction on purpose. A dial pointing at Buy is not a setup and does
not become one by pointing harder; the tradeable form, with the levels and the gates, is the
system.

A breakout system is silent on 99% of bars and that is correct. A dial that is silent on 99% of
bars is broken — so they are separate registries, and a strategy written for one does not mean
the same thing in the other.

No dial can see the future, and it is checked rather than assumed: `python -m brain selftest`
reads every shipped dial at a bar with the later candles present and again with them removed, and
fails on any difference. A dial that peeks does not draw a broken needle — it drags a real one
with an opinion nobody can trace.

Where the work happens:

- Candles come from `market.js`, the same source as the chart, the model and the trade overlay —
  so the needles cannot end up describing a different series than the one on screen. 400 bars,
  raised from 200 when the dials arrived: a dial that needs 200 bars of warm-up abstains forever
  on a 200-bar series, and it looks exactly like a strategy with no opinion.
- `server.js` fetches them, posts them to the brain at `/dials`, scores the calendar alongside,
  and merges the two decks. It owns the candles.
- `brain/dials.py` owns the chart strategies, `newsbias.js` owns the news ones.
- `dialdeck.js` owns what they add up to, in the server and in the page.
- `drawings.js` owns what may be drawn; `POST /api/drawings` is the same validated path
  Autotrade has always used, lifted out so a mode that is not Autotrade can reach it.
- `dials.js` draws an arc and a needle at an angle it was given. No strategy logic in the browser.

While a reading is running the page says how long it has been thinking and how much reasoning has
arrived — qwen3 streams its chain of thought in a separate field, so the answer stays empty for as
long as it reasons, and a minute of an unchanging "thinking…" reads as a hung page rather than a
working one. The Stop button is next to it.

Symbol changes inside the TradingView widget are turned **off** here. The widget is a
cross-origin iframe, so a symbol picked in its own search box never reaches this page — the
chart and the needles would then be showing two different markets. The `<select>` in the toolbar
is the selection, and changing it clears any reading on screen. The switches survive: which dials
you trust is a property of you, not of the symbol.

### The news engine

[newsbias.js](server/newsbias.js) turns an economic calendar into currency strength, deterministically,
and hands Qwen a finished brief. It is built to the contract in the vault note *QWEN SPEC — News
Engine for zenin2*, which reconciles three video extractions into one method: the regime layer
(which way is this central bank going), the label layer (is this currency strong or weak now),
and the event layer (what are the fields, what just printed).

**Qwen does not do this arithmetic, and that is the whole point.** Scoring a strength box is sign
comparison across forty calendar rows; a 4B model will get some of those signs wrong, and it will
get them wrong silently and confidently. The errors land where they cost most, because the
*inverted* events — where a **lower** number is bullish — include some of the most watched
releases on the calendar. Every label, delta and score is computed in JS and the model reads the
result. It is the same division `analyst.js` already draws: the model states intent, the engines
decide what is allowed.

```
NEWS BRIEF — 2026-08-22T14:03:11Z

STRENGTH BOX          (a label holds until that currency's next high-impact release)
  WEAK    CAD   score -7
      ← CAD Ivey PMI 48.2 vs 51.1 fcst 51.4 prev [medium, SHOCKER]
  STRONG  JPY   score +4
  NONE     AUD, CNY, NZD
```

**Two axes, never collapsed.** `actual vs previous` answers "where is this economy heading" and
`actual vs forecast` answers "what did the market not already know". The sources disagree about
which to trade and neither is provably right, so both are computed and both are stored — the
strength box is built from the first with the second reported alongside it. Collapsing them would
delete the evidence needed to ever settle the question.

**Where the numbers come from.** Forex Factory's free weekly feed carries `forecast` and
`previous` and never carries `actual` — checked at the source, not assumed: every row of a week
already finished came back with the field absent, and the site's own calendar page answers a
scripted request with 403. A strength box cannot be built out of forecasts, so
[econcalendar.js](server/econcalendar.js) reads TradingView's economic calendar, which publishes actual,
forecast, previous and an importance rank in one document. News mode still shows the Forex
Factory wire; this feeds the scoring and nothing else, so a change to how the news *reads* cannot
quietly change what the dials *score*.

**Every threshold is ours.** No source gives a number for "weak", "strong", "shocker" or "roughly
equal", so each constant is named, exported and documented as ours with the reasoning attached —
the same convention `brain/patterns.py` uses for `DISPLACEMENT_ATR`. A backtest that is sensitive
to one of them has told you the edge was in the constant and not in the method.

The engine is pure: `score(calendar, { now })` fetches nothing and reads no clock of its own,
which is what makes the fifteen worked examples the videos hand over runnable as tests. `npm test`
runs them. Case 9 is the one that matters — a release where the source video's auto-caption drops
a minus sign and teaches the model backwards. If that test ever returns `CAD = strong`, a sign has
inverted somewhere and everything downstream of it is confidently wrong.

What it deliberately does not do: no entry, stop, target or size; no scoring of free-text
headlines; no central bank language reading. Each is a different and harder problem, and doing any
of them badly would poison a signal that works. And it produces **labels, not lessons** — if one
is ever promoted into the rule book it goes through the same three gates as anything else: enough
trades, an effect above 0.25R, and a permutation test at p ≤ 0.05.

## Files

| File | Purpose |
| --- | --- |
| [index.html](public/index.html) | Two-pane shell |
| [app.js](public/js/app.js) | Chart widget, watchlist, drag-to-resize divider, active symbol |
| [chat.js](public/js/chat.js) | Streaming chat client, strips reasoning output, header quote |
| [styles.css](public/styles.css) | Dark theme, split layout, mode pages, Auto mode |
| [server.js](server.js) | Static server, Ollama proxy, live-quote injection, mode APIs |
| [prices.js](server/prices.js) | Symbol routing and quote lookup |
| [page.html](public/page.html) | Mode landing page |
| [modes.js](public/js/modes.js) | The four-mode rail, shared by every mode page |
| [auto.html](public/auto.html) / [auto.js](public/js/auto.js) | Auto mode: toolbar, chart, feed, account, journal |
| [strategy.html](public/strategy.html) / [strategy.js](public/js/strategy.js) | Strategy mode: the playbook, and Qwen reading it with you |
| [strategies.js](server/strategies.js) | The strategy documents, parsed — same format the brain uses |
| [dials.html](public/dials.html) / [dials.js](public/js/dials.js) | Dials mode: selected chart, the three-tier deck under it, one Summarize button |
| [dialdeck.js](public/js/dialdeck.js) | What a set of dial readings adds up to — loaded by the server and the page |
| [newsbias.js](server/newsbias.js) | The news engine: calendar to currency strength, deterministically |
| [newsbias.test.js](test/newsbias.test.js) | The fifteen worked examples the source videos hand over — `npm test` |
| [econcalendar.js](server/econcalendar.js) | The economic calendar with the numbers that actually printed |
| [tradechart.js](public/js/tradechart.js) | Our own candles, so entry / stop / target can be drawn on them |
| [session.js](server/session.js) | The Autotrade session — the only thing that may wake Qwen |
| [market.js](server/market.js) | Candles and indicator math — the chart as numbers |
| [analyst.js](server/analyst.js) | One run: prompt, model call, then apply what it asked for |
| [paper.js](server/paper.js) | The paper account — sizing, fills, journal, metrics |
| [drawings.js](server/drawings.js) | Qwen's drawing tools, in computable form |
| [knowledge.js](server/knowledge.js) | The vault, indexed — doctrine card and on-demand lookup |
| [memory.js](server/memory.js) | Qwen's memory file — schema, recall, validated writes |
| `qwen-memory.json` | What it has learned |
| `paper-account.json` | Positions, journal, equity curve, archived runs |
| `qwen-drawings.json` | Its chart objects |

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

The cost of the hosted widget is that it is an iframe on TradingView's origin: the page cannot read
anything out of it and cannot draw anything into it. That is why the levels the user marks go into
Qwen's memory rather than onto the chart, and why showing a live trade needed a second chart —
[Lightweight Charts](https://tradingview.github.io/lightweight-charts/), which is free, open source
and renders in this page's own DOM, drawing candles this server supplies. See
[Seeing a trade on the chart](#seeing-a-trade-on-the-chart). Advanced Charts would collapse the two
back into one, since it is scriptable and supports shapes.

### If you later get access to the library

Drop the `charting_library/` and `datafeeds/` folders into this directory, then in
[index.html](public/index.html) swap the `tv.js` script tag for:

```html
<script src="charting_library/charting_library.standalone.js"></script>
<script src="datafeeds/udf/dist/bundle.js"></script>
```

and in [app.js](public/js/app.js) construct the widget with a datafeed (same option names otherwise):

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
