---
name: breaker-unicorn
title: Breaker Block and the Unicorn
source: PD Array A-Z — episode 3
markets: [EURUSD, XAUUSD, BTCUSD, NQ]
timeframes: [15m, 1h, 4h, D]
setup_tags: [breaker, unicorn, breaker-block]
tags: [reversal, pd-array, smc]
---

## Idea

A breaker forms when price takes out **both** a liquidity high and a liquidity low. The traders
who bought the leg that took the high — right before it crashed — are trapped, and the breaker
is the level where they get a chance to exit at break-even. That exit is what holds price there.

## Construction

### Bearish breaker

1. Price makes an **up move**, creating a swing high.
2. Price moves **down**, creating a swing low.
3. Price moves **up again** and takes out the previous swing high.
4. Price then **drops aggressively** and takes out the previous swing low.
5. The **down candle(s) within that initial up move** become the bearish breaker when price
   returns to them.

### Bullish breaker

1. Price creates a low, then a swing high.
2. Price drops and **takes out the initial low**.
3. Price moves immediately higher, **displacing above the previous swing high**.
4. The **up candle(s) within that initial down move** become the bullish breaker.

A breaker block is defined by **consecutive candles of the same direction** — highlight the run,
not a single candle.

## The Unicorn

The most important confluence in the source: **a breaker block and a fair value gap overlapping
at the same price level.** That overlap makes the array significantly stronger, and it is what
the setup is named for.

Volume imbalances can be treated the same way as FVGs when looking for the overlap.

## Body vs wick — which level to watch

- If the **top of the wick overlaps with a fair value gap**, the wick is the sensitive area.
- If the wick does **not** overlap an FVG, use the **candle body** as the level. The orders in
  the wick are most likely already mitigated.

## Mean threshold

The **50% mark of the candle bodies only**, excluding wicks. It is an early warning: ideally
price does not close past it. A small close past does not automatically invalidate the argument,
but it is a downgrade.

## Confirmation

A breaker is technically active as soon as price **wicks past** the necessary high or low. A
candle close beyond it is a nice confluence but is **not strictly required**.

Note this differs from [[turtle-soup-reversal]], where bodies are mandatory. Different sources,
different thresholds — do not mix them.

## Entry

When price returns to the breaker, at the body (or wick, per the rule above), ideally where it
overlaps a fair value gap.

## Stop

Beyond the far side of the breaker block.

## Target

The opposing liquidity — the pool on the other side of the range.

## Invalidation

Bodies closing decisively through the block, or price accepting past the mean threshold and
staying there.

## The hard requirement

**A breaker on a low timeframe (1m, 5m) is useless unless it aligns with a higher-timeframe
bias** — weekly, monthly or daily PD arrays. Establish the narrative from higher-timeframe order
blocks first, then look for the breaker on the lower timeframe to confirm the entry.

## Not defined

How many consecutive candles may form one block. How aggressive the drop in step 4 must be. How
far past the mean threshold is too far.
