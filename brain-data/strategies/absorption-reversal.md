---
name: absorption-reversal
title: Absorption Reversal
source: Order Flow Bootcamp — Days 4, 9, 10, 12 (cbrackn)
markets: [ES]
timeframes: [tick, 1m]
setup_tags: [absorption, absorption-reversal, trapped-volume]
tags: [order-flow, reversal, scalping]
---

## Idea

Aggression that cannot move price means someone passive is absorbing it. Those aggressors are
now trapped, and to get out they must transact **against themselves** — a short must buy back.
That exit is the fuel for the reversal.

This is the strongest strategic argument in the whole series and it is worth stating properly.
For any normal setup you need buyers or sellers to arrive *after* you, which is entirely out of
your control. Absorption is the one signal that shows you, in real data, **a measured pool of
trapped volume that is obligated to transact against itself.** You are not guaranteed
follow-through, but you have an actual data point for why volume should appear after your entry.

## First, clear up a common error

There are **never more buyers than sellers**. Every transaction requires both. There may be more
*aggressive* buyers than aggressive sellers, or more passive buyers than passive sellers. All of
this is about the aggressive/passive split, never raw counts.

## Context

CLC — every trade needs **Context, Location and Confirmation**, all three. Absorption is the
confirmation. It needs a location first: a demand zone for a long, a supply zone for a short, or
the previous session's high or low.

Absorption read at a location you did not pre-mark is a low-quality trade even when the read is
correct.

## Detection

The inference chain for a long:

1. Price is in a **demand zone**.
2. Heavy **aggressive selling** — visible as building negative delta.
3. Price does **not** go down.
4. Therefore **passive buyers are absorbing** it.
5. Aggressive buying arrives and puts those sellers underwater.
6. To exit they must buy — which fuels the move up.

The signals, all three of which should be present:

- **Delta buildup** — one-sided delta accumulating across a **batch of adjacent prices**
- **CVD divergence** — CVD makes a lower low while price makes an equal or higher low (bullish);
  CVD makes a higher high while price makes an equal or lower high (bearish)
- **No price progress** despite the aggression

Optional: passive orders filling and refilling at the level; an absorption indicator that
reveals passive orders placed at market price (one observed case: 320 lots that were otherwise
invisible).

The signature is stated as invariant — every absorption reversal looks the same.

## The two-step rule — the most important caveat

**Absorption alone is not a trade.**

> "Just because there's delta, that doesn't mean that it has to reverse. There's going to be
> days where you see a lot of delta build up and then price is just going to break through that
> delta because there's no aggression or no interest from the opposing side."

- Absorption verifies the **passive** side is present.
- Opposing aggression verifies the **aggressive** side is present.
- You need **both**. Only then is the thesis complete.

## Entry

Three options, explicitly ranked:

| Option | When | Trade-off |
| --- | --- | --- |
| **Immediate** | on identifying the absorption | best price and R:R, but no confirmation the other side shows up |
| **On the retest** *(preferred)* | after opposing aggression appears, on a weak pullback | worse price, cut R:R, **higher probability** |
| **On the trap** | as soon as the trapped side goes underwater | — |

The stated preference: get the absorption, wait for the opposing side to step in and show its
hand, then wait for a pullback where the trapped side is very weak, and take it there.

Retest quality markers: the pullback happens on **very weak volume**, and price moves into
offers or bids that **fail to fill**.

A retest is not always offered. Sometimes you have to take it at the absorption.

## Stop

Just beyond the absorption level — the swing extreme it created.

Worked example: level at 7450, entry ~7325-7350 on the pullback, stop at the high of 7476, a
3-point stop.

## Target

The **point of control first**, then the opposite edge of value. This is a refinement — the
earlier lesson said target the opposite edge directly, and the later one corrects it.

Also valid: resting limit orders visible on the heatmap, and marked key levels.

## Invalidation

Price breaks cleanly through the delta buildup with the opposing side never appearing. That was
absorption without aggression, and it was never a trade.

## A single delta spike is NOT absorption

An important correction to how the earlier lessons read:

> "With absorption it doesn't usually occur at a single price. Whenever there's absorption it's
> usually going to be a range of prices or a block of prices. Whenever I see a single delta
> outlier, I am not reading this as absorption. I really don't know what's happening here."

From a single-price outlier you *can* conclude: N lots transacted aggressively there, they
filled a passive participant not visible on the heatmap, big-player activity hiding size, and
significant activity in the area. You **cannot** conclude a reversal is coming.

## Continuation vs reversal

The same setup. The only difference is duration: 10-20 minutes for continuation, 1-5 minutes for
reversal.

## Not defined

- **No numeric threshold for "significant" delta.** This is the single largest gap in the series
  — everything is judged visually, "sticks out like a sore thumb." The one quasi-rule offered is
  a delta candle larger than every preceding bar in the session.
- No definition of how many prices constitute "a batch".
- No rule for how long to wait for step 2 before abandoning.
- No definition of "very weak volume" on the retest.
- The 3-point stop is one example, not a rule.
