---
name: sweep-displacement-reversal
title: Sweep → Displacement → MSS Reversal
source: AwakeFX ICT/SMC — Lessons 1-8 (Shane)
markets: [ES, EURUSD, XAUUSD, BTCUSD]
timeframes: [5m]
setup_tags: [sweep-reversal, sweep-displacement-reversal, liq-grab, mss-reversal]
tags: [reversal, liquidity, session, ict]
---

## Idea

Price runs the obvious stops sitting on a session high or low, fails to continue, and turns
back inside the range. The sweep is what makes the entry possible — it is where the other
side's orders were filled — so the trade is taken *after* the level breaks, never on the break.

This is the whole of the AwakeFX series in one setup. Lessons 1, 2, 4, 5 and 6 are vocabulary
and entry refinement for this; lesson 3 is the method.

## Context

- Execution on the **5-minute** chart. The series also shows 1m and 15m examples without ever
  explaining why — pick one timeframe and stay on it, or your results are not comparable.
- Trade in the **UK open (~08:00 GMT)** or the **New York / US open** window.
- Before the session, carry down from the daily chart: the last 4 New Week Opening Gaps
  (Friday close, Sunday open, and the 50% midpoint between them), the previous daily highs and
  lows, and the midpoint of any unusually long daily wick.
- Mark **buy side** as a horizontal line on the major swing high, and **sell side** on the
  major swing low.

## Entry

The sequence, in order. Every step must happen before the next one counts.

1. **Sweep.** Price trades through the buy side or the sell side.
2. **Fail.** Price does not continue. If it does continue, the idea is dead — that is a
   breakout, and this is not a breakout strategy.
3. **Displacement.** The move back into the range is 1-3 large-bodied candles in the same
   direction with minimal overlap. A slow drift back is not displacement and there is no trade.
4. **Market structure shift.** That displaced move must break an opposing swing inside the
   range. A break *with* the trend is a BOS and means continuation; a break *against* it is the
   MSS and is what this setup needs.
5. **Draw the fib** across the shift move — low to high for a long, high to low for a short.
6. **Enter in the zone**, stacking as many of these as coincide:
   - the **50% fib** — the baseline entry
   - a **fair value gap** inside the impulse; if there are two, take the one at or above the 50%
   - an **order block** in the leg *before* the impulse
   - a volume imbalance or a New Week Opening Gap line landing on the same price

The tightest entry shown in the series was one tick into a fair value gap that itself sat
inside an order block.

## Stop

Beyond the structural extreme of the sweep — below the absolute low for a long, above the
absolute high for a short.

The series is not consistent here and you must pick one convention and keep it. Lesson 4 says
below the lower swing with room; lesson 6 uses three different anchors across four examples
(below the low, below the body, above the fair value gap); lesson 7 uses a fixed 5-point ES
stop, which on many of these setups sits *inside* the structure. Structural is the version that
matches the rest of the method.

## Target

**2R**, which he treats as equivalent to the **-50 fib extension** drawn from the same anchor.

Runner option: the opposite liquidity pool. Move the stop to breakeven once the move is
working. Take the 2R and stop for the day — if price comes back into the zone afterwards, that
is the mirror setup in the other direction, not a reason to stay in this one.

## Invalidation

- Price continues through the swept level instead of failing. This was a breakout.
- The return move is a slow drift rather than 1-3 decisive candles. No displacement, no trade.
- No opposing swing gets broken inside the range. Without the MSS there is no shift to fib.

## Drawing rules

The series splits bodies and wicks deliberately, and getting this backwards changes which
level you enter at.

| Object | Candles | Boundaries | Which leg |
| --- | --- | --- | --- |
| Bullish order block | 1-3 down-close | open → close, **bodies only**, extended right | the leg **before** the impulse |
| Bearish order block | 1-3 up-close | open → close, **bodies only** | the leg **before** the impulse |
| Bullish FVG | 3 | bottom = high of candle 1, top = low of candle 3, **wicks** | **inside** the impulse |
| Bearish FVG | 3 | top = low of candle 1, bottom = high of candle 3, **wicks** | **inside** the impulse |
| Volume imbalance | 2 | the gap between the **bodies** of two adjacent candles | anywhere |

## Conflicts in the source

Resolve these once, write down which side you chose, and never mix them mid-sample.

- **Fib anchoring.** Lesson 3 says explicitly *not* from the absolute high — anchor from the
  high that began the displaced move. Lesson 5 says from the absolute high to the absolute low.
  These select different fair value gaps on the same chart.
- **Session clock.** Lesson 3 says 08:00 GMT (UK open). Lesson 4 says 08:00 New York.
- **Execution timeframe.** 5m in lessons 1, 3 and 6; 1m in lesson 4; 15m in lesson 5.
- **Entry price inside an order block.** "The high of that order block" in one example, "the top
  of or the open of" in another — different prices on a down-close candle.

## Not defined

Never given a rule anywhere in the eight lessons: what makes a swing "major", how much
displacement counts as displacement (no numeric threshold at all), what "area of value" means,
position sizing, max daily loss, max trades per day.

The two that block a mechanical implementation are **major swing** — every line you draw
depends on it — and **displacement**, which is the gate on every trade.

## Evidence

10 worked trades shown, 10 winners, 0 losses taken. 4 setups refused on camera. Every chart is
bar replay or hindsight annotation; no live trades, no win rate stated, no sample size stated,
no backtest. Best R figures quoted are 4.5R, 3.4R, 2.7R and 2.5R, all chosen after the fact.

Treat this as **untested**. The source himself recommends backtesting it yourself before use.
