---
name: event-horizon-draw
title: Event Horizon (the gray pool)
source: ICT 2024 Mentorship — Lecture 16
markets: [NQ, ES]
timeframes: [1m, 5m, 15m]
setup_tags: [event-horizon, gray-pool]
tags: [draw, target, gap, ict]
---

## Idea

The midpoint between two opening gaps behaves like a black hole: it draws price into it and
holds the bodies there. It is a **draw**, not an entry — you use it to decide where price is
going, then enter with one of the entry models.

Called a "gray pool" — the source's own analogue to dark pools, things outside the spectrum of
a candlestick. He states there are other arrays like it that he will not teach.

## Construction

1. Find **two opening gaps in close proximity**, one above and one below where you expect price
   to draw.
2. Fib between them.
3. Plot the **upper quadrant, midpoint and lower quadrant**.
4. That zone is the Event Horizon.

**Valid pairings:** any combination of New Day and New Week Opening Gaps — NDOG-NDOG,
NDOG-NWOG, NWOG-NWOG. There is no preference and no extra strength for week-to-week.

**Look-back limit: 60 days.** This also answers how long to keep opening gaps beyond the usual
5-day / 5-week rule — 60 days when they are being used for an Event Horizon.

## Behaviour

Price is drawn into it, and **the bodies stay inside it**. In the demonstrated case price made
relative equal highs, pumped above them, and the bodies never even reached the Event Horizon's
upper quadrant.

## Use as a target

Take a position with any of the entry models and target the Event Horizon zone. It is the draw,
so it is where the move is going, not where you get in.

## The nesting bonus

When a **New Day Opening Gap sits inside an old New Week Opening Gap**, that nesting is itself a
very strong draw — described as "a huge black hole" and easy to anticipate.

## Invalidation

Bodies accepting decisively beyond the zone rather than being held by it. At that point it is
no longer acting as a draw.

## Not defined

- **"Close proximity"** for pairing two gaps is not quantified anywhere.
- Other gray-pool arrays are explicitly withheld.
- No rule for what to do when several valid pairings exist at once.

## Notes

Related reference levels worth having on the chart every day, stated as universal across forex,
bonds, gold and indices:

- previous day's high and low
- the highs and lows of each of the **last 3 days**
- last week's high and low
- the **upper quadrant, midpoint and lower quadrant** of that range

These keep working after being hit, because the algorithm references **time** — the daily
interval — not how many stops are actually resting there, and institutional stops are
continuously readjusted so the pool refills.
