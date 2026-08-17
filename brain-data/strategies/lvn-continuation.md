---
name: lvn-continuation
title: Low Volume Node Continuation
source: Order Flow Bootcamp — Days 11, 12 (cbrackn)
markets: [ES]
timeframes: [tick, 1m]
setup_tags: [lvn, lvn-continuation, fair-value-gap-lvn]
tags: [order-flow, continuation, volume-profile, scalping]
---

## Idea

Value builds, price breaks out of it aggressively, and the range it travelled through gets
almost no volume — those are prices the market deemed **unfair**. When price comes back to
them, you want the same participants who created the node to reload and defend.

> "Since this LVN was created by sellers, now I'm looking for sellers to defend these prices
> where they considered them unfair to begin with."

An LVN **is** a fair value gap. Same object, different vocabulary — "it's not a gap per se, but
it's literally just the distance in between where most of the volume was transacted."

## How it forms

1. Session opens, price consolidates, volume builds, **value forms**.
2. Price **breaks out** of that value on aggressive activity.
3. It moves fast, so **little volume transacts** in the travelled range.
4. Price consolidates again at the new prices — **new value builds**.
5. The gap between the two value areas **is the LVN**.

Anticipation rule: any time a session value area forms and price breaks out of it, **expect an
LVN**.

## The context gate — make or break

Stated more forcefully here than anywhere else in the series:

| Situation | Verdict |
| --- | --- |
| LVN inside or next to a **supply** zone, looking **long** | avoid |
| LVN inside or next to a **demand** zone, looking **long** | good trade |
| LVN above a **demand** zone, looking **short** | low probability |
| LVN inside or next to a **supply** zone, looking **short** | good trade |

The ideal sequence for a long: price into **demand** → consolidation → impulsive move up → LVN
forms → look for continuation long inside the LVN.

## Entry — the four steps

1. **Origin.** A bounce off a real supply or demand level, which is what *created* the LVN.
2. **Significance.** The LVN must have been created on **significant volume** — meaning large
   participants actually made it. An LVN created by thin, disinterested trading is not a level.
3. **Retrace.** Wait for price to come back into it.
4. **Confirm.** Verify **passive AND aggressive** participants defending it.

**Marking rule:** do not draw the LVN while the impulse is still running. Wait until the second
value area starts building, then the boundaries are clear on the profile.

### The confirmation menu

- **Passive orders appearing at the LVN** — the stated favourite
- Passive orders **failing to fill** — read as strength for the defending side
- Absorption (see [[absorption-reversal]])
- CVD divergence
- **Very weak selling** on the retracement (for a long)

### The two confirmation combinations

Stated as the complete set:

| Combo | Long | Short |
| --- | --- | --- |
| **A** | passive buying + aggressive buying | passive selling + aggressive selling |
| **B** | weak selling on the retrace + aggressive buying | weak buying on the retrace + aggressive selling |

> "Passive selling plus aggressive selling — I'm taking that every time."

### Order reloading as a standalone trigger

A resting offer or bid at the LVN that fills and reloads repeatedly (four times observed) is
enough evidence on its own. The trade-off is explicit: entering on the reloading alone gives a
better price and lower probability; waiting for aggression then entering on the retest is the
highest probability but skews your R:R and can make you miss the trade entirely.

## Entry trigger

The first sign of aggression from the defending side.

## Stop

**Two different invalidations — know which one you are using.**

- **Tight (preferred):** just beyond the swing extreme **inside** the LVN. This invalidates *this
  entry* only. If it is hit, the LVN idea may still set up again.
- **Wide:** beyond the far edge of the LVN. This invalidates *the whole thesis* — much more risk
  and much worse R:R.

Observed stops: 2 points, 2 points, 2-3 points. Worked examples entered at 6591 with a stop at
6593, and at 6050 with a stop at 6048.

## Target

Resting limit orders visible on the heatmap, or marked key levels. Scale out at the first
target, hold runners. Observed roughly 5-7R — one example gave 15 points on a 3-point risk.

## Invalidation

**The official rule:** the setup is invalidated when **value begins building inside the LVN** —
when the opposing side starts *accepting* those prices. As long as no significant volume is
building there, the LVN is technically still valid.

Soft warning: price spending a long time inside the LVN is a negative sign even before formal
invalidation.

## The timing rule — the only time stop in the series

> "Most of them are going to work out right away. So if they don't work out right away, they're
> most likely not going to work out at all."

One example resolved in three to four minutes.

## Red flags

- **Trapped participants outside the LVN.** Effort not being rewarded *above* the LVN (for a
  long) means trapped buyers sitting up there. If sellers step in, those trapped positions add
  fuel and the level is much more likely to **break** than hold. Do not take the continuation —
  prepare for [[lvn-inversion]] instead. This is the best-documented red flag in the series.
- **A weak bounce** off the LVN that fails to reach the next level. The defence is failing.
- **Repeated tests.** Three tests preceded failure in the worked example. No explicit rule is
  given, but it is worth logging.

## Not defined

No numeric threshold for "significant volume" at creation or for "significant volume building"
at invalidation. No rule for how wide an LVN may be, how deep the retracement should go, or how
many tests exhaust one. "Very weak selling" is a visual judgement.
