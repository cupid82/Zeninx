---
name: vwap-fade-extreme
title: VWAP Fade the Value-Area Extreme
source: Asymmetry and VWAP Value-Area Conditions (Trader Drysdale)
markets: [XAUUSD, NQ, ES]
timeframes: [5m, 15m]
setup_tags: [vwap-fade, fade-extreme, value-area-fade]
tags: [mean-reversion, vwap, quant, condition-gated]
---

## Idea

On a balanced day, price rotates between the value-area bands and neither side commits. The
extremes are where it turns. Fade them back toward VWAP.

Same governing discipline as [[vwap-discovery-continuation]]: the **condition comes first**. This
setup is only valid once you have established the day is balanced. Taking it on a trend day is
how you get run over.

## Condition — acceptance inside value

- Repeated rotation between the bands.
- Closes **inside** the value area.
- **Multiple touches on both sides.**

Nobody is committed; two-way trade. That is a balanced day.

## Entry

1. Condition confirmed as balanced.
2. Price tags the band.
3. **Rejection:** the wick goes beyond the band, the **body closes back inside**, and the **next
   candle moves away** from the band.
4. Enter on that rejection.

All three parts of the rejection are required. A wick beyond the band with the next candle
pushing further out is not a rejection, it is the start of discovery.

## Stop

Beyond the wick that made the rejection.

## Target

**VWAP** — the session's centre of gravity and the default target for both mean-reversion
setups.

Worked example on gold: 2.5 points of risk for 5 points of reward, 2:1.

## Invalidation

The condition changes. Consecutive closes beyond the band with increasing distance means
acceptance outside value — the day has become a trend day and this setup no longer applies.
Stop fading.

## Regime check

This setup belongs to the **mean-reverting** regime. If you are computing an AR(1) coefficient
on log returns over a rolling window:

| `ar1_label` | Appropriate setup family |
| --- | --- |
| `mean_reverting` | fade value-area extremes, return to value |
| `momentum` | price discovery continuation |
| `neutral` | **no trade** |

The label needs a deadband and an R² floor. A strongly-signed coefficient with R² near zero is
noise wearing a label, and it will read as a confident regime call when it is nothing of the
kind.

## Sizing context

Break-even win rates, which is what decides whether a 2:1 is worth taking:

| R:R | Break-even win rate |
| --- | --- |
| 1:1 | > 50% |
| 1:2 | > 33.3% |
| 1:3 | > 25% |

Capital remaining after n losses at risk r is (1 − r)ⁿ. At 0.5% risk, twenty consecutive losses
leaves ~90.5% of the account. At 10% risk, seven losses puts you below half.

> Size your risk so a losing streak is **annoying**, not **devastating**.

## Not defined

How many touches constitute "multiple". No band-multiplier rule. The source's own opening
journal example does not reconcile arithmetically — do not use its numbers as test fixtures.

## Validation obligation

Hypothesis, not edge, until it clears in-sample permutation at p < 0.01 and walk-forward
permutation at p < 0.05, costs included. Verify specifically that the `condition` labels are not
artifacts of the band lookback.
