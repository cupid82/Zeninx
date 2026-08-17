---
name: rejection-block
title: Rejection Block
source: PD Array A-Z — episode 4
markets: [EURUSD, XAUUSD, BTCUSD, NQ]
timeframes: [1h, 4h, D]
setup_tags: [rejection-block, wick-block]
tags: [reversal, pd-array, smc]
---

## Idea

At the very top or bottom of a move, find the candle with the longest wick. The **bodies** of
those candles are where the real volume is; the wick is manipulation. Price comes back, sweeps
the liquidity resting at the bodies, trades up into the wick's territory — and reverses.

## Where it lives — the outsider rule

Rejection blocks are found **exclusively on the outside of price action**: at the very top or
the very bottom of a move, at swing highs and swing lows. **Never in the middle of a range.**

They are respected most when price is making a **counter-trend move**.

## Construction

- **Bearish rejection block:** find the **highest candle** in a price run — specifically the one
  with the highest **open or close**. The block is that candle body's price level.
- **Bullish rejection block:** the **lowest candle** in the run, by lowest open or close.

The block is the **body**, not the wick. The wick is the territory above it.

## Entry

The trigger is what price does when it returns:

1. Price trades **above the candle bodies** (bearish case).
2. But **not above the wick**.
3. Price is now inside the long wick's territory — it has swept the liquidity at the bodies and
   is in the manipulation zone.
4. Enter short there.

Mirror for bullish: price trades **below the bodies but not below the wick**, then enter long.

## The trap being exploited

As price moves above the candle bodies it looks like a breakout. That is the point — breakout
traders go long and short stops get taken, and those fills are the counterparty for the real
move lower.

## Stop

Beyond the extreme of the wick. That is the boundary of the block's territory; past it, the
premise is gone.

## Target

The next liquidity pool in the direction of the reversal.

## Invalidation

Price trades **beyond the wick's extreme** and holds. The rejection block has failed.

## Not defined

No indicators anywhere in the source. No rule for how long a wick must be relative to its body,
how far into the wick price may travel before entry, risk-reward, or position sizing.

## Notes

The source's own framing is that trading is less about mastering every concept and more about
psychology and sticking to a small consistent toolset until you develop a feel for it. Take the
mechanical part of this document and treat the rest as commentary.
