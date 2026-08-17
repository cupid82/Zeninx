---
name: balance-range-extremes
title: Balance Range Extremes
source: Order Flow Bootcamp — Days 2, 3, 6, 16 (cbrackn)
markets: [ES]
timeframes: [1m, 30m]
setup_tags: [balance-range, range-extreme, responsive]
tags: [order-flow, mean-reversion, auction, scalping]
---

## Idea

The market is balanced roughly **80% of the time**. Inside a balance range, the extremes are
where responsive participants step in — buyers at the low, sellers at the high. The setup is to
trade *with* that response and never against it.

This doubles as the hardest directional filter in the series.

## Context

Price is opening or trading **inside a balance range**. Establish which end you are at before
anything else.

Level sources, in the creator's order of use:

1. **Supply and demand levels.** Definition: a period of **consolidation followed by an
   impulsive move**. That is the whole definition. The level is the consolidation itself. Found
   top-down — Daily → 4H → 2H → 30M. Higher timeframe origin means a stronger level. Some people
   call these order blocks; treated as the same thing.
2. **Volume profile levels.** Prefer **LVNs** and the edges of value. Used when no supply or
   demand level is near price.
3. **Session open, high, low and close.** These become primary when the **previous session was
   very balanced** — then its high and low are the levels.

Planning lookback: about one week. It makes no sense to mark a level 100 points away.

## The directional filter

| Situation | Expectation | Permitted |
| --- | --- | --- |
| At the **low** of the range | responsive buying | look **long** |
| At the **high** of the range | responsive selling | look **short** |
| At the **low** of the range | — | **do not get short** unless sellers break it *and* show acceptance below |
| At the **high** of the range | — | **do not get long** unless buyers break it *and* show acceptance above |

This is a hard rule, not a preference.

## Entry

At the range extreme, with order flow confirmation — [[absorption-reversal]] is the usual one.
Location without confirmation is not a trade; confirmation without location is a low-quality
trade even when the read is right.

## Stop

Just beyond the swing extreme at the level.

## Target

**Point of control first, then the opposite edge** of value, scaled to the range width.

## Invalidation

The range breaks **with acceptance** — volume transacting at the new prices rather than a wick
through. At that point the setup inverts: trade the break for continuation to the next level.

## Plan format

Write the plan as **if-then statements, both directions**, each with an explicit target and an
explicit invalidation. Worked shape:

- If the balance range low breaks with acceptance → short, target the demand levels below.
- If strong buying appears at the balance range low → long, target the prior high / marked LVN.
- If buyers accept above the LVN → long, target the top of the range.

**If none of the planned conditions occur, take no trade.** That is a valid outcome and it
happened on camera: "I had no edge really. I just had no place to trade at."

## Regime context

| Range width | Verdict |
| --- | --- |
| 18-26 points | untradeable |
| 50-70 points | easy |

**Tuesday fakeout:** Monday balanced and Tuesday opens inside Monday's range → both extremes get
swept and fail before the real break. Levels only — no entry, stop or target rules are given for
it, so it must be traded with the normal confirmations.

## Not defined

No numeric definition of **acceptance** — how much volume, how much time. No numeric definition
of "impulsive" for the supply/demand zones. No zone-drawing rule — wick or body, how wide. No
range threshold separating choppy from tradeable beyond the examples above. High-day-fails and
low-day-fails were promised and never delivered.
