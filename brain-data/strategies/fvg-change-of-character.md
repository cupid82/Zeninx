---
name: fvg-change-of-character
title: Fair Value Gap Change of Character
source: SMC video notes — Market Maker Models
markets: [EURUSD, XAUUSD]
timeframes: [15m, 1h]
setup_tags: [fvg-choch, gap-reclaim, change-of-character]
tags: [reversal, fvg, smc]
---

## Idea

The simplest entry in the set, and the one with the cleanest if-then chain. Price leaves a gap,
comes back to it, and the entry trigger is a **close** back through it — not a wick, not a
touch. That close is the change of character.

## Context

15-minute chart for the main example; 1-hour for gold. **London session** for EURUSD, as the
most liquid period.

Critically: this only works when price has **already swept liquidity** — moved down to engage
sell-side liquidity below equal lows, then reversed. If price is simply trending, a gap reclaim
is a false signal.

## Entry — the if-then chain

1. **If** price forms a fair value gap — a segment where the previous candle's high stops and
   the next candle opens beyond it, leaving a gapped area.
2. **If** price returns to the gap area.
3. **If** price **closes above** the gap — not just wicks through it. This is the change of
   character.
4. **Then** enter long at the close of the candle that broke above.

Bearish is the mirror: closes below the gap, enter short.

Step 3 is the whole filter. A wick into the gap is noise; a close through it is the signal.

## Stop

Below the gap area — a close below it is the stated invalidation, so the stop sits beneath it.

## Target

The **next buy-side liquidity** — the nearest equal high above. Mirror for shorts: the next
sell-side liquidity.

## Invalidation

Price breaks back below the gap area. The change of character has been undone.

## Drawing the levels

| Tool | Where | Purpose |
| --- | --- | --- |
| Buy-side liquidity | above equal highs | target for longs; where short stops sit |
| Sell-side liquidity | below equal lows | target for shorts; where long stops sit |
| Fair value gap | the gapped area between candles | the inefficiency to be patched |
| Support / resistance | equal highs and lows | where institutional stops cluster |

No indicators. No RSI, no MACD, no moving averages — the method is price action and liquidity
zones only.

## Not defined

Exact wick lengths, candle body ratios, gap size minimums, or distances between liquidity zones.
Risk-reward is never quantified — the source implies roughly 1:1 to 1:2 based on gap size, which
is an inference and not a stated rule. No position sizing.

## Notes

Treat the numbers in the worked gold example as illustrative. They are round figures used to
show the shape of the trade, not measurements from a real chart.
