# Qwen's brain

The Node app is the body: it reads charts, places paper trades, keeps the record.
It has no memory of *why* anything worked.

This is the part that learns. It reads the trading record back, works out what it
actually teaches, and hands the model a short brief before each run.

```bash
python -m brain demo
```

That runs a full learning cycle on invented trades in a temporary directory and
prints what comes out. Nothing real is touched. It is the fastest way to see the
whole thing work before your own account has enough history.

---

## The one idea

**A lesson is a claim, and a claim needs evidence.**

The failure mode of a self-improving agent is not that it fails to learn. It is
that it learns too eagerly: it looks back at six trades, finds a pattern, writes
it down as a rule, and from then on trades a coincidence with total confidence.
Do that weekly for a month and the rule book is a list of superstitions, each one
with "evidence" attached, and the agent is getting worse in a way that is very
hard to see from the inside.

So nothing the brain notices reaches the model until it clears three gates:

| gate | default | why |
| --- | --- | --- |
| enough trades | 5 to notice, 8 to promote | expectancy on three trades has a standard error wider than any effect worth acting on |
| a big enough difference | 0.25R | smaller than this is not worth a line of a 4B model's context |
| a permutation test | p ≤ 0.05 | how often would a gap this size show up if the label meant nothing? |

Most things it notices die at one of those three. That is the point.

And promotion is not permanent. Every active rule is re-measured on every cycle
against the whole record, and retired automatically when the edge goes — with the
reason written down. An agent that cannot un-learn is worse than one that never
learned.

---

## Where this came from

Two videos you sent. I could only retrieve their **titles** — YouTube does not
serve transcripts to a fetch, so I did not see the contents, and what follows is
built from the titles plus the underlying published methods. Correct me where it
diverges from what they actually say.

**"How To Build A Self-Improving AI Trading Agent"** — the loop: record → reflect
→ lesson → rule → applied next run → measured. That is `mistakes.py` → `rules.py`
→ `brief.py`.

**"How I Develop Trading Strategies | Permutation Tests and Trading Strategy
Development with Python"** — this is the [Neurotrader MCPT
method](https://github.com/neurotrader888/mcpt). It is the rigorous half, and
without it the first half quietly rots. It appears here twice:

- **Label permutation** gates every rule. Shuffle which trades carry the label a
  few thousand times; if a gap this big turns up in a fifth of the shuffles, the
  label did not cause it.
- **Bar permutation** validates strategies against price data. Decompose OHLC
  bars into their relative moves in log space, shuffle those across time, rebuild
  a synthetic series with the same bar statistics and no serial structure, run the
  strategy on it. A strategy that scores as well on shuffled markets as on the
  real one has found the shape of the data, not an edge in it.

There is a test that captures the whole philosophy — `test_buying_and_holding_shows_no_edge`.
Buy-and-hold makes money on a rising series and still fails the test, correctly,
because it scores identically on every shuffled version of that series. Profit is
not evidence of skill.

---

## Commands

```bash
python -m brain demo                 # see it work on invented trades
python -m brain reflect              # run a learning cycle over your journal
python -m brain brief XAUUSD 15      # exactly what the model would be told
python -m brain rules                # the rule book and where each rule stands
python -m brain mistakes             # what keeps going wrong, and what it cost
python -m brain record               # the account, in R
python -m brain strategies           # documents and how each is doing
python -m brain new "sweep reversal" # scaffold a strategy document
python -m brain serve                # HTTP on 127.0.0.1:8077
python -m brain selftest             # 117 tests
```

Every command takes `--json`.

---

## The strategies, in code

[patterns.py](brain/patterns.py) is the layer the vault's methods are actually built out of.
Every strategy in the notes is assembled from about ten shapes — a fair value gap, an order
block, a sweep, displacement, a shift in market structure, a volume imbalance, an immediate
rebalance, relative equals, a low volume node, the VWAP value area — and none of them existed as
code. `systems.py` and `dials.py` are written on top of it rather than each re-deriving what an
order block is.

**The undefined values are the point.** The sources are rigorous about what they never
quantified, and those gaps are load-bearing: "displacement" gates every trade in the AwakeFX
method and is never given a number in eight lessons; ICT declines to define "relative equal" at
all — *"I'm not going to tell you that"*. Filling those in silently would be the worst outcome
available, because the strategy would look mechanical while resting on a number nobody stated.
So each is a module constant with the reasoning attached, and it is documented as **ours** rather
than the source's:

```python
DISPLACEMENT_ATR = 1.5      # "1-3 large decisive candles" — never quantified
EQUAL_TOLERANCE_ATR = 0.15  # ICT: "I'm not going to tell you that"
REBALANCE_SIZE_MULTIPLE = 1.8  # "larger than the surrounding ranges"
```

Change one and every strategy built on it changes its mind consistently. A backtest that is
sensitive to the change has told you the edge was in the constant, not in the method.

**What the candles cannot give you.** Absorption and the confirmation half of the low volume node
want the aggressor side of every print — delta by price, CVD, footprint, passive orders reloading
on a heatmap. That is tick data with a buy/sell tag, and this app has OHLCV candles.
`low_volume_nodes` finds the *location* honestly from candle volume; `bar_delta` and `cvd`
estimate the split from where each bar closed inside its own range and are named as proxies
everywhere they appear. A candle-derived delta is a guess with a formula attached — good enough
to rank bars against each other, and not the footprint. Read anything built on it as "the shape
was there", never as "the aggression was there".

The session-timed strategies — the opening range midgap, first presentation, Power Three, the
macro windows — are computable, because candles carry a UTC open time and `patterns.calendar`
turns those stamps into New York wall-clock minutes. Two limits are stated rather than hidden:
the US daylight-saving rule is applied as it has stood since 2007 to every year including earlier
ones, and a series with no usable `time` reports no calendar at all, which makes every session
strategy stand aside rather than fire on a made-up clock. Each system carries a `needs` line —
"1-minute candles from a market that opens at 09:30 New York", "a market that closes" — and
Resources mode prints it beside a run that produced no trades, so an empty row reads as "wrong
data" rather than "no edge".

Two guarantees are tested rather than trusted: no detector and no system can see the future
(every one is run over a full history and a truncated copy, and the answers at shared indices
must match), and no system may return a stop the live account would refuse.

### The one that surprised me

*The system names in the two tables below are the ones in use when the runs were made. Systems
are now named after the document they are the code form of, so `sweep-reversal` is
`sweep-displacement-reversal`, `ob-continuation` is `order-block-continuation` and `turtle-soup`
is `turtle-soup-reversal`; the code and the numbers are unchanged. `trend-pullback` is now an
engine fixture rather than one of the vault strategies.*

Every system loses money on 15-minute BTC once costs are charged — including the two baselines
that shipped before any of this. At **zero cost they are roughly break-even**; with the engine's
5bp commission and 2bp slippage they run −0.16R to −0.63R per trade. The drag is not incidental,
it is the whole result:

| | with costs | zero cost | drag |
| --- | --- | --- | --- |
| trend-pullback | −0.314R | −0.020R | −0.294R |
| sweep-reversal | −0.230R | +0.000R | −0.230R |
| ob-continuation | −0.160R | +0.036R | −0.196R |
| immediate-rebalance | −0.252R | +0.031R | −0.283R |

The arithmetic is unremarkable once you look: risking 1% with a ~1.5 ATR stop on a series whose
ATR is ~0.3% of price puts the position at roughly 2× the balance, so 7bp round-trip is ~0.2R
before the idea has done anything.

**Costs are charged per market, and that is not a detail.** A basis point is a fraction of
*price*; a stop is a fraction of *volatility*, and the two are not comparable across
instruments. On 5-minute candles BTCUSD has an ATR of 12.5bp of price and EURUSD has 1.6bp — so
the crypto schedule charged on forex costs about eight times what it costs on crypto, measured
against the risk of the trade it is charged on. Doing that produced a 3.5% win rate on EURUSD
and GBPUSD, which was the fee schedule talking and not the strategies. `backtest.MARKET_COSTS`
now holds one entry per class — crypto, forex, metal — each a retail estimate, each documented
as ours, and each argued with rather than discovered later. This is the note the vault's own material keeps making — four
of seven videos flag that ignoring costs flips profitable systems negative — arriving on
schedule.

The same systems on daily candles go positive on 7 to 34 trades, which is not evidence of
anything and the brain's own verdict says so. Turnover is the variable.

### And the permutation test

100 shuffles per system, 8,000 bars of BTCUSD 15m, costs charged. The question is not "did it
make money" — none of them did — it is **does this need the real order of the market at all**.

| system | real | shuffled mean | percentile | p |
| --- | --- | --- | --- | --- |
| turtle-soup | −13.3R | −45.8R | 96.0 | **0.050** |
| immediate-rebalance | −26.4R | −38.0R | 75.0 | 0.257 |
| ob-continuation | −12.3R | −15.4R | 60.0 | 0.406 |
| sweep-reversal | −9.5R | −1.5R | 8.0 | 0.921 |
| trend-pullback | −53.0R | −27.6R | 3.0 | 0.970 |

**Nothing here is tradeable and turtle-soup is not an exception.** It clears the gate on the
narrowest possible margin — p is exactly at the threshold, and at 100 permutations the
resolution is `(1+count)/(1+N)`, so that is four shuffles beating it and one more would have
failed it. Five systems were tested at α=0.05, which puts the chance of at least one false
positive near 23%; one pass at exactly 0.05 is about what testing five things buys you. Re-run
it at 1,000+ permutations before treating it as anything.

What the pass *would* mean if it survived that is narrow and worth stating precisely: turtle
soup loses less on the real market than on shuffled copies of it, so it is reacting to genuine
serial structure. It is still losing. Detecting something real and having an edge are different
claims, and only the second one pays.

The two at the bottom are the more interesting rows. `trend-pullback` and `sweep-reversal` do
*worse* on the real market than on shuffled ones — 3rd and 8th percentile. That is not noise
around zero, it is a hint they are systematically on the wrong side of real structure, which is
a different and more fixable problem than having no edge.

## Adding strategies

Write markdown into `brain-data/strategies/`. Any of the documents already in that folder is a
worked example — [pullback-mastery.md](brain-data/strategies/pullback-mastery.md) is a short one.

```markdown
---
name: liquidity-sweep-reversal
markets: [XAUUSD, BTCUSD]
timeframes: [15m]
setup_tags: [sweep-reversal, liq-grab]
tags: [reversal]
---

## Idea
## Entry
## Stop
## Target
## Invalidation
```

**`setup_tags` is the load-bearing field.** Qwen writes a `setup_tag` on every
trade it opens, and that string is the only link between a document in a folder
and a result in the journal. Matching is deliberately loose — `sweep-reversal`,
`Sweep Reversal` and `sweepreversal` all land on the same strategy.

Get it wrong and the strategy can be read but never scored. `python -m brain
strategies` lists every setup tag in the journal that no document claims, which
is how you catch it.

---

## What it detects

Every detector fires on facts the market wrote — excursions, exit reasons,
timestamps — never on the model's own account of its reasoning, which is the
least reliable data in any journal.

| code | fires when |
| --- | --- |
| `gave_back_winner` | reached +1.5R or better, closed at or below breakeven |
| `stop_too_tight` | stopped out after going 1R in favour |
| `broke_rules` | the model marked it as outside its own rules |
| `no_target` | opened with no target price |
| `poor_rr` | planned reward:risk below 1.0 |
| `near_miss_win` | won, but drew down past −0.8R first |
| `revenge_entry` | opened within 30 minutes of a loss closing |
| `overtrading` | one of 3+ trades in an hour that lost money together |
| `losing_*` | a symbol, setup or direction that loses reliably |

Thresholds are all in [config.py](brain/config.py) with the reasoning next to
each one.

---

## Files

| file | what it does |
| --- | --- |
| [config.py](brain/config.py) | every path and threshold, with the reasoning |
| [jsonstore.py](brain/jsonstore.py) | atomic reads and writes; never leaves a broken file |
| [models.py](brain/models.py) | Trade, Mistake, Rule, Strategy, Lesson |
| [journal.py](brain/journal.py) | reads the Node record — **read-only, always** |
| [stats.py](brain/stats.py) | expectancy, drawdown, Wilson intervals, bootstrap |
| [permutation.py](brain/permutation.py) | the two permutation tests |
| [mistakes.py](brain/mistakes.py) | the detectors and what each becomes |
| [rules.py](brain/rules.py) | propose → promote → retire |
| [strategies.py](brain/strategies.py) | parse documents, attach trades, score |
| [patterns.py](brain/patterns.py) | the vault's shapes as causal detectors — FVG, order block, sweep, displacement, structure shift, volume imbalance, immediate rebalance, LVN, VWAP value area, AR(1) |
| [systems.py](brain/systems.py) | 28 executable strategies, one per document, replayable |
| [dials.py](brain/dials.py) | one bar, many opinions, averaged into a needle — 46 strategies in 4 categories, each able to say why it is quiet |
| [quant.py](brain/quant.py) | the statistical reads — regression, Hurst, z-score, efficiency ratio, drift t, runs test — each with a measure of whether it means anything |
| [retrieval.py](brain/retrieval.py) | BM25, so the right lesson surfaces |
| [reflect.py](brain/reflect.py) | one learning cycle |
| [brief.py](brain/brief.py) | the block the model reads |
| [service.py](brain/service.py) | HTTP for the Node app |
| [tests.py](brain/tests.py) | 188 tests |

Written to: `brain-data/rulebook.json`, `mistakes.json`, `cycles.json`,
`strategy-index.json`.

**`paper-account.json` is never opened for writing anywhere in this package.**
There is a test that asserts the file is byte-identical after two full cycles.

---

## Design notes

**Pure standard library.** No numpy, no pandas, no pip. Nothing to break on a
machine that has not been touched in a month. The permutation tests run in about
a second; 2000 shuffles of a trade cohort is not work that needs a C extension.

**Idempotent.** Running a cycle twice on the same journal produces the same book.
Rule ids are derived from what the rule is *about*, not randomly, so evidence
accumulates across cycles instead of resetting — and the permutation seeds are
fixed, so a conclusion that changes means the data changed.

**Echoes are dropped from the brief.** The same fault is tested at several scopes
on purpose — "you give back winners" and "you give back winners on gold" are
different fixes. But when both clear the bar on essentially the same trades, only
the sharper one is printed. In the demo this takes six rules down to three
distinct lessons.

**Lexical retrieval, not embeddings.** An embedding model would rank paraphrase
better. It would also be a second model resident next to qwen3:4b on a machine
already spilling half of it to CPU. Trading language is narrow and repetitive —
"sweep", "ADX", "XAUUSD", "stopped out" — which is what BM25 is good at.

---

## Wiring it into the Node app

Not done — the brain is standalone so far, and an inert brain is honest about
being inert. When you want it live, it is two changes.

Run the service:

```bash
python -m brain serve
```

Then in [analyst.js](server/analyst.js), fetch the brief and add it to the context array
that is already being assembled:

```js
let brainBrief = '';
try {
  const res = await fetch(
    `http://127.0.0.1:8077/brief?symbol=${encodeURIComponent(symbol)}&interval=${interval}`,
    { signal: AbortSignal.timeout(2000) },
  );
  if (res.ok) brainBrief = (await res.json()).text;
} catch {
  // The brain being down must never stop a run — the model just trades
  // without its own history, which is where it started.
}
```

and slot `brainBrief` into the `context` array just after `knowledge.DOCTRINE`.

Then run a cycle after trades close — either `POST /reflect`, or on a schedule.

Say the word and I will wire it up and verify it end to end.
