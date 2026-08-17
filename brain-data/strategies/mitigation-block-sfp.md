---
name: mitigation-block-sfp
title: Mitigation Block / Swing Failure Pattern
source: PD Array A-Z — episode 2
markets: [EURUSD, XAUUSD, BTCUSD, NQ]
timeframes: [1h, 4h, D, W]
setup_tags: [mitigation-block, sfp, swing-failure]
tags: [reversal, pd-array, smc]
---

## Idea

A swing failure pattern: price makes a move, retraces to form a swing point, moves again and
**fails to take that point out**, then rejects. The level is where institutions who were caught
on the wrong side get to exit at break-even — to *mitigate* — when price returns.

The difference from a breaker: a breaker takes the liquidity out. A mitigation block fails to.

## Construction

### Bearish mitigation block

1. Price makes a **down move**.
2. A retracement up creates a **swing high**.
3. Another move down.
4. A move back up that **fails to take out that previous swing high**.
5. Rejection lower.

The block is the **down candle at the previous low**.

### Bullish mitigation block

Mirror: move up, retracement down creating a swing low, move up, a move down that **fails to
take out that low**, then continuation higher. The block is the **up candle at the previous
high**.

## Body vs wick

The same rule that governs every array in this series:

- Wick **overlaps a fair value gap** → use the **wick** as the sensitive level.
- Wick does **not** overlap an FVG → use the **body**.

## Entry

The block is most effective when price **closes** above the high (bullish) or below the low
(bearish) of it, rather than just wicking through.

Once that close is established, look for a **short-term return** to the mitigation block, or to
whichever arrays overlap it, and enter there in the intended direction.

## Stop

Beyond the far side of the block.

## Target

The next liquidity pool in the direction of the move.

## Invalidation

Price closes back through the block in the opposite direction — the mitigation did not hold.

## Confluence is the whole point

The strategy is **significantly stronger** when the mitigation block overlaps other PD arrays:

- A **fair value gap** — the strongest pairing.
- An **order block** from a previous leg of price action.

> The more PD arrays that overlap at the same spot, the stronger the defence at that level.

A lone mitigation block with nothing stacked on it is the weak version of this trade.

## Timeframe strength

Patterns on **weekly and daily** charts are stronger, because they represent larger institutional
orders. This is stated as a general rule for the whole array family, not just this one.

## Not defined

How close the failed attempt must come to the swing point. How long the "short-term return"
window is. No stop distance, target ratio or sizing anywhere in the source.
