---
name: order-block-continuation
title: Order Block Continuation (the second trade)
source: AwakeFX ICT/SMC — Lesson 6 (Shane)
markets: [ES, EURUSD, XAUUSD]
timeframes: [5m]
setup_tags: [ob-continuation, order-block-continuation, continuation]
tags: [continuation, order-block, ict]
---

## Idea

Once the reversal has run and a trend is established, each fresh break of structure in the
trend direction leaves a new order block behind it. That block is the second trade of the day —
the same logic as the reversal entry, but taken with the move instead of against the sweep.

This is the highest-R lesson in the series and also the only one with no counter-examples in
it, which is worth remembering when weighing it.

## Context

Requires a trend already running — normally the aftermath of
[[sweep-displacement-reversal]]. This is not a standalone setup; without an established
direction, every up candle looks like a bearish order block and none of them are.

Same session windows, same 5-minute execution chart.

## Entry

1. Wait for a **fresh break of structure** in the direction the trend is already going.
2. Check that the move which broke it showed **displacement** — 1-3 large-bodied candles,
   minimal overlap. A slow break does not qualify.
3. Mark the **new order block** created at that break: the last opposite-close candle (or run
   of consecutive opposite-close candles) before the impulse, drawn **open to close, bodies
   only**, extended right.
4. Enter at the **open / top of the body** when price returns to it.

Strongest version is when the order block contains a fair value gap — enter one tick into the
gap where it sits inside the block.

## Stop

Below the **body** of the order block for a long, above it for a short.

Note the series uses three different anchors across its four examples — below the low, below
the body, above the fair value gap — producing three different R multiples for what it calls
the same setup. Below the body is the version stated for this specific entry.

## Target

2R, or the next liquidity pool in the trend direction. Move to breakeven once working.

Stop after two trades. The stated routine is one reversal and one continuation on a good day —
"two are done for the day".

## Invalidation

- Price closes back through the far side of the order block. The block was not defended.
- The break of structure happened without displacement — this is a drift, and the block it
  leaves is not a block.
- The higher-timeframe trend has already reversed. A continuation entry against a completed
  reversal is just a late counter-trend trade.

## Not defined

No rule for how many consecutive candles may form one block, no threshold for the displacement
gate, and no guidance on which stop anchor to use when the three disagree — which they do, in
the source's own examples.

## Evidence

4 worked trades, 4 winners, 0 losses, 0 refusals. R figures quoted: 4.5R, 2.7R, and roughly 10R
combined across the lesson. All hindsight annotation on replayed charts. No win rate or sample
size given anywhere in the series.
