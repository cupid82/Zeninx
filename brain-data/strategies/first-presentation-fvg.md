---
name: first-presentation-fvg
title: First Presentation Fair Value Gap
source: ICT 2024 Mentorship — Lectures 16, 19
markets: [NQ, ES]
timeframes: [1m]
setup_tags: [first-presentation, first-presentation-fvg, fp-fvg]
tags: [fvg, opening-range, ict]
---

## Idea

The first fair value gap formed inside the opening range becomes a reference level price
respects for the rest of the session. It is not a one-shot entry — it is a level you carry
forward and trade against repeatedly until the close.

Demonstrated case: the low of day formed at 15:45 exactly at the bottom of that morning's first
presentation gap.

## Context

New York time, regular trading hours, 1-minute chart.

## Entry

Finding it is most of the work, and there is one filter that does all of it:

1. The opening range is **09:30-10:00**. Thirty minutes, never fifteen.
2. A fair value gap is **three candles**, and the imbalance is always **candle 2**.
3. **The imbalance candle must be 09:31 or later.** The 09:30 candle does not exist on an RTH
   chart, so any gap built on it is an artefact of the electronic-hours chart. A real fair value
   gap has to be valid on both ETH and RTH or it is not one.
4. Walk forward candle by candle — 09:31, 09:32, 09:33 — and disqualify any where the candles
   overlap, because then there is no gap.
5. The first one that qualifies is the first presentation fair value gap.

Enter when price trades into it, via IOFED (a limit one tick inside the near boundary). Carry
the level forward until **15:45**.

## Stop

Beyond the far boundary of the gap, 1-2 ticks.

If candle 1 has a wick on the gap-facing side, the tighter version is the **consequent
encroachment of that wick plus two ticks** — justified by the overlap between the candles being
a balanced price range, which should not be fully traversed.

## Target

The next liquidity pool or inefficiency in the direction of the move. On a session where the
model's draw is a New Day or New Week Opening Gap, that gap is the draw.

## Invalidation

- The gap never gets traded to. This is the most common outcome and it is not a loss — one
  worked session ended with no trade precisely because "first presentation hasn't even been
  traded to."
- Price accepts through it and builds value inside it rather than reacting.

## Notes

Three candles alone do not make a tradeable fair value gap. The source is explicit that
narrative is required and that "every separation between two candles with one candle in the
middle is not a fair value gap."

Colour it grey while you are still waiting to see whether it becomes support, an inversion, or
a reclaim.

## Not defined

No rule for choosing between several qualifying gaps later in the day — "that comes with
experience" is the stated answer. The 15:45 cutoff is given without derivation.
