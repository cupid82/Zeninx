---
name: 00-risk-and-management
title: Risk and Trade Management
source: Doctrine — assembled across the vault
markets: []
timeframes: []
setup_tags: [risk, management]
tags: [doctrine, risk, exits]
---

## Idea

Not a setup. The sizing, partialling and exit rules that apply to every strategy in this
library, and the places the sources disagree about them.

The one line all seven of the quant videos reduce to: **a small edge, repeated many times, at a
size you can survive, proven real by testing against shuffled data.**

## Sizing

**Stop first, size second.** The stop comes from the chart; the size follows from it. Never the
other way round. A model that wants a bigger position must not be allowed to widen its own risk
by moving the stop.

The composite rule, taking the most conservative of three constraints:

```
risk = min(
    fractional_kelly(p, b, fraction=0.25),
    max_risk_from_streak(p, n_trades, drawdown_tolerance),
    hard_cap,
)
```

Stated caps across the vault:

| Rule | Value | Source |
| --- | --- | --- |
| Risk per trade | **1%** | ICT mentorship; AwakeFX |
| Max trades per day | **1** (and stop for the day on a loss) | ICT mentorship |
| Max entries per day | **3** | Order Flow Bootcamp |
| Max risk of account — funded | **10%** → 10 losses of runway | Order Flow Bootcamp |
| Max risk of account — live | **5%** → 20 losses of runway | Order Flow Bootcamp |
| Losing streak stop | **9 in a row → back to paper** | Order Flow Bootcamp |
| Margin per additional contract | **1.5×** — makes over-leverage mathematically impossible | ICT mentorship |

Capital remaining after n losses at risk r is **(1 − r)ⁿ**. At 0.5% risk, twenty consecutive
losses leaves ~90.5%. At 10% risk, four losses cost a third of the account and seven put you
below half — at which point every decision is made from desperation.

> Size your risk so a losing streak is **annoying**, not **devastating**.

## Expectancy

- Break-even win rate is **1 / (1 + R)**. At 1:3 you can lose three of every four and still make
  money.
- The headline edge metric is **frontier distance = p − 1/(1+b)**, not win rate.
- Log **both** dollar expectancy and R-expectancy, and **alert when their signs diverge** — that
  is a razor-thin edge inflated by size.
- Track **edge leak = planned R:R − realised payoff ratio** per period. It is an execution-quality
  measure, not a strategy measure.

Target win rate 35-50% at an average 4.2R (floor 3R) in the bootcamp's numbers. One source's
expectation: "you should be tickled to death if you're less than 50% accurate and still
profitable."

## Partials before stop moves

The clearest management rule in the vault, and it is an ordering rule:

```
1. price breaks a short-term high (long)  ->  TAKE A PARTIAL
2. THEN move the stop to cover cost
```

Why not the other way: moving the stop first only raises uncertainty and anxiety, and shifts your
attention from whether price is still behaving to whether your stop is about to be hit.

Once the partial is taken and the stop is at cost, you theoretically cannot lose money on the
trade.

> "What matters more — being right, or constantly making money?"

**The break-even distinction that matters:** moving to break-even *after a partial* is the
system. Moving to break-even *before any profit is taken*, because of account-stage pressure, is
the error — it scratched a correct trade in one documented case.

Aggressive stop-moving belongs to traders who go two-way all day, because their next trade may
be in the opposite direction. That is described as a decade-plus skill.

## Partial targeting

| Target being broken | Rule |
| --- | --- |
| **A previous day's low** (a daily level) | **Do not** partial on the first pierce. Wait for the first short-term low to form below it, then aim below *that* — or start the dynamic trail. |
| **An intraday low** (same session) | Quadrant extension: take the high→low range and project **one quadrant** beyond the level. |

The first pierce of a daily level is where you sell yourself short of a really sizable run.

## The dynamic trailed partial

The mechanical answer to "how do I hold the big runs?" Requires 2+ contracts.

1. Price breaks below the previous day's low.
2. **Do not take the partial on the first pierce.**
3. Wait for the first **short-term low** to form below it.
4. Once price breaks below that short-term low, start trailing.
5. For each down-close candle that creates an imbalance, place a **buy stop on ONE contract**
   just above that candle's high. Ratchet it down candle by candle as new imbalance candles form.
6. When it fills, you have taken your partial near the actual low. **The core position stays on.**

**Use a 1-minute chart. Never sub-one-minute** — too many candles, too spiky, and they overlap
enough to trail you out early.

It removes the need to know what a good partial level is: you let the market decide when you get
out.

## Acceleration

Range = swing high → target low. Once price trades through **50% of that range**, expect
acceleration toward the target: every candle staying lower than the last, no higher candle highs.

Near the target, expect magnitude to increase. Quality check: you want price to **hit the level
and drive through**, not hit it and consolidate.

## The two conflicts to resolve yourself

- **Plan adherence.** One source says "sometimes being more flexible with your plan is okay" and,
  in the same video, "when you create a plan you got to stick with it, you just can't deviate."
  For a rules engine: **encode the strict form and log deviations as exceptions.**
- **Stop style.** Structural stops ("below the lower swing, with room") versus fixed-point stops
  ("my stop loss is five points"). A fixed 5-point ES stop frequently sits *inside* the
  structure, which means it is not the same trade. Pick one, or your R multiples are not
  comparable across your own sample.

## Judge decisions, not outcomes

| Followed the rules | Outcome | Verdict |
| --- | --- | --- |
| Yes | Win | Good trade |
| Yes | Loss | **Good trade** |
| No | Win | **Bad trade** — the wrong lesson was learned and will be repeated |
| No | Loss | Bad trade |

Log **rule adherence as a separate field from P&L**. A profitable period of rule-breaking is the
most damaging outcome available, because it teaches the wrong thing convincingly.

## Journal schema

Log R-multiples, never dollars — dollar P&L hides thin edges inflated by size.

```
timestamp, symbol, condition, setup, regime_label, entry, stop, target,
planned_rr, realised_r, risk_pct, rule_followed(bool), override_reason,
feature_snapshot, narration
```

## Edge decay

A drawdown inside a valid edge and a decayed edge **look identical and demand opposite
responses**. Discriminate on the *distribution*, not on P&L: run a rolling test of live
R-multiples against the backtest distribution and alert when the recent sequence becomes
inconsistent with the distribution that made the edge favourable — not merely when it is losing.

## Development sequence

```
backtest -> forward test -> tape read -> demo for at least 3 to 6 months
```

Never optimise against a p-value; it is a measure, not a target. Never tune a strategy until it
passes a validation gate — that is Goodhart's law and the source says so explicitly.

> "Move slow when you're trying to make money. Move fast when you're trying to protect it."
