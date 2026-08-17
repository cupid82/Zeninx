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

## Adding strategies

Write markdown into `brain-data/strategies/`. There is a filled-in example at
[EXAMPLE-trend-pullback.md](brain-data/strategies/EXAMPLE-trend-pullback.md).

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
| [dials.py](brain/dials.py) | one bar, many opinions, averaged into a needle — **empty registry** |
| [retrieval.py](brain/retrieval.py) | BM25, so the right lesson surfaces |
| [reflect.py](brain/reflect.py) | one learning cycle |
| [brief.py](brain/brief.py) | the block the model reads |
| [service.py](brain/service.py) | HTTP for the Node app |
| [tests.py](brain/tests.py) | 154 tests |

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

Then in [analyst.js](analyst.js), fetch the brief and add it to the context array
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
