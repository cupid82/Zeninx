---
name: reclaimed-order-block
title: Reclaimed Order Block (market maker model)
source: PD Array A-Z — episode 5
markets: [EURUSD, XAUUSD, BTCUSD, NQ]
timeframes: [1h, 4h, D]
setup_tags: [reclaimed-ob, reclaimed-order-block, market-maker-model]
tags: [reversal, pd-array, smc, market-maker]
---

## Idea

The market moves in **two curves** — a sell curve and a buy curve. A Market Maker Buy Model is a
sell curve followed by a buy curve; a Sell Model is the inverse.

Order blocks formed on the **left side** — the first curve — get reclaimed when price crosses
back through them on the other side of the model. A bearish order block formed while price was
still rising becomes resistance once price has traded below it and comes back.

The reason those blocks exist at all: on the sell side of a buy curve, institutions are buying
to offer counterparty liquidity to retail sellers. Those are the orders that get defended later.

## Defining the block

- **Bullish order block:** a **down** candle whose high is subsequently broken by price.
- **Bearish order block:** an **up** candle whose low is subsequently broken by price.

Mark the **body**, not the wicks. Use the **last** up or down candle in the move to keep the
chart precise.

## The reclaiming process

An order block becomes *reclaimed* once price trades back through it **on the opposite side of
the curve**. A bearish block formed on the buy curve becomes a reclaimed block once price trades
below it and later returns to it as resistance.

## Entry — the five steps

1. Identify the **curve** you are on — for example, price is moving down on the sell side.
2. Locate the order blocks that formed on that **left-side** curve.
3. Wait for price to hit a **higher-timeframe discount or premium array**.
4. Look for **displacement** and a **market structure shift** to confirm the curve has turned.
5. Execute when price returns to the reclaimed block on the right side of the curve — especially
   where it **overlaps a fair value gap or a breaker**.

Steps 3 and 4 are the gates. Without them you are entering on a block that has not been
reclaimed yet, just traded through.

## Stop

Beyond the far side of the block.

## Target

The opposing liquidity pool, or the objective of the second curve.

## Invalidation

The market structure shift does not materialise, or price reclaims the block back in its
original direction.

## Confluence — the stated requirement

The highest-probability version is a reclaimed block that aligns with **other overlapping PD
arrays**: fair value gaps, mitigation blocks, or breakers.

> Having too many lone lines on a chart is guessing. Overlapping arrays provide accuracy.

That is the source's own framing and it is the operative filter for this whole family of
setups — see also [[breaker-unicorn]] and [[mitigation-block-sfp]].

## Not defined

No rule for how to identify which curve you are on in real time — this is the hardest part of
the method and the source treats it as given. No stop distances, targets or sizing. No
indicators are used anywhere.
