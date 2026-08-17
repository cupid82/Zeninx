---
name: opening-range-midgap
title: Opening Range Midgap (the 70% trade)
source: ICT 2024 Mentorship — Lectures 5, 13, 17, 18
markets: [NQ, ES]
timeframes: [1m, 5m]
setup_tags: [midgap, opening-range-midgap, consequent-encroachment-fill]
tags: [gap, opening-range, bias-free, ict]
---

## Idea

When the market opens away from where it settled, the gap is unfinished business and price
gravitates back to the middle of it. This is the one setup in the series that needs **no bias
at all** — you are not predicting direction, you are trading a level price tends to return to.

Stated as the strongest single tendency in the series: "you don't even need to be right on the
bias, because there's such a high degree of the market returning back to the middle of the gap."

## Context

- New York time. Regular trading hours.
- Measure the gap at 09:30: `gap = |09:30 open − previous day 16:14 RTH settlement|`.
- **The gap must be larger than 30 handles.** Below 30-40 handles the open is anemic; stand
  aside until 10:00 and wait for the Silver Bullet instead. This gate overrides everything,
  including a valid fair value gap on screen.
- Classification: opening above the previous settlement is a **premium** opening range gap,
  below it is a **discount** one.

This is stated as the **first order of business every morning** — before bias, before setups,
before anything else.

## Entry

1. Drop a fib across the gap: from the 09:30 open to the previous 16:14 settlement.
2. Mark **50%** — the midgap, correctly called *consequent encroachment*, not mean threshold.
3. Set a price alert there.
4. Trade toward it.

**Aggressive version** used in the source: as soon as the first tick prints and there is
visible range between current price and the midpoint, enter immediately in that direction.

**The no-fair-value-gap profile.** If no FVG forms inside 09:30-10:00, the expected sequence is:
drop, clear the minor sell side, then return up to midgap. That variant is called out as a
particularly clean one to study.

## Stop

The source does not state a stop for this trade specifically. The series-wide convention is
1-2 ticks beyond the array being used for entry.

If you are entering on the first print with no array, you have no structural stop — size for
that or wait for one.

## Target

**Midgap — half the gap, minimum.** 70% of the time price reaches it between 09:30 and 10:00
when the gap is over 30 handles.

Track closure in quarters and note which portion stays undelivered: lower quadrant → midgap →
upper quadrant → full closure (back to the previous settlement). The undelivered part gets
delivered later in the day, often during the lunch hour.

Two outcomes after the fill:
- Fills to midgap, then continues hard in the gap's original direction. Only the halfway fill
  was available.
- Closes the gap completely, then uses the gap high (or low) as support and continues.

## Invalidation

The gap being under 30 handles at 09:30 — the setup never existed that day.

## Management

Keep the opening range gap's high, low and quadrants on the chart **all day**. Price refers
back to those levels every time it passes through them, not just in the first thirty minutes.

## Not defined

- The floor is stated inconsistently: 30 handles in one lecture, 30-40 in another, "20 or 30"
  in a third. Pick one and keep it.
- The 70% figure is asserted with no sample and no study behind it anywhere in the series.
- No stop rule specific to this trade.
- All handle figures are **NQ**. The concept is claimed universal across forex, bonds, gold and
  indices, but the magnitudes explicitly are not.
