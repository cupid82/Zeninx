---
name: donchian-breakout
title: Donchian Channel Breakout
source: Built-in baseline — has an executable twin in brain/systems.py
markets: [BTCUSD, ETHUSD, XAUUSD]
timeframes: [15m, 1h, D]
setup_tags: [donchian-breakout, channel-breakout]
tags: [breakout, trend, baseline]
---

## Idea

Buy a close above the highest high of the last 20 bars, sell a close below the lowest low. The
oldest systematic trend system there is, and it is here as a **baseline** rather than as
something the vault teaches — the rule engine learns by comparison, and it needs a plain,
well-understood system to measure the discretionary ones against.

Worth knowing what it is being compared to: the original Turtle traders' 20-day breakout had a
strike rate under about 38%. It made money on the size of the winners, not the frequency.

## Context

Any market, any timeframe. No filter — that is deliberate. A breakout system with a trend filter
bolted on is a different system, and the point of a baseline is that it has no discretion in it
to argue about.

## Entry

- The channel is measured as it stood **before** this bar — `donchian(20)` at `i-1`.
- A close **above** the previous 20-bar high is a long.
- A close **below** the previous 20-bar low is a short.

Using the channel that includes the current bar would be asking "is today's high the highest,
including today's high", which is true on every new high and turns this into a system that fires
on every bar of a trend.

## Stop

2 ATR back from the close.

## Target

3 ATR out — a fixed 1.5:1.

## Invalidation

None beyond the stop. This is a baseline: it always has an opinion when the channel breaks, and
that is what makes it a fair comparison.

## Notes

Expect this to lose on 15-minute crypto once costs are charged. High turnover against a 5bp
commission is most of what a backtest of it measures, and that finding is useful in itself — it
is the same drag every other system in the registry pays.
