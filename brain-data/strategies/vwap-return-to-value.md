---
name: vwap-return-to-value
title: VWAP Return to Value
source: Asymmetry and VWAP Value-Area Conditions (Trader Drysdale)
markets: [YM, NQ, ES]
timeframes: [5m, 15m]
setup_tags: [return-to-value, vwap-return, exhaustion-return]
tags: [mean-reversion, vwap, quant, condition-gated]
---

## Idea

A discovery move outside the value area exhausts, and price breaks back **inside**. That
re-entry is the signal — the market has stopped agreeing that those prices are fair, and the
draw is back to VWAP.

The highest-R of the three VWAP setups in the source, and the one it walks through most
honestly.

## Condition

**Acceptance outside the lower band** — the discovery move happened and is now exhausting.

The condition is established first, as with [[vwap-discovery-continuation]] and
[[vwap-fade-extreme]]. The break back inside is only meaningful if you know price was accepted
outside to begin with.

## Entry

1. Condition: acceptance outside the lower band, then signs the discovery move is exhausting.
2. **Trigger:** price breaks back **inside** the value area.
3. Enter on that break.

## Stop

Below the lower band.

## Target

**VWAP.**

Worked example on YM: 30 points of risk for 150 points of reward, 5:1.

## Invalidation

Price is rejected back outside the value area and the discovery move resumes. The exhaustion
read was wrong.

## The demonstrated loss — the most useful part of the source

This setup is walked through **twice on the same chart**:

- **Attempt 1:** condition valid, setup valid, risk defined → stopped out, −30 points.
- **Attempt 2:** same condition, same setup, cleaner entry → +150 points.
- **Net: +120 points on the session.**

> "That was a good trade that lost, not a bad trade."

Most traders take the first loss and abandon the condition. But the condition had not changed,
so the setup was still valid. **The math works across attempts, not on the first trade.**

Encode it: allow re-entry while the condition persists, subject to a re-entry cap.

## Process rules

- **Stop and target set before entry.** Then do nothing — no watching every tick, no nervous stop
  moves, no early exits. This is trivially satisfied by automation, which is an argument for
  automation.
- **No-trade days are part of the system.** Some sessions have no clean condition. Those are
  legitimate zero-trade days. "The math only works because you deploy it when the setup is
  actually there, not because you forced a trade when it wasn't."

## The 30-day protocol

The source's staged validation ladder, which maps cleanly onto system development:

| Week | Activity |
| --- | --- |
| 1 | **Do not trade.** Classify the condition each morning and write it down. |
| 2 | **Paper trade only.** Log condition, setup, entry, stop, target, ratio. |
| 3 | **Half size, real money.** Watch process, not P&L. |
| 4 | **Review the data, not the win rate** — average reward on winners, average risk on losers, count of sub-1:1 violations. Target ≥ 1.5. |

Minimum threshold stated: never take a trade below 1:1.

## Not defined

No rule for what "exhausting" looks like — this is the judgement call the setup rests on and the
source does not formalise it. A fourth setup exists in the source's material and is withheld.

## Validation obligation

Hypothesis until it clears in-sample permutation at p < 0.01 and walk-forward permutation at
p < 0.05, with costs. No live track record is shown anywhere in the source.
