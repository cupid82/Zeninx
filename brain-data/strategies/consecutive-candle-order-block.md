---
name: consecutive-candle-order-block
title: Consecutive-Candle Order Block
source: ICT 2024 Mentorship — Lectures 6, 7, 20
markets: [NQ, ES, EURUSD, XAUUSD]
timeframes: [1m, 5m, 15m, 1h, D]
setup_tags: [order-block, consecutive-ob, cc-order-block]
tags: [entry, order-block, ict]
---

## Idea

An order block is not the last down-close candle before a rally. It is **every consecutive
down-close candle** in that run, and the level is the **opening price of the earliest one** —
which is the change in the state of delivery.

Getting this wrong puts your level several handles from where the algorithm actually references,
which is why the source calls it out as first-time material his own private students had not
seen.

## Entry — bullish build

1. Find the down-close candle price returns into.
2. **Look left.** Is the candle immediately before it also down-close? And the one before that?
   Keep going until one is not.
3. **All those consecutive down-close candles are the order block.**
4. The anchor is the **opening price of the earliest (highest) of them**.
5. **Validation:** a later candle must **close beyond** that opening price. A wick through it is
   not enough.
6. Extend that opening price forward in time and enter when price returns to it.

Bearish is the mirror: consecutive **up-close** candles, anchored on the **lowest opening
price**. The principle in one line — the extreme opening price on the side facing the expected
move.

## The narrative check

Measure the range from the **opening price** (top) down to the **close of the lowest down-close
candle** (bottom).

**The bodies must hold the upper half of that range.** Wicks are allowed to do the damage; the
bodies' low must never be pierced. When that holds, you do not have to agonise over picking the
exact entry — anywhere in the upper half works.

## Stop

Below the low of the block, or the tighter wick-midpoint version from
[[turtle-soup-reversal]]: the consequent encroachment of the premium wick plus one or two ticks.

## Target

The next liquidity pool or inefficiency. Where a daily bearish order block frames the day, the
whole range between its opening price and its **mean threshold** (the midpoint of the block) is
tradeable and is a place to pyramid.

## Invalidation

- No candle ever closes beyond the anchor opening price. The block was never validated.
- Bodies close through the lower half of the block's range.

## The two disqualifiers

Stated together, and both matter:

- **Every up-close candle is not a bearish order block.** Context and bias decide.
- **An order block is never an island unto itself.** It needs a supporting PD array — in the
  worked example, the fair value gap below it that had already shifted momentum. That support
  is what makes those candles an order block at all.

## Midpoint terminology — do not confuse these

| Term | Midpoint of |
| --- | --- |
| **Mean threshold** | an **order block** |
| **Consequent encroachment** | a **gap, inefficiency, wick or volume imbalance** |
| **Equilibrium** | a **delivered range** |

## Priority when arrays conflict

- A fair value gap sitting **inside** an order block's range → **use the order block**.
- Choosing between a fair value gap and a hard price level (an opening price, a settlement) →
  **prefer the hard price level**, because gaps can legitimately stay open.

## Not defined

No limit on how many candles may chain into one block. "Consolidation" is never formalised
anywhere in the series. Still no formal swing high/low definition.
