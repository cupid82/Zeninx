---
name: iofed-breakaway-gap
title: IOFED — Institutional Order Flow Entry Drill
source: ICT 2024 Mentorship — Lectures 7, 11
markets: [NQ, ES]
timeframes: [15s, 1m, 5m]
setup_tags: [iofed, breakaway-gap, partial-gap-entry]
tags: [entry, fvg, ict]
---

## Idea

A partial entry into a fair value gap you expect **not** to fill completely. The order rests one
tick inside the near boundary, so a one-or-two-tick penetration fills you and the gap stays
mostly open — which is the confirmation that you were right about what kind of gap it was.

This is an entry mechanism, not a standalone setup. It needs a reason to be long or short first.

## Context — and the gate

**It only applies to a gap you believe will stay open.** Stated flatly: unless you have already
concluded this gap should stay unfilled, you are never looking at IOFED. It is not the default
entry.

The gap that qualifies is a **breakaway gap**, and the sequence that makes one is:

1. Price **consolidates**.
2. A **stop hunt** sweeps the lows (or highs) of that consolidation.
3. Price **displaces out** of the consolidation range.
4. The gap created on that displacement is the breakaway gap.

The test offered: if it were ordinary support or resistance, price would have come back and
touched it. It never does.

## Entry

Bullish case. The gap is bounded by the earlier candle's **high** (the gap low) and the later
candle's **low** (the gap high).

- **Limit order one tick above the gap's low boundary.** One tick below it fills you long.
- **Never aim the fill at the extreme.** The source has had limit orders sit unfilled with
  $118,000 of open profit on a real account because price spread two ticks past and ran without
  him. The one-tick offset is insurance against exactly that.
- The best fills sit between **consequent encroachment and the gap high** — the upper half. The
  lower half is the *least* likely fill precisely because the gap is supposed to stay open.

Bearish is the mirror.

The advanced version is to call the gap **while candle 2 is still forming** and have the limit
already resting when the next candle opens and fixes the boundary.

Practical: park resting limit orders 100+ handles away and drag them into position when a setup
is forming, rather than placing them fresh.

## Stop

Below the gap's lower boundary — the earlier candle's high — for a long.

Expect around **2 handles / 8 ticks of heat**. That is normal and is not a sign the trade is
wrong.

## Target

The next liquidity pool or inefficiency in the direction of the move.

## Position building

| Step | Size | Level |
| --- | --- | --- |
| 1 | 6 | one tick inside the gap boundary |
| 2 | 4 | consequent encroachment / upper quadrant |
| 3 | 5 | one tick below consequent encroachment |

Some funded-account firms prohibit averaging in. In that case take one IOFED entry and pyramid
at *higher* PD arrays instead.

## Confirmation

**The gap is left partially open.** That is what tells you the read was right.

If it fills completely, nothing breaks — you just carry more drawdown, around 5 handles in the
worked example. The trade is still valid.

## Invalidation

The gap fills and price keeps going through it with acceptance rather than reacting. At that
point it was not a breakaway gap and the premise was wrong.

## Notes

By the definition in [[turtle-soup-reversal]], every IOFED entry *is* a turtle soup — you are
buying below an old low or selling above an old high, at a price where the other side was
denied any opportunity to participate.

## Not defined

No rule for how much of a gap must remain open to count as "partially open". Which fair value
gap to pick when several qualify is explicitly withheld — "that comes with experience."
