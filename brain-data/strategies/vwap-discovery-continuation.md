---
name: vwap-discovery-continuation
title: VWAP Price Discovery Continuation
source: Asymmetry and VWAP Value-Area Conditions (Trader Drysdale)
markets: [NQ, ES, XAUUSD, BTCUSD]
timeframes: [5m, 15m, 1h]
setup_tags: [vwap-discovery, discovery-continuation, vwap-continuation]
tags: [trend, vwap, quant, condition-gated]
---

## Idea

On a trend day, price is **accepted** outside the value area — it closes beyond the band
repeatedly and keeps getting further away. That acceptance is the condition. Once the condition
is established, a pullback to the band that holds is the entry.

The discipline that makes this work is the ordering: **the condition is established before the
setup is considered.** Touching a band is not a signal. The band is only an entry location once
you already know what kind of day it is.

> "A 1.5 or even a 2:1 trade in the wrong condition is still a bad trade."

## The framework

Session-anchored VWAP, resetting each session:

- VWAP = Σ(price × volume) / Σ(volume)
- σ = the volume-weighted dispersion of price about VWAP
- Bands at VWAP ± 1σ and ± 2σ

VWAP is the session's centre of gravity.

## The condition classifier

Four states, and the fourth is the important one:

| Condition | Definition | Meaning |
| --- | --- | --- |
| **Acceptance outside value** | multiple consecutive **closes** beyond the band, with increasing distance | discovery / trend day |
| **Acceptance inside value** | repeated rotation between bands, closes inside, both sides touched | balanced day |
| **Rejection** | wick beyond the band, body closes back inside, next candle moves away | fade the extreme |
| **No clear condition** | none of the above | **no trade** |

`no_clear_condition` must be a first-class output. In practice it will be the most common label,
and that is correct. Forcing a three-way classification when the honest answer is "unclear" is
exactly how bad trades get manufactured.

## Entry

1. **Condition:** acceptance outside the **upper** band — multiple closes above it, distance
   increasing. Time *and* distance, not one candle.
2. **Trigger:** a pullback to the band where the candle wicks below it but the **body holds
   above**.
3. **Entry:** on that hold.

Mirror for the downside.

## Stop

Below the pullback candle.

## Target

A measured move to the prior high.

Worked example on NQ: about 22 points of risk for about 60 points of reward, roughly 3:1.

## Invalidation

The condition changes. Bodies closing back inside the value area and staying there means the
discovery phase is over — at that point [[vwap-return-to-value]] is the setup, not this one.

## Re-entry — the point most people miss

A valid signal that stops out **does not invalidate the condition**.

The source walks the same chart twice: attempt one, condition valid and setup valid, stopped out
for −30 points. Attempt two, same condition, cleaner entry, +150 points. Net +120 on the
session.

> "That was a good trade that lost, not a bad trade."

**The math works across attempts, not on the first trade.** Allow re-entry while the condition
persists, with a cap on the number of attempts.

## Judge trades by adherence, not outcome

| Followed the formula | Outcome | Verdict |
| --- | --- | --- |
| Yes | Win | Good trade |
| Yes | Loss | **Good trade** |
| No | Win | **Bad trade** — you learned the wrong lesson and will repeat it |
| No | Loss | Bad trade |

Log rule adherence **separately from P&L** and evaluate the system on adherence-conditional
performance.

## Validation obligation

This is a hypothesis, not an edge, until it passes an in-sample permutation test at p < 0.01 and
a walk-forward permutation test at p < 0.05, with costs included throughout. The VWAP framework
here is standard market-profile material, not proprietary, and the source shows no track record.

## Not defined

The number of consecutive closes that constitutes acceptance is a parameter you must choose (the
reference implementation uses 3). No rule for band multiplier selection. Minimum threshold
stated: never take a trade below 1:1.
