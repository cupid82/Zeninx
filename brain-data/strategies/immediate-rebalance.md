---
name: immediate-rebalance
title: Immediate Rebalance
source: ICT 2024 Mentorship — Lecture 17
markets: [NQ, ES]
timeframes: [15s, 1m, 5m, 15m, 1h, D]
setup_tags: [immediate-rebalance, rebalance]
tags: [continuation, ict, signal]
---

## Idea

An oversized candle whose **very next candle** trades all the way back to touch its origin. The
whole range has been redelivered with the opposite side, so it is now efficient — and the
algorithm has just tipped its hand about what it is going to do next.

Described as one of the purest reads available in price action: "like showing the hand of a
winning card hand in poker."

## Context

Works on **all timeframes**. Needs a directional premise already in place — this is a
continuation signal, not a reason to pick a direction.

## Entry — bearish case

1. A **single candle** delivers a big range lower with a lower close.
2. **That candle must be larger than the surrounding ranges.** It stands out against all the
   previous ranges on screen.
3. **The very next candle opens and trades all the way back up to touch that candle's low.**
4. As soon as the big candle closes, watch the next candle's open — get short there, or pyramid
   an existing short.

Bullish is the mirror: a large up-close candle, with the next candle trading back down to touch
its high.

## The validity window

**It is valid only if it happens on the NEXT candle. After that it is not.**

This is the rule that makes it mechanical, and it is the one most likely to be fudged. A
rebalance two or three candles later is a different event and does not carry the same meaning.

## Stop

Beyond the extreme of the oversized candle.

## Target

The next liquidity pool or inefficiency in the direction of the original candle. Expect
**speed, large range, one-directional** delivery — that is what the signal is predicting.

## Invalidation

The expected acceleration does not arrive. If the whole point of the signal is one-directional
speed and you get chop instead, the read has failed.

## The retail misread — important

**This is not a reversal.** Plenty of people read the candle-back-to-origin shape as exhaustion
because it resembles patterns in classic candlestick literature. It is the opposite: when you
are bearish, this is exactly what you want to see.

## Not defined

"Larger than the surrounding ranges" is never quantified — no ratio, no ATR multiple, no
lookback for what counts as surrounding. This is the one number you have to choose yourself and
write down as an assumption.
