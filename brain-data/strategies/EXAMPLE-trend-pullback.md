---
name: trend-pullback
title: Trend Pullback to the 20 EMA
source: Built-in example — has an executable twin in brain/systems.py
markets: [XAUUSD, BTCUSD, ETHUSD]
timeframes: [15m, 1h]
setup_tags: [trend-pullback, pullback, ema-pullback]
tags: [continuation, trend]
---

<!--
  A worked example of the format. Copy it, or start a blank one with:

      python -m brain new "your strategy name"

  The frontmatter is the part the brain reads mechanically:

    name         what it is called everywhere else
    markets      which symbols it applies to; leave out for "any"
    timeframes   which timeframes it applies to
    setup_tags   THE IMPORTANT ONE — see below
    tags         free labels, used for retrieval

  setup_tags is what links this document to real results. Qwen writes a
  `setup_tag` on every trade it opens. If that string matches one of these
  (loosely — case, spaces and hyphens are ignored, and partial matches count),
  the trade is attributed to this strategy and counts towards its record.

  Get this wrong and the strategy can still be read by the model but can never
  be scored, which makes it advice rather than a system. Check with:

      python -m brain strategies

  and look at the "setup tags with no strategy document" list at the bottom.

  The sections below are read by the model. Keep them short — the whole brief
  competes with the chart read for context, and on a 4B model every 400
  characters costs about a second and a half on every run.
-->

## Idea

In an established trend, a pullback into the 20 EMA that holds is the cheapest
entry available: the stop is close, so the size can be meaningful, and the trend
does the work rather than the entry. The inefficiency is that most participants
wait for the pullback to "confirm", and by the time it has, the entry is 1R
worse.

## Entry

- Higher highs and higher lows on the working timeframe — established, not forming
- ADX above 20. Below that this is a range and the pullback is just the range
- Price pulls back to touch the 20 EMA and closes back above it
- Enter on the close of that candle, not the touch

## Stop

Below the swing low that produced the pullback, plus the spread. Never a fixed
distance — if that stop is too wide for the risk budget, the size comes down;
the stop does not move in.

## Target

The prior swing high. If price is making new highs with ADX still rising, trail
the stop under each new higher low instead of taking the fixed target.

## Invalidation

A close below the last swing low. The trend is over — stop taking pullbacks in
this direction entirely rather than treating the next one as a discount.

## Notes

Does not work in the hour either side of a major release: the pullback and the
recovery both happen inside one candle and the fill is nothing like the close.
