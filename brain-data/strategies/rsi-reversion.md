---
name: rsi-reversion
title: RSI Mean Reversion in a Range
source: Built-in baseline — has an executable twin in brain/systems.py
markets: [BTCUSD, ETHUSD, XAUUSD]
timeframes: [15m, 1h]
setup_tags: [rsi-reversion, oversold-bounce]
tags: [mean-reversion, baseline]
---

## Idea

Buy an oversold reading inside a range once the bar closes back green. A baseline, and included
partly because it is the one most likely to fail on trending crypto.

That is not a flaw in the registry, it is the reason for it. A rule book that has never retired
anything has not been tested. If this loses reliably, the learning cycle should find it and
write a rule saying so — that outcome is a working brain, not a bad system.

## Context

Requires a **range**: ADX below 20. Mean reversion into a strong trend is a losing trade with
extra steps, and the filter is what stops this being one.

## Entry

Long:
- ADX(14) below 20 — this is a range
- RSI(14) below 30
- The bar closes **green** — confirmation, not a falling knife

Short is the mirror: ADX below 20, RSI above 70, bar closes red.

## Stop

Half an ATR beyond the bar's extreme — below the low for a long, above the high for a short.

## Target

The 20 EMA, which is the middle of the range this is trading. Where the EMA is already past the
close, 1.5 ATR instead.

## Invalidation

ADX rising through 20. The range has become a trend and every further oversold reading is the
trend working, not an opportunity.

## Notes

Fires rarely — the ADX filter plus a 30 RSI plus a green close is a narrow conjunction, and on
some samples it produces single-digit trade counts. A verdict on that few trades is not a
verdict, which is exactly what the evidence gates in the brain are there to say.
