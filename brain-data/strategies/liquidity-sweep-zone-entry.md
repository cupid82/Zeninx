---
name: liquidity-sweep-zone-entry
title: Liquidity Sweep into Zone
source: SMC video notes — Liquidity concepts and pools
markets: [EURUSD, XAUUSD, BTCUSD]
timeframes: [15m, 1h, 4h]
setup_tags: [liquidity-sweep, sweep-zone, equal-lows-sweep]
tags: [reversal, liquidity, smc]
---

## Idea

Equal highs and equal lows are where retail stops cluster — clean, obvious levels that everyone
can see. Price goes and takes them, and *then* the move happens. The trade is to wait for the
pool to be cleared before entering at the zone, rather than entering at the zone and being
cleared out with everyone else.

## Context

Higher timeframes first — trading liquidity pools purely on low timeframes gets confusing. Mark
the pools on the 4h or 1h, execute lower.

Where liquidity sits, in general:
- Above every high: buy stops from breakout traders plus the stop losses of shorts.
- Below every low: sell stops from breakout sellers plus the stop losses of longs.
- On both sides of a consolidation.
- Along diagonal trendlines — see [[trend-line-phantom-fade]].
- At relatively equal highs and lows, which are the cleanest and the biggest targets.

## Entry

Bullish case:

1. Identify a liquidity pool: **two or more equal lows** — a double bottom or similar.
2. Identify the demand zone (order block) that price is heading toward.
3. **Wait for price to clear the liquidity below the equal lows.** Do not enter before this.
4. Price touches the demand zone.
5. Wait for a clear **rejection** and immediate **displacement** away from the swept level. If
   institutions are genuinely there, you see aggressive movement, not a slow turn.
6. Enter long.

Bearish is the mirror: two or more equal highs, sweep above, supply zone, rejection, short.

Never enter just because a level was hit. The sweep is necessary but the reaction is what
confirms it.

## Stop

Just below the equal lows / the liquidity pool for a long. Just above the equal highs for a
short.

## Target

The **opposing liquidity pool.** If a low was swept, target the highs. Between the two pools,
look for other arrays — breakers, order blocks, fair value gaps — to hold price on the way.

## Invalidation

**Price reaches the zone without sweeping the pool first.** This is the stated failure mode and
it inverts the read: the zone then gets *used as a source of liquidity* rather than as support,
and price trades through it.

Also: price sweeps but does not reverse — it just continues. Then the sweep was a break.

## Notes

The assumption the whole thing rests on, stated plainly in the source: retail traders reliably
place stops just beyond equal highs and lows. Everything follows from that. If that stops being
true in a market, so does this.

## Not defined

- How to confirm a sweep is genuine — no volume rule, no rejection-size rule.
- No timeframes stated anywhere in the source.
- No risk-reward ratio, no position sizing, no trailing rule.
- How close two lows must be to count as "equal".
