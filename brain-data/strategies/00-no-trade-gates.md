---
name: 00-no-trade-gates
title: No-Trade Gates
source: Doctrine — assembled across the vault
markets: []
timeframes: []
setup_tags: [no-trade, stand-aside]
tags: [doctrine, filter, risk]
---

## Idea

Not a setup. This is the list of conditions under which **no strategy in this library applies**,
assembled from every source in the vault. Each one is a hard gate: if it fires, the answer is to
stand aside, regardless of how good something on the chart looks.

Three separate teachers arrived at the same conclusion independently, which is the strongest
signal in the whole corpus: **most bars are not tradeable, and the discipline is in the
refusing.**

## The gates

### Structural

- **Both directions are framable.** If you can narrate a convincing case for up *and* down, it is
  50/50 and by definition not high probability. High probability is defined as the *absence* of
  one of them being true. When you reach this conclusion, turn the charts off.
- **The model's entry array was never traded to.** No entry existed. This is not a missed trade
  and it did not lose money.
- **The range is too small.** The move must be able to give at least 20 handles so you can take
  10-15 out of it. Below that, no trade. (NQ figures.)
- **Price is sandwiched between two opening gaps** — "no man's land".
- **Price has gone off script.** It stops behaving the way the arrays predicted. Sit still; this
  is not an invitation to trade something else.

### Condition

- **The opening gap is anemic** — under 30-40 handles from the previous settlement. Stand aside
  until 10:00 and wait for the Silver Bullet. **This overrides any setup, including a valid fair
  value gap.**
- **No clear condition.** Where a classifier is used, `no_clear_condition` is a first-class
  answer and will be the most common one. Forcing a three-way classification when the honest
  answer is unclear is how bad trades get manufactured.
- **The regime label is neutral.** An AR(1) coefficient inside the deadband, or with R² below
  the floor, means no exploitable serial structure. No trade.
- **No planned condition triggered.** If none of the if-then branches you wrote before the
  session fired, take no trade. "I had no edge really. I just had no place to trade at."

### Delivery quality

- **One-sided grind** — continuous march in one direction with no meaningful retracements.
- **Stilted or lethargic** — compressed, runs a little then chops, runs a little then chops.
- **Excessive overshoot** — levels not respected cleanly, and you keep asking how far past this
  it will go.
- **Ugly retracements** — no single clean inefficiency to work from.
- **Seek-and-destroy** or otherwise fickle delivery.

The test underneath all five: you need to be able to buy *and* sell in the same session. If you
cannot swing both ways, it is not an environment you should be in.

### Location

- **Order flow signal without a location.** Confirmation at a level you did not pre-mark is a
  low-quality trade *even when the read is correct*. Context, Location and Confirmation — all
  three, or nothing.
- **Wrong side of a balance range.** Do not short at the range low or go long at the range high
  unless it breaks **and shows acceptance** beyond.
- **LVN on the wrong side of context.** Long inside a supply zone, or short inside demand, is the
  low-probability version of a good setup.

### Calendar

- **CPI, PPI, NFP at the moment of release.** Do not trade the release. Wait for the opening
  bell. Do not frame pre-09:30 liquidity on those days. Never try to read the number — one source
  reports being right on direction maybe twice in a year.
- **FOMC at 14:00 and 14:30.** Manual intervention, described as a controlled demolition.
  Untradeable. If you are in something, be out by ~15:15.
- **Fed chair speaking.** Whatever the initial move gives you is usually the fake one.

## The trap this list exists to prevent

**Do not switch models because yours had no setup today.** Watching another method work on a day
yours was silent, and concluding the other one is better, is the single most expensive thought
available. You are trying to force your model to be present in every session, and that is the
actual problem.

The reframe: a no-trade day has no losing trade, no commission, and buys patience.

## The two numbers worth remembering

- **80%** — your chance of *not* making money on a day you started without a predetermined draw
  on liquidity.
- **~80%** — the share of the time the market is balanced rather than trending.

## Practical

Type this at the top of your notes and on your chart:

> **I do not have to trade today.**

Before you close a session, write down the levels you expect price to draw to next session. If
you do not have them, you do not have a reason to be at the charts.
