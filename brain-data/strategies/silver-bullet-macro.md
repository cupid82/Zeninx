---
name: silver-bullet-macro
title: Macro Windows and the Silver Bullet
source: ICT 2024 Mentorship — Lectures 3, 7, 12, 20
markets: [NQ, ES]
timeframes: [1m, 5m]
setup_tags: [macro, silver-bullet, macro-window]
tags: [timing, session, ict]
---

## Idea

Not a setup — a **timing filter** that decides when the other setups get taken. Every hour, the
twenty minutes from ten before the top of the hour to ten after is a macro window, and in that
window the algorithm goes to exactly one of three places.

Fills are best inside these windows and price gives immediate confirmation, which is the
practical reason to prefer them.

## The macro window

**HH:50 → HH+1:10**, every hour, New York time. Twenty minutes. Your chart clock must be New
York regardless of where you live.

Inside that window the algorithm targets one of:

| Target | Purpose |
| --- | --- |
| **A short-term low** | take sell-side liquidity |
| **A short-term high** | take buy-side liquidity |
| **An inefficiency** | offer fair value, inviting entry right before price spools to the liquidity |

**Selection rule:** these cannot occupy the same space at the same time. Check for a gap first;
if there is no gap, use the order block; if neither, use the short-term high or low. "Two at
best, but never all three. Usually one or the other."

## Named windows

- **10:00** — the Silver Bullet
- **14:00-15:00** — a Silver Bullet
- **15:00-16:00** — a Silver Bullet, and **four macros**, the only hour containing multiple
- **00:00-01:00** — a named macro

The afternoon map is the stated antidote to morning FOMO: with a Silver Bullet at 14:00, another
at 15:00 and four macros in the last hour, an entire morning can be skipped without cost.

## Practical setup

Set an alarm five minutes before, or draw vertical lines framing each macro on the chart.

Macros are **not** the only times you may enter. They are where fills are best and where you
find out quickly whether you are right: "how do you know you're onside? When the market
immediately starts moving away from your entry and never gets close to your stop."

## The 90-minute correction

There is **no 90-minute cycle** you can copy and trade. What 90 minutes actually is: the
**minimum window** you should give yourself at the charts, because it guarantees at least one
macro inside it.

Also stated flatly: there are no 20-to-40 or 30-to-40 minute macros. Anyone selling those is
selling a gimmick.

## When the gap is anemic

If the opening gap is under 30-40 handles, stand aside until **10:00** and wait for the Silver
Bullet. See [[opening-range-midgap]] for the gap measurement.

## Not defined

**Which macros are better than others** is explicitly withheld — reserved for the source's book.
So is roughly 90% of the "mohawk" overshoot logic that governs how far price may exceed an array
inside one.
