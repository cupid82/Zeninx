---
name: inversion-fvg-continuation
title: Inversion Fair Value Gap Continuation
source: ICT 2024 Mentorship — Lectures 2, 17, 18, 20
markets: [NQ, ES]
timeframes: [15s, 30s, 45s, 1m]
setup_tags: [inversion-fvg, ivfvg, inversion]
tags: [continuation, fvg, ict]
---

## Idea

A fair value gap that price has traded through and then back through reverses its role: a
bullish gap that fails becomes resistance. Trading the retest of that flipped level is a
continuation entry, and it is also the standard way back in after being stopped out.

## The lifecycle

A single gap moves through states, and which state it is in decides how you trade it:

1. Price trades **down into it** and springs higher → **discount array** (support).
2. Price trades **below it** → **inversion FVG** (now resistance).
3. Price trades back **above it** → **reclaimed bullish FVG** (support again).

Classification follows **role and narrative, not shape**. A three-candle gap is only the raw
material. The distinction that decides between inversion and reclaim: a reclaim requires price
to return to it **and displace away from it**. Wicks through it alone are not a reclaim.

Colour it grey while you are waiting to see which it becomes.

## Entry — the full sequence

1. Price trades **up into** the gap.
2. It **rejects** and works the **lower half**.
3. **The body must never close back above the midpoint.** A wick may.
4. Ideal: the wick reaches to or just below **consequent encroachment**, then leaves.
5. Once price **displaces out** of the inversion gap, drop to a lower timeframe —
   **15-second, 30-second or 45-second**.
6. Take **the very first fair value gap** that forms on that timeframe.
7. Enter via IOFED — see [[iofed-breakaway-gap]].
8. Target the next sell-side liquidity or inefficiency.

## Stop

Beyond the inversion gap's far boundary, or beyond the lower-timeframe gap you actually entered
on, 1-2 ticks.

## Target

The next liquidity pool or inefficiency in the direction of the displacement.

## Invalidation

**A body closing back above the midpoint** (bearish case). That is the single stated
disqualifier and it is a body rule, not a wick rule.

## Re-entry after a stop-out

This is the documented way back in when you were stopped out **in profit** but the idea is
intact:

1. Do **not** tighten the stop until the second stage of redistribution (or reaccumulation, if
   long) has begun delivering. Tightening early is what caused the stop-out in the worked
   example.
2. Wait for price to return to an inversion fair value gap inside the model.
3. Re-enter there.
4. Once price confirms you are on side, pyramid.
5. Take partials, trail the balance.

## Not defined

No rule for how far a wick may exceed the midpoint before the setup dies. No criteria for when
the "second stage of redistribution" has begun delivering. The re-entry rule assumes an
inversion gap is available and offers no fallback if there is not one.
