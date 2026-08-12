"""
Permutation testing — the part that stops the brain believing itself.

The failure mode of any self-improving agent is this: it looks back at a
handful of trades, spots a pattern, writes it down as a rule, and from then on
trades a coincidence with total confidence. Do that once a week for a month and
the rule book is a list of superstitions, each one backed by "evidence".

A permutation test is the cheapest known cure. The question it answers is not
"did this work?" but "how often would something look this good if there were
nothing there at all?" — and to answer it you destroy the structure you think
you found, keep everything else the same, and look at the results you get
anyway.

Two kinds live here, for the two kinds of claim the brain makes.

1. LABEL PERMUTATION — for claims about trades.
   "Trades tagged sweep-reversal do 0.4R better than the rest." Shuffle which
   trades carry the label, thousands of times. If a 0.4R gap turns up in a
   fifth of the shuffles, the label is not what produced it.

2. BAR PERMUTATION — for claims about strategies on price data.
   The method from Neurotrader's permutation-test work: decompose OHLC bars
   into their relative moves in log space, shuffle those across time, rebuild a
   synthetic price series with the same bar-level statistics and no serial
   structure, and run the strategy on it. A strategy that scores as well on
   shuffled markets as on the real one has found the shape of the data, not an
   edge in it.

   https://github.com/neurotrader888/mcpt

Both return the same thing: a p-value, and the null distribution it came from,
so the caller can show its working rather than asking to be trusted.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, asdict
from statistics import fmean
from typing import Callable, Sequence


@dataclass
class TestResult:
    """The outcome of one permutation test."""

    observed: float
    p_value: float
    n_permutations: int
    null_mean: float
    null_std: float
    #: Where the observed value sits in the null distribution, 0-100.
    percentile: float
    significant: bool

    def to_dict(self) -> dict:
        return asdict(self)

    def describe(self) -> str:
        if self.significant:
            return (
                f'observed {self.observed:+.3f} beat {self.percentile:.1f}% of '
                f'{self.n_permutations} shuffles (p={self.p_value:.4f}) — unlikely to be chance'
            )
        return (
            f'observed {self.observed:+.3f} sits at the {self.percentile:.1f}th percentile of '
            f'{self.n_permutations} shuffles (p={self.p_value:.4f}) — consistent with chance'
        )


def p_value_from_null(
    observed: float,
    null: Sequence[float],
    tail: str = 'greater',
) -> float:
    """
    Where `observed` falls against a null distribution.

    The +1 on both sides is not a rounding detail. Without it a test where no
    permutation beat the observed value reports p=0, which claims impossibility
    from a finite sample. The correction bounds the smallest reportable p-value
    at 1/(N+1), which is the most any N shuffles can honestly support.
    """
    n = len(null)
    if n == 0:
        return 1.0

    if tail == 'greater':
        at_least_as_extreme = sum(1 for value in null if value >= observed)
    elif tail == 'less':
        at_least_as_extreme = sum(1 for value in null if value <= observed)
    elif tail == 'two-sided':
        centre = fmean(null)
        distance = abs(observed - centre)
        at_least_as_extreme = sum(1 for value in null if abs(value - centre) >= distance)
    else:
        raise ValueError(f"tail must be 'greater', 'less' or 'two-sided', got {tail!r}")

    return (1 + at_least_as_extreme) / (1 + n)


def _result(observed: float, null: list[float], tail: str, alpha: float) -> TestResult:
    n = len(null)
    mean = fmean(null) if null else 0.0
    variance = sum((v - mean) ** 2 for v in null) / n if n > 1 else 0.0
    below = sum(1 for value in null if value < observed)

    p = p_value_from_null(observed, null, tail)
    return TestResult(
        observed=round(observed, 4),
        p_value=round(p, 4),
        n_permutations=n,
        null_mean=round(mean, 4),
        null_std=round(math.sqrt(variance), 4),
        percentile=round(below / n * 100, 1) if n else 0.0,
        significant=p <= alpha,
    )


# ---------------------------------------------------------------------------
# 1. Label permutation — claims about trades
# ---------------------------------------------------------------------------


def label_permutation_test(
    values: Sequence[float],
    in_cohort: Sequence[bool],
    n_permutations: int = 2000,
    seed: int | None = None,
    alpha: float = 0.05,
    tail: str = 'greater',
) -> TestResult:
    """
    Is the gap between the labelled trades and the rest more than chance?

    The statistic is the difference in mean R. Under the null the label carries
    no information, so shuffling which trades hold it should produce gaps just
    as large — and the p-value is simply how often it does.

    This is the gate every proposed rule has to pass before the model ever sees
    it. `values` and `in_cohort` are positionally paired.
    """
    if len(values) != len(in_cohort):
        raise ValueError('values and in_cohort must be the same length')

    cohort = [v for v, flag in zip(values, in_cohort) if flag]
    rest = [v for v, flag in zip(values, in_cohort) if not flag]

    # With nothing to compare against there is no claim to test.
    if not cohort or not rest:
        return TestResult(0.0, 1.0, 0, 0.0, 0.0, 0.0, False)

    observed = fmean(cohort) - fmean(rest)

    pool = list(values)
    size = len(cohort)
    rng = random.Random(seed)

    null = []
    for _ in range(n_permutations):
        rng.shuffle(pool)
        shuffled_cohort = pool[:size]
        shuffled_rest = pool[size:]
        null.append(fmean(shuffled_cohort) - fmean(shuffled_rest))

    return _result(observed, null, tail, alpha)


# ---------------------------------------------------------------------------
# 2. Bar permutation — claims about strategies on price data
# ---------------------------------------------------------------------------


def permute_bars(
    candles: Sequence[dict],
    start_index: int = 0,
    seed: int | None = None,
) -> list[dict]:
    """
    A synthetic price series with the same bar statistics and no memory.

    Each bar is taken apart in log space into four independent pieces:

        gap    log(open)  - log(previous close)
        high   log(high)  - log(open)
        low    log(low)   - log(open)
        close  log(close) - log(open)

    Those four streams are shuffled *separately* — so the distribution of gap
    sizes, wick lengths and body sizes all survive intact — and the series is
    rebuilt by walking the shuffled pieces forward from a real starting price.
    What does not survive is the order: every trend, every level that held
    twice, every pattern a strategy might be keying on.

    Shuffling the streams separately rather than shuffling whole bars matters.
    Whole-bar shuffling leaves the internal shape of each bar intact, and a
    strategy reading candle patterns can still find those — the null would then
    contain some of the very structure the test is supposed to remove.

    `start_index` keeps the first N bars real, which is what a walk-forward
    test wants: the in-sample warm-up stays as it was and only the period being
    judged is replaced by noise.

    Bars must be dicts with 'open', 'high', 'low', 'close' and may carry
    anything else; unknown keys ride along on the corresponding output bar.
    """
    bars = list(candles)
    n = len(bars)

    if n < 3:
        raise ValueError('need at least 3 candles to permute')
    if not 0 <= start_index < n - 1:
        raise ValueError(f'start_index must be between 0 and {n - 2}, got {start_index}')

    for i, bar in enumerate(bars):
        for key in ('open', 'high', 'low', 'close'):
            price = bar.get(key)
            if price is None or float(price) <= 0:
                raise ValueError(f'candle {i} has a non-positive or missing {key}')

    log_bars = [
        {key: math.log(float(bar[key])) for key in ('open', 'high', 'low', 'close')}
        for bar in bars
    ]

    # Relative moves, for every bar after the anchor.
    gaps, highs, lows, closes = [], [], [], []
    for i in range(start_index + 1, n):
        current, previous = log_bars[i], log_bars[i - 1]
        gaps.append(current['open'] - previous['close'])
        highs.append(current['high'] - current['open'])
        lows.append(current['low'] - current['open'])
        closes.append(current['close'] - current['open'])

    rng = random.Random(seed)
    for stream in (gaps, highs, lows, closes):
        rng.shuffle(stream)

    # Everything up to and including the anchor is the real market.
    out = [dict(bar) for bar in bars[: start_index + 1]]

    previous_close = log_bars[start_index]['close']
    for offset in range(len(gaps)):
        source = bars[start_index + 1 + offset]

        open_log = previous_close + gaps[offset]
        high_log = open_log + highs[offset]
        low_log = open_log + lows[offset]
        close_log = open_log + closes[offset]

        # The shuffled wick came from a different bar than the shuffled body,
        # so the high must be widened to stay a high. Without this the series
        # contains bars whose close sits outside their own range, and any
        # strategy touching highs and lows reads impossible prices.
        high_log = max(high_log, open_log, close_log)
        low_log = min(low_log, open_log, close_log)

        rebuilt = dict(source)
        rebuilt['open'] = math.exp(open_log)
        rebuilt['high'] = math.exp(high_log)
        rebuilt['low'] = math.exp(low_log)
        rebuilt['close'] = math.exp(close_log)
        out.append(rebuilt)

        previous_close = close_log

    return out


def strategy_permutation_test(
    candles: Sequence[dict],
    run_strategy: Callable[[Sequence[dict]], float],
    n_permutations: int = 200,
    start_index: int = 0,
    seed: int | None = None,
    alpha: float = 0.05,
) -> TestResult:
    """
    Run a strategy on the real market, then on N shuffled ones.

    `run_strategy` takes candles and returns one number where higher is better
    — total R, profit factor, Sharpe, whatever the strategy is being judged on.
    It must be deterministic: any randomness inside it lands in the null
    distribution and quietly inflates the p-value.

    Default is 200 permutations rather than the 2000 used for label tests,
    because each one re-runs an entire backtest. Push it up for a final verdict.

    A strategy that clears this has shown it needs the real order of the market
    to work. That is a low bar and it is still the one most strategies fail.
    """
    observed = float(run_strategy(list(candles)))

    rng = random.Random(seed)
    null = []
    for _ in range(n_permutations):
        shuffled = permute_bars(candles, start_index=start_index, seed=rng.randrange(2**31))
        null.append(float(run_strategy(shuffled)))

    return _result(observed, null, 'greater', alpha)
