---
name: turtle-soup-reversal
title: Turtle Soup (the real one)
source: ICT 2024 Mentorship — Lecture 8
markets: [NQ, ES, EURUSD, XAUUSD]
timeframes: [1m, 5m, 15m, D]
setup_tags: [turtle-soup, turtle-soup-reversal, stop-run-reversal]
tags: [reversal, liquidity, ict]
---

## Idea

Two elements only: **buying below old lows, or selling above old highs.** That is the entire
definition. Everything else is context for deciding when to do it.

This is not the *Street Smarts* version. Raschke and Connors fade a 20-day high breakout back
into the range for a small objective; the name was borrowed and the method was not. Background:
the original Turtle traders' 20-day breakout system had a strike rate under about 38%, which is
what made the other side of it interesting.

## Form 1 — change in the state of delivery (the reversal)

The hard one, and the one this document is mainly about.

1. Price takes out liquidity above a swing high (or below a swing low).
2. It trades into a **premium array** — an old New Week Opening Gap, a bearish order block, a
   daily level.
3. The delivery program flips: buy-side delivery becomes sell-side delivery.
4. **The bodies must pierce the old high, not just the wicks.** A wick through a level is not a
   turn. Only bodies change the narrative.

Breakers — high, then low, then a higher high — tend to be turtle soups of this type.

You will be selling into a bold bullish candle as it rages higher. That is what makes it hard,
and the source says so plainly.

## Form 2 — every fair value gap entry is a turtle soup

The insight most people miss. Shorting at the high of a bearish fair value gap means shorting
**above candle 1's high** — a price where buyers were denied any opportunity to participate.
That is selling above an old high, which is the definition.

By this reading, [[iofed-breakaway-gap]] is a turtle-soup entry too.

## Entry

Enter at the premium/discount array the sweep traded into — order block, fair value gap, or the
consequent encroachment of the wick that made the sweep.

Position build if you are scaling: 6 contracts at the low-threshold entry (the gap's near
boundary), 4 at consequent encroachment, more on a retest of it.

## Stop

Standard: the order block candle's high plus one tick.

Advanced and much tighter: if candle 1 of the fair value gap has a wick, put the stop at the
**consequent encroachment of that wick plus two ticks**. The justification is that the overlap
between the candles is a balanced price range, and a balanced price range should not be fully
traversed — so price should not reach past the wick's midpoint.

For a bearish order block, use the midpoint of the premium wick above it plus one tick, rather
than the candle's extreme.

Order blocks are not always protected. Sometimes price colours outside the lines. **If you get
stopped and price is trading back into the wick, re-enter in the original direction** — that is
a stated rule, not an improvisation.

## Target

Quadrant projection:

1. Take the range you are trading out of — a swing high to swing low, or a wick.
2. Grade it into quadrants.
3. Project **one quarter of that range beyond** the old low or high you intend to break.

That is the low-threshold, easy target. It deliberately will not catch the extreme.

## Invalidation

- Only wicks pierced the old high. The change of delivery has not happened yet — sit still.
- Price makes a second clean push beyond the level with bodies following. This is not a sweep,
  it is a trend.
- The balanced price range inside the fair value gap gets **fully traversed** — traded down
  through, back over, and all the way back to the top. Abandon the trade; it is going higher.

## What to demand after entry

Speed, distance, large range candles. There are exactly two circumstances that produce them:

1. **Gap left partially open** (upper half when bearish, lower half when bullish) — once price
   leaves the gap it must accelerate away.
2. **Gap filled entirely** — it must *immediately* give speed, distance and large range candles.
   If the immediate response does not come, the setup is failing.

## Not defined

No formal swing high/low definition anywhere in the twenty lectures. No quantification of
"flush" for the balanced price range. Roughly 90% of the "mohawk" overshoot logic is explicitly
withheld. Standard-deviation targeting is deferred to other material and not taught here.
